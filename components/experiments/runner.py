"""Executes one experiment result.

All state lives in database rows. The runner first waits for a provider
request slot (so waiting never consumes the result's lease), then runs a
result as three atomic operations, each in its own ``scope()`` session and
transaction: the claim (committed before the model call so concurrent
claimers see it), the model call with no session and no transaction open,
and the conditional write of the outcome together with the experiment
finalization. Logs carry ids,
status, attempt and error kind only, never prompts, responses, keys or
provider messages.
"""

import asyncio
import logging
import random
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Any

from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError

from components.core.config import DEFAULT_MAX_STORED_RESPONSE_CHARS
from components.core.database import SessionScope, rollback
from components.core.exceptions import PricingConfigError
from components.core.pricing import estimate_cost, find_rate, load_pricing
from components.core.utils import RETRY_AFTER_CAP_SECONDS, backoff_delay
from components.experiments.enums import ResultStatus
from components.experiments.model_metrics import (
    record_cost,
    record_generation_speed,
    record_latency,
    record_ttft,
)
from components.experiments.models import Experiment, ExperimentToolCall
from components.experiments.repository import (
    LEASE_SECONDS,
    ExperimentRepository,
    ExperimentResultRepository,
    ExperimentToolCallRepository,
    finalize_experiment,
)
from components.experiments.schemas import ExperimentConfigSchema
from components.experiments.tools import McpOpener, ToolBox, ToolSetupError
from components.experiments.utils import (
    MAX_STORED_TOOL_CALLS,
    bound_text,
    bound_tool_arguments,
    bound_tool_name,
    bound_tool_output,
    sanitize_text,
)
from components.third_party.llm.enums import (
    LLMErrorKind,
    LLMMessageRole,
    ProviderName,
)
from components.third_party.llm.exceptions import (
    LLMProviderError,
    ProviderNotConfiguredError,
    ToolCallingNotSupportedError,
    UnsupportedProviderError,
)
from components.third_party.llm.limiter import ProviderLimiter
from components.third_party.llm.schemas import (
    LLMMessageSchema,
    LLMResponseSchema,
    LLMToolCallSchema,
    LLMUsageSchema,
    ModelTargetSchema,
)
from components.third_party.llm.service import LLMService

logger = logging.getLogger(__name__)

KIND_CONFIGURATION = "configuration"
KIND_INTERNAL = "internal"
KIND_INTERRUPTED = "interrupted"
KIND_TIMEOUT = "timeout"
KIND_TOOL_ROUNDS = "tool_rounds_exceeded"
DEADLINE_TOOL_OUTPUT = "Tool call cut by the run deadline"
JITTER_MAX_SECONDS = 0.5
HOOK_TIMEOUT_SECONDS = 10.0
# Column sizes of experiment_results; provider values are untrusted.
FINISH_REASON_MAX = 64
IDENTIFIER_MAX = 255
# Appended to a stored response that was cut at the size limit.
TRUNCATION_MARKER = "\n[... response truncated ...]"
_FINISHED = frozenset(
    {
        ResultStatus.SUCCEEDED.value,
        ResultStatus.FAILED.value,
        ResultStatus.CANCELLED.value,
    }
)

Sleep = Callable[[float], Awaitable[None]]
# Called with the result id after a succeeded outcome was stored.
OnSucceeded = Callable[[uuid.UUID], Awaitable[None]]


class _DeadlineExceeded(Exception):
    """The total deadline of a tool-calling run expired."""


def _total(values: list[int | None]) -> int | None:
    """Sum of a token count over the turns; unknown if any turn is."""
    if any(v is None for v in values):
        return None
    return sum(v for v in values if v is not None)


def _merge_turns(turns: list[LLMResponseSchema]) -> LLMResponseSchema:
    """The last turn's response with usage and latency summed over all."""
    last = turns[-1]
    if len(turns) == 1:
        return last
    return last.model_copy(
        update={
            "usage": LLMUsageSchema(
                input_tokens=_total([t.usage.input_tokens for t in turns]),
                output_tokens=_total([t.usage.output_tokens for t in turns]),
                total_tokens=_total([t.usage.total_tokens for t in turns]),
            ),
            "latency_ms": sum(t.latency_ms for t in turns),
        }
    )


@dataclass(frozen=True)
class _Claim:
    """Plain snapshot of a claimed result, so no ORM object is used while no
    session is open. Provider and config are still unvalidated strings and
    dicts: an unusable one must fail the result, not abort the claim."""

    experiment_id: uuid.UUID
    provider: str
    model: str
    prompt: str
    config: dict[str, Any]
    attempts: int
    claimed_started_at: datetime


@dataclass(frozen=True)
class _Work:
    """What a model call needs, validated."""

    target: ModelTargetSchema
    prompt: str
    config: ExperimentConfigSchema


@dataclass(frozen=True)
class _TraceEntry:
    """One executed tool call, already sanitized and bounded for storage."""

    round: int
    position: int
    tool: str
    arguments: dict[str, Any]
    arguments_truncated: bool
    output: str
    output_truncated: bool
    is_error: bool
    latency_ms: float


@dataclass
class _Progress:
    """Cumulative requests stored for the claimed result and the tool calls
    made so far, kept current so an interrupted run reports what it really
    did."""

    attempts: int
    trace: list[_TraceEntry] = field(default_factory=list)
    # Calls made beyond ``MAX_STORED_TOOL_CALLS``: executed, not stored.
    dropped_calls: int = 0

    def record(
        self,
        round_: int,
        position: int,
        call: LLMToolCallSchema,
        output: str,
        is_error: bool,
        latency_ms: float,
    ) -> None:
        if len(self.trace) >= MAX_STORED_TOOL_CALLS:
            self.dropped_calls += 1
            return
        arguments, arguments_cut = bound_tool_arguments(call.arguments)
        text, output_cut = bound_tool_output(output)
        self.trace.append(
            _TraceEntry(
                round=round_,
                position=position,
                tool=bound_tool_name(call.name),
                arguments=arguments,
                arguments_truncated=arguments_cut,
                output=text,
                output_truncated=output_cut,
                is_error=is_error,
                latency_ms=latency_ms,
            )
        )


@dataclass(frozen=True)
class _Outcome:
    status: ResultStatus
    fields: dict[str, Any]
    # Stored with the outcome; empty for the fallback write.
    trace: tuple[_TraceEntry, ...] = ()
    dropped_calls: int = 0


def _with_trace(outcome: _Outcome, progress: _Progress) -> _Outcome:
    return replace(
        outcome,
        trace=tuple(progress.trace),
        dropped_calls=progress.dropped_calls,
    )


def _clean(value: str | None, max_length: int) -> str | None:
    """Make untrusted text storable and fit the column."""
    if value is None:
        return None
    return sanitize_text(value)[:max_length]


def _default_jitter() -> float:
    return random.uniform(  # noqa: S311 - non-cryptographic retry jitter
        0, JITTER_MAX_SECONDS
    )


def _bound_response(text: str, limit: int) -> tuple[str, bool]:
    """Make the text storable and fit ``limit`` characters, marker
    included. Returns the text and whether it was cut; storable text within
    the limit is returned unchanged."""
    return bound_text(text, limit, TRUNCATION_MARKER)


class ExperimentRunner:
    def __init__(
        self,
        scope: SessionScope,
        llm_service: LLMService,
        max_concurrency: int = 4,
        *,
        lease_seconds: int = LEASE_SECONDS,
        sleep: Sleep = asyncio.sleep,
        jitter: Callable[[], float] = _default_jitter,
        on_succeeded: OnSucceeded | None = None,
        max_response_chars: int = DEFAULT_MAX_STORED_RESPONSE_CHARS,
        pricing_file: str | None = None,
        limiter: ProviderLimiter | None = None,
        mcp_opener: McpOpener | None = None,
        mcp_limiter: ProviderLimiter | None = None,
    ) -> None:
        if max_concurrency < 1:
            raise ValueError("max_concurrency must be at least 1")
        if max_response_chars < 1:
            raise ValueError("max_response_chars must be at least 1")
        self._max_response_chars = max_response_chars
        self._pricing_file = pricing_file
        self._scope = scope
        self._llm = llm_service
        self._max_concurrency = max_concurrency
        self._lease_seconds = lease_seconds
        self._sleep = sleep
        self._jitter = jitter
        self._on_succeeded = on_succeeded
        # Process-local, one per provider; bounds requests, not backoff.
        # Injected so judge calls can share it.
        self._limiter = (
            ProviderLimiter(max_concurrency) if limiter is None else limiter
        )
        self._mcp_opener = mcp_opener
        # Process-local, one semaphore per MCP server.
        self._mcp_limiter = (
            ProviderLimiter(max_concurrency)
            if mcp_limiter is None
            else mcp_limiter
        )

    async def run(self, result_id: uuid.UUID) -> None:
        """Execute one result; a no-op when it is owned or finished.

        The provider slot is taken before the claim and held through the
        retries, so the lease measures only real work and a rate-limited
        provider is not hit by results that are merely waiting."""
        provider = await self._peek(result_id)
        if provider is None:
            return
        claim: _Claim | None = None
        progress = _Progress(0)
        try:
            async with self._limiter.slot(provider):
                claim = await self._claim(result_id)
                if claim is None:
                    return
                progress = _Progress(claim.attempts)
                outcome = _with_trace(
                    await self._generate(claim, progress), progress
                )
            await self._persist_safely(result_id, claim, outcome)
        except asyncio.CancelledError:
            if claim is not None:
                await self._persist_interrupted(result_id, claim, progress)
            raise

    async def _peek(self, result_id: uuid.UUID) -> str | None:
        """Provider of a deliverable result, without claiming it."""
        async with self._scope() as session:
            found = await ExperimentResultRepository(session).get_provider(
                result_id
            )
        if found is None:
            logger.info("result %s skipped (not found)", result_id)
            return None
        provider, status = found
        if status in _FINISHED:
            logger.info("result %s skipped (finished)", result_id)
            return None
        return provider

    async def _claim(self, result_id: uuid.UUID) -> _Claim | None:
        async with self._scope() as session:
            results = ExperimentResultRepository(session)
            claimed = await results.claim(result_id, self._lease_seconds)
            if claimed is None:
                found = await results.get_provider(result_id)
                await rollback(session)
                reason = (
                    "finished" if found and found[1] in _FINISHED else "owned"
                )
                logger.info("result %s skipped (%s)", result_id, reason)
                return None
            experiment = await session.get(Experiment, claimed.experiment_id)
            if experiment is None:  # cannot happen: FK cascade
                await rollback(session)
                return None
            organization = await experiment.awaitable_attrs.organization
            if not organization.is_active:
                # Rolling back also undoes the claim and its attempt, so
                # no provider call is made on the platform's keys for a
                # deactivated organization.
                await rollback(session)
                logger.info("result %s skipped (inactive)", result_id)
                return None
            if claimed.started_at is None:  # the claim always sets it
                raise RuntimeError(
                    f"claimed result {result_id} has no started_at"
                )
            claim = _Claim(
                experiment_id=claimed.experiment_id,
                provider=claimed.provider,
                model=claimed.model,
                prompt=claimed.rendered_prompt,
                config=dict(experiment.config),
                attempts=claimed.attempts,
                claimed_started_at=claimed.started_at,
            )
            # The scope commits on exit, before the model call, so
            # concurrent claimers see the claim.
        logger.info("result %s claimed (attempt %d)", result_id, claim.attempts)
        return claim

    async def _generate(self, claim: _Claim, progress: _Progress) -> _Outcome:
        try:
            work = _Work(
                target=ModelTargetSchema(
                    provider=ProviderName(claim.provider), model=claim.model
                ),
                prompt=claim.prompt,
                config=ExperimentConfigSchema.model_validate(claim.config),
            )
        except (ValueError, ValidationError) as exc:
            # Only the class name: the message may hold stored content.
            return self._failure(
                KIND_CONFIGURATION,
                "Stored target or configuration is unusable "
                f"({type(exc).__name__})",
                claim.attempts,
            )
        return await self._execute(work, progress)

    async def _execute(self, work: _Work, progress: _Progress) -> _Outcome:
        config = work.config
        tools = ToolBox(
            config.mcp_snapshot, self._mcp_opener, self._mcp_limiter
        )
        try:
            if config.mcp_snapshot:
                try:
                    await tools.open()
                except ToolSetupError as exc:
                    return self._failure(
                        exc.kind, exc.message, progress.attempts
                    )
            return await self._converse(work, progress, tools)
        finally:
            await tools.aclose()

    async def _converse(
        self, work: _Work, progress: _Progress, tools: ToolBox
    ) -> _Outcome:
        """Generate, run the requested tools and generate again until the
        model answers without tool calls. No database session is open."""
        config = work.config
        loop = asyncio.get_running_loop()
        # One budget for the whole conversation; a single call keeps
        # ``timeout_seconds``.
        deadline = loop.time() + config.timeout_seconds * (
            config.max_tool_rounds + 1 if tools.tools else 1
        )
        messages: list[LLMMessageSchema] = []
        turns: list[LLMResponseSchema] = []
        rounds = 0
        # ``progress.attempts`` is the cumulative number of model requests
        # stored in the database (the claim already counted this run's
        # first one), so a reclaimed result shares one retry budget.
        retries = 0
        while True:
            try:
                remaining = deadline - loop.time()
                if remaining <= 0:
                    raise _DeadlineExceeded
                extra: dict[str, Any] = (
                    {"tools": tools.tools, "messages": tuple(messages)}
                    if tools.tools
                    else {}
                )
                response = await self._llm.generate(
                    work.target,
                    work.prompt,
                    system_prompt=config.system_prompt,
                    temperature=config.temperature,
                    max_tokens=config.max_tokens,
                    timeout_seconds=(
                        min(config.timeout_seconds, remaining)
                        if tools.tools
                        else config.timeout_seconds
                    ),
                    **extra,
                )
                self._record_model_metrics(work.target, response)
                turns.append(response)
                if not response.tool_calls:
                    return self._success(_merge_turns(turns), progress.attempts)
                if rounds >= config.max_tool_rounds:
                    return self._failure(
                        KIND_TOOL_ROUNDS,
                        "The model still requested tools after "
                        f"{config.max_tool_rounds} rounds",
                        progress.attempts,
                    )
                rounds += 1
                messages.append(
                    LLMMessageSchema(
                        role=LLMMessageRole.ASSISTANT,
                        content=response.text,
                        tool_calls=response.tool_calls,
                    )
                )
                for position, call in enumerate(response.tool_calls):
                    started = loop.time()
                    try:
                        async with asyncio.timeout(deadline - loop.time()):
                            text, is_error = await tools.call(
                                call.name, call.arguments
                            )
                    except TimeoutError:
                        progress.record(
                            rounds,
                            position,
                            call,
                            DEADLINE_TOOL_OUTPUT,
                            True,
                            (loop.time() - started) * 1000,
                        )
                        raise _DeadlineExceeded from None
                    progress.record(
                        rounds,
                        position,
                        call,
                        text,
                        is_error,
                        (loop.time() - started) * 1000,
                    )
                    messages.append(
                        LLMMessageSchema(
                            role=LLMMessageRole.TOOL,
                            content=f"Error: {text}" if is_error else text,
                            tool_call_id=call.id,
                        )
                    )
                continue
            except _DeadlineExceeded:
                return self._failure(
                    KIND_TIMEOUT,
                    "The total deadline of the run expired",
                    progress.attempts,
                )
            except LLMProviderError as exc:
                if exc.retryable and progress.attempts < config.max_attempts:
                    asked = exc.retry_after_seconds
                    if asked is not None and asked > RETRY_AFTER_CAP_SECONDS:
                        return self._failure(
                            LLMErrorKind.RATE_LIMIT.value,
                            "Provider asked for a retry delay above the "
                            "limit (rate_limit)",
                            progress.attempts,
                            request_id=exc.request_id,
                        )
                    delay = backoff_delay(retries, asked, self._jitter())
                    retries += 1
                    progress.attempts += 1
                    await self._sleep(delay)
                    continue
                return self._failure(
                    exc.kind.value,
                    f"Provider request failed ({exc.kind.value})",
                    progress.attempts,
                    request_id=exc.request_id,
                    finish_reason=exc.finish_reason,
                    input_tokens=exc.input_tokens,
                    output_tokens=exc.output_tokens,
                    total_tokens=exc.total_tokens,
                )
            except ToolCallingNotSupportedError:
                return self._failure(
                    KIND_CONFIGURATION,
                    "The model does not support tool calling",
                    progress.attempts,
                )
            except (
                ProviderNotConfiguredError,
                UnsupportedProviderError,
            ) as exc:
                setting = getattr(exc, "setting", None)
                message = (
                    f"Provider is not configured: set {setting}"
                    if setting
                    else "Provider is not supported"
                )
                return self._failure(
                    KIND_CONFIGURATION, message, progress.attempts
                )
            except Exception as exc:
                # Only the class name: the message may hold request content.
                return self._failure(
                    KIND_INTERNAL,
                    f"Unexpected error: {type(exc).__name__}",
                    progress.attempts,
                )

    def _record_model_metrics(
        self, target: ModelTargetSchema, response: LLMResponseSchema
    ) -> None:
        """Best-effort: a metrics problem must never affect generation."""
        provider = target.provider.value
        model = target.model
        try:
            record_latency(provider, model, response.latency_ms)
            record_ttft(provider, model, response.time_to_first_token_ms)
            record_generation_speed(
                provider,
                model,
                response.usage.output_tokens,
                response.latency_ms,
            )
            self._record_cost(provider, model, response)
        except Exception:
            logger.warning("model call metrics recording failed")

    def _record_cost(
        self, provider: str, model: str, response: LLMResponseSchema
    ) -> None:
        try:
            pricing = load_pricing(self._pricing_file)
        except PricingConfigError as exc:
            # The path is operator configuration, never request content.
            logger.warning(
                "Pricing file %r is unusable: %s; cost metric unavailable",
                exc.path,
                exc.reason,
            )
            return
        if pricing is None:
            return
        rate = find_rate(pricing, provider, model)
        if rate is None:
            return
        cost = estimate_cost(
            rate, response.usage.input_tokens, response.usage.output_tokens
        )
        if cost is not None:
            record_cost(provider, model, pricing.currency, cost)

    def _success(self, response: LLMResponseSchema, attempts: int) -> _Outcome:
        usage = response.usage
        cleaned = sanitize_text(response.text)
        text, truncated = _bound_response(cleaned, self._max_response_chars)
        if truncated:
            # Counts only: the content is untrusted and never logged.
            # ``original_chars`` is the length after cleaning, i.e. of what
            # would have been stored without the limit.
            logger.warning(
                "response truncated (original_chars=%d, stored_chars=%d)",
                len(cleaned),
                len(text),
            )
        return _Outcome(
            ResultStatus.SUCCEEDED,
            {
                "attempts": attempts,
                "response_text": text,
                "response_truncated": truncated,
                "finish_reason": _clean(
                    response.finish_reason, FINISH_REASON_MAX
                ),
                "provider_request_id": _clean(
                    response.provider_request_id, IDENTIFIER_MAX
                ),
                "reported_model": _clean(
                    response.reported_model, IDENTIFIER_MAX
                ),
                # None stays None: unknown is not zero.
                "input_tokens": usage.input_tokens,
                "output_tokens": usage.output_tokens,
                "total_tokens": usage.total_tokens,
                "latency_ms": response.latency_ms,
                "effective_max_tokens": response.effective_max_tokens,
                "error_kind": None,
                "error_message": None,
            },
        )

    @staticmethod
    def _failure(
        kind: str,
        message: str,
        attempts: int,
        request_id: str | None = None,
        finish_reason: str | None = None,
        input_tokens: int | None = None,
        output_tokens: int | None = None,
        total_tokens: int | None = None,
    ) -> _Outcome:
        return _Outcome(
            ResultStatus.FAILED,
            {
                "attempts": attempts,
                "error_kind": kind,
                "error_message": message,
                "provider_request_id": _clean(request_id, IDENTIFIER_MAX),
                "finish_reason": _clean(finish_reason, FINISH_REASON_MAX),
                # None stays None: unknown is not zero.
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
                "total_tokens": total_tokens,
            },
        )

    async def _persist_safely(
        self, result_id: uuid.UUID, claim: _Claim, outcome: _Outcome
    ) -> None:
        """Persist the outcome; if the database rejects it, store a generic
        failure so the result never stays running. When that write fails
        too, the error is logged and re-raised so the task fails visibly and
        the lease path takes over."""
        try:
            stored = await self._persist(result_id, claim, outcome)
        except (SQLAlchemyError, UnicodeError):
            logger.error("result %s outcome write failed", result_id)
            fallback = self._failure(
                KIND_INTERNAL,
                "Failed to store the result",
                outcome.fields.get("attempts", claim.attempts),
            )
            try:
                await self._persist(result_id, claim, fallback)
            except Exception as exc:
                logger.error(
                    "result %s fallback write failed (%s)",
                    result_id,
                    type(exc).__name__,
                )
                raise
            return
        if stored and outcome.status == ResultStatus.SUCCEEDED:
            await self._notify_succeeded(result_id)

    async def _persist_interrupted(
        self, result_id: uuid.UUID, claim: _Claim, progress: _Progress
    ) -> None:
        """The worker was cancelled after the claim: fail the result so it
        is not left running until the lease expires. Shielded so the cancel
        that is being handled does not abort the write; if the write fails
        the lease reclaim still recovers the result."""
        outcome = _with_trace(
            self._failure(
                KIND_INTERRUPTED,
                "Worker stopped before the request finished",
                progress.attempts,
            ),
            progress,
        )
        try:
            await asyncio.shield(
                self._persist_safely(result_id, claim, outcome)
            )
        except Exception as exc:
            logger.error(
                "result %s interrupted write failed (%s)",
                result_id,
                type(exc).__name__,
            )

    async def _notify_succeeded(self, result_id: uuid.UUID) -> None:
        """Runs after the outcome transaction committed. A failing hook
        (e.g. broker down) must never change the generation result; a
        missed trigger is repaired by the evaluation backfill."""
        if self._on_succeeded is None:
            return
        try:
            await asyncio.wait_for(
                self._on_succeeded(result_id), HOOK_TIMEOUT_SECONDS
            )
        except Exception as exc:  # includes the wait_for timeout
            # Class name only: messages may carry content.
            logger.warning(
                "result %s post-generation hook failed (%s)",
                result_id,
                type(exc).__name__,
            )

    async def _persist(
        self,
        result_id: uuid.UUID,
        claim: _Claim,
        outcome: _Outcome,
    ) -> bool:
        """Returns whether the outcome was stored (False: stale write)."""
        async with self._scope() as session:
            experiments = ExperimentRepository(session)
            results = ExperimentResultRepository(session)
            # Experiment lock first, like every other writer.
            experiment = await experiments.get_for_update_unscoped(
                claim.experiment_id
            )
            written = await results.write_outcome(
                result_id,
                outcome.status,
                outcome.fields,
                claim.claimed_started_at,
            )
            if written:
                # Only the owner of the claim replaces the trace.
                await ExperimentToolCallRepository(session).replace_for_result(
                    result_id,
                    [
                        ExperimentToolCall(
                            result_id=result_id,
                            round=entry.round,
                            position=entry.position,
                            tool=entry.tool,
                            arguments=entry.arguments,
                            arguments_truncated=entry.arguments_truncated,
                            output=entry.output,
                            output_truncated=entry.output_truncated,
                            is_error=entry.is_error,
                            latency_ms=entry.latency_ms,
                        )
                        for entry in outcome.trace
                    ],
                )
            if written and experiment is not None:
                await finalize_experiment(experiment, results)
            # The scope commits the outcome, the trace and the finalization
            # together.
        # Counts only: the trace content is untrusted and never logged.
        logger.info(
            "result %s %s (stored=%s, error_kind=%s, tool_calls=%d, "
            "tool_calls_dropped=%d)",
            result_id,
            outcome.status.value,
            written,
            outcome.fields.get("error_kind"),
            len(outcome.trace),
            outcome.dropped_calls,
        )
        return written
