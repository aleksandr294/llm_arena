"""Streaming JSON and CSV export of an experiment.

Rows are read in keyset-paginated batches (one short session each), so
memory is bounded by ``EXPORT_BATCH_SIZE`` rather than the experiment size.
Stored text is only passed through the ``json`` and ``csv`` encoders. Logs
carry the experiment id, format and row counts, never exported content.
Every row carries the tool-call counts of its result; the JSON export with
responses also carries the trace, read per chunk of
``TRACE_CHUNK_SIZE`` results so its memory stays bounded too.
"""

import csv
import io
import json
import logging
import uuid
from collections import defaultdict
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from typing import Any, NamedTuple

from pydantic import ValidationError
from sqlalchemy import Select, Text, func, literal, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from components.core.database import SessionScope
from components.core.schemas import Principal
from components.evaluation.models import EvaluationResult
from components.evaluation.schemas import parse_evaluator_config
from components.experiments.exceptions import ExperimentNotFoundError
from components.experiments.models import (
    Experiment,
    ExperimentResult,
    ExperimentToolCall,
)
from components.metrics.schemas import ComparisonSchema
from components.metrics.service import MetricsService
from components.metrics.utils import neutralize

logger = logging.getLogger(__name__)

EXPORT_BATCH_SIZE = 500
# Results whose full trace is held in memory at once (each trace is at most
# ``MAX_STORED_TOOL_CALLS`` bounded entries).
TRACE_CHUNK_SIZE = 20
_R = ExperimentResult
_T = ExperimentToolCall
MetricsServiceFactory = Callable[[AsyncSession], MetricsService]


class _ResultRecord(NamedTuple):
    """One selected ``experiment_results`` row, in select order."""

    id: uuid.UUID
    case_position: int
    provider: str
    model: str
    status: str
    attempts: int
    latency_ms: float | None
    input_tokens: int | None
    output_tokens: int | None
    total_tokens: int | None
    error_kind: str | None
    response_truncated: bool
    rendered_prompt: str | None
    response_text: str | None


# ``(case_position, provider, model, id)`` of the last row sent.
_Cursor = tuple[int, str, str, uuid.UUID]


@dataclass(frozen=True)
class ExportRow:
    case_position: int
    provider: str
    model: str
    status: str
    attempts: int
    latency_ms: float | None
    input_tokens: int | None
    output_tokens: int | None
    total_tokens: int | None
    error_kind: str | None
    response_truncated: bool
    evaluations: dict[str, str]
    rendered_prompt: str | None
    response_text: str | None
    tool_calls: int = 0
    tool_errors: int = 0
    # Sum over the result's calls; None without calls.
    tool_latency_ms: float | None = None
    # Not exported; identifies the result to read its trace.
    result_id: uuid.UUID | None = None


@dataclass(frozen=True)
class ExportContext:
    """Everything known before streaming starts, so a missing experiment is
    reported as 404 rather than as a broken stream."""

    experiment_id: uuid.UUID
    header: dict[str, Any]
    evaluator_ids: list[str]
    comparison: ComparisonSchema


def _evaluator_ids(evaluator_config: dict[str, Any]) -> list[str]:
    try:
        config = parse_evaluator_config(evaluator_config)
    except ValidationError:
        return []
    return [e.id for e in config.evaluators]


async def prepare_export(
    scope: SessionScope,
    principal: Principal,
    experiment_id: uuid.UUID,
    metrics_service: MetricsServiceFactory,
) -> ExportContext:
    """Raises ``ExperimentNotFoundError`` for a missing experiment or one
    outside the caller's scope, before anything is streamed. The comparison
    needs the whole experiment, so it is computed once here. Streaming
    itself runs on the validated context only. ``scope`` opens the sessions
    (injected by the endpoint); ``metrics_service`` builds the metrics
    collaborator for the session opened here."""
    async with scope() as session:
        # The metrics service call is scoped (it raises for a missing or
        # out-of-scope experiment), so the plain load below is safe.
        comparison = await metrics_service(session).comparison(
            principal, experiment_id
        )
        experiment = await session.get(Experiment, experiment_id)
        if experiment is None:  # deleted between the two reads
            raise ExperimentNotFoundError(experiment_id)
        header = {
            "experiment": {
                "id": str(experiment.id),
                "name": experiment.name,
                "dataset_id": str(experiment.dataset_id),
                "prompt_template": experiment.prompt_template,
                "config": experiment.config,
                "evaluator_config": experiment.evaluator_config,
            },
            "status": experiment.status,
            "finished": comparison.finished,
            "comparison": comparison.model_dump(mode="json"),
        }
        return ExportContext(
            experiment_id=experiment_id,
            header=header,
            evaluator_ids=_evaluator_ids(experiment.evaluator_config),
            comparison=comparison,
        )


async def iter_rows(
    scope: SessionScope,
    experiment_id: uuid.UUID,
    include_text: bool,
) -> AsyncIterator[list[ExportRow]]:
    """Batches ordered by ``(case_position, provider, model, id)``, resumed
    with a keyset so rows added meanwhile never shift the pages. Prompt and
    response text are selected only when ``include_text``."""
    last: _Cursor | None = None
    while True:
        async with scope() as session:
            batch, last = await _read_batch(
                session, experiment_id, include_text, last
            )
        if not batch:
            return
        yield batch
        if len(batch) < EXPORT_BATCH_SIZE:
            return


def _batch_statement(
    experiment_id: uuid.UUID, include_text: bool, after: _Cursor | None
) -> Select[Any]:
    prompt = (
        _R.rendered_prompt
        if include_text
        else literal(None, type_=Text).label("rendered_prompt")
    )
    response = (
        _R.response_text
        if include_text
        else literal(None, type_=Text).label("response_text")
    )
    stmt = (
        select(
            _R.id,
            _R.case_position,
            _R.provider,
            _R.model,
            _R.status,
            _R.attempts,
            _R.latency_ms,
            _R.input_tokens,
            _R.output_tokens,
            _R.total_tokens,
            _R.error_kind,
            _R.response_truncated,
            prompt,
            response,
        )
        .where(_R.experiment_id == experiment_id)
        .order_by(_R.case_position, _R.provider, _R.model, _R.id)
        .limit(EXPORT_BATCH_SIZE)
    )
    if after is not None:
        stmt = stmt.where(
            tuple_(_R.case_position, _R.provider, _R.model, _R.id)
            > tuple_(*after)
        )
    return stmt  # type: ignore[return-value]


async def _read_batch(
    session: AsyncSession,
    experiment_id: uuid.UUID,
    include_text: bool,
    after: _Cursor | None,
) -> tuple[list[ExportRow], _Cursor | None]:
    stmt = _batch_statement(experiment_id, include_text, after)
    rows = [_ResultRecord(*r) for r in (await session.execute(stmt)).all()]
    if not rows:
        return [], after
    evaluations: defaultdict[uuid.UUID, dict[str, str]] = defaultdict(dict)
    outcomes = await session.execute(
        select(
            EvaluationResult.experiment_result_id,
            EvaluationResult.evaluator_id,
            EvaluationResult.status,
        ).where(EvaluationResult.experiment_result_id.in_([r.id for r in rows]))
    )
    for result_id, evaluator_id, status in outcomes.all():
        evaluations[result_id][evaluator_id] = status
    tools = await _tool_counts(session, [r.id for r in rows])
    no_calls: tuple[int, int, float | None] = (0, 0, None)
    batch = [
        ExportRow(
            case_position=r.case_position,
            provider=r.provider,
            model=r.model,
            status=r.status,
            attempts=r.attempts,
            latency_ms=r.latency_ms,
            input_tokens=r.input_tokens,
            output_tokens=r.output_tokens,
            total_tokens=r.total_tokens,
            error_kind=r.error_kind,
            response_truncated=r.response_truncated,
            evaluations=evaluations.get(r.id, {}),
            rendered_prompt=r.rendered_prompt,
            response_text=r.response_text,
            tool_calls=calls,
            tool_errors=errors,
            tool_latency_ms=latency,
            result_id=r.id,
        )
        for r in rows
        for calls, errors, latency in (tools.get(r.id, no_calls),)
    ]
    tail = rows[-1]
    return batch, (tail.case_position, tail.provider, tail.model, tail.id)


async def _tool_counts(
    session: AsyncSession, result_ids: list[uuid.UUID]
) -> dict[uuid.UUID, tuple[int, int, float | None]]:
    """``(calls, errors, summed latency)`` per result that has calls."""
    rows = await session.execute(
        select(
            _T.result_id,
            func.count(),
            func.count().filter(_T.is_error.is_(True)),
            func.sum(_T.latency_ms),
        )
        .where(_T.result_id.in_(result_ids))
        .group_by(_T.result_id)
    )
    return {r[0]: (r[1], r[2], r[3]) for r in rows.all()}


async def _read_traces(
    scope: SessionScope, result_ids: list[uuid.UUID]
) -> dict[uuid.UUID, list[dict[str, Any]]]:
    """The trace of each result, in call order (one short session)."""
    traces: defaultdict[uuid.UUID, list[dict[str, Any]]] = defaultdict(list)
    async with scope() as session:
        rows = await session.execute(
            select(
                _T.result_id,
                _T.round,
                _T.position,
                _T.tool,
                _T.arguments,
                _T.arguments_truncated,
                _T.output,
                _T.output_truncated,
                _T.is_error,
                _T.latency_ms,
            )
            .where(_T.result_id.in_(result_ids))
            .order_by(_T.result_id, _T.round, _T.position)
        )
        for r in rows.all():
            traces[r.result_id].append(
                {
                    "round": r.round,
                    "position": r.position,
                    "tool": r.tool,
                    "arguments": r.arguments,
                    "arguments_truncated": r.arguments_truncated,
                    "output": r.output,
                    "output_truncated": r.output_truncated,
                    "is_error": r.is_error,
                    "latency_ms": r.latency_ms,
                }
            )
    return traces


def _json_row(
    row: ExportRow,
    include_text: bool,
    trace: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    item: dict[str, Any] = {
        "case_position": row.case_position,
        "provider": row.provider,
        "model": row.model,
        "status": row.status,
        "attempts": row.attempts,
        "latency_ms": row.latency_ms,
        "input_tokens": row.input_tokens,
        "output_tokens": row.output_tokens,
        "total_tokens": row.total_tokens,
        "error_kind": row.error_kind,
        "response_truncated": row.response_truncated,
        "tool_calls": row.tool_calls,
        "tool_errors": row.tool_errors,
        "tool_latency_ms": row.tool_latency_ms,
        "evaluations": [
            {"evaluator_id": k, "status": v}
            for k, v in sorted(row.evaluations.items())
        ],
    }
    if include_text:
        item["rendered_prompt"] = row.rendered_prompt
        item["response_text"] = row.response_text
        item["tool_trace"] = trace or []
    return item


async def _json_chunks(
    scope: SessionScope, batch: list[ExportRow], include_text: bool
) -> AsyncIterator[str]:
    """The encoded rows of a batch; with text, in chunks that each read the
    trace of ``TRACE_CHUNK_SIZE`` results."""
    if not include_text:
        yield ", ".join(json.dumps(_json_row(r, False)) for r in batch)
        return
    for start in range(0, len(batch), TRACE_CHUNK_SIZE):
        chunk = batch[start : start + TRACE_CHUNK_SIZE]
        # Only results that called tools need a trace read.
        with_calls = [
            r.result_id
            for r in chunk
            if r.tool_calls and r.result_id is not None
        ]
        traces = await _read_traces(scope, with_calls) if with_calls else {}
        yield ", ".join(
            json.dumps(
                _json_row(
                    r,
                    True,
                    traces.get(r.result_id) if r.result_id else None,
                )
            )
            for r in chunk
        )


async def json_stream(
    scope: SessionScope, context: ExportContext, include_responses: bool
) -> AsyncIterator[str]:
    """A single JSON document: the header fields, then ``results`` written
    batch by batch. A failure mid-stream is logged (no row content) and
    re-raised, so the server aborts the response instead of ending it as if it
    were complete; the document is also left without its closing brackets."""
    count = 0
    try:
        head = json.dumps(context.header)
        yield head[:-1] + ', "results": ['
        written = False
        async for batch in iter_rows(
            scope, context.experiment_id, include_responses
        ):
            async for chunk in _json_chunks(scope, batch, include_responses):
                yield (", " if written else "") + chunk
                written = True
            count += len(batch)
        yield "]}"
    except Exception as exc:
        logger.error(
            "export failed experiment_id=%s format=json rows=%d error=%s",
            context.experiment_id,
            count,
            type(exc).__name__,
        )
        raise
    logger.info(
        "export done experiment_id=%s format=json rows=%d",
        context.experiment_id,
        count,
    )


def csv_columns(context: ExportContext, include_responses: bool) -> list[str]:
    columns = [
        "case_position",
        "provider",
        "model",
        "status",
        "attempts",
        "latency_ms",
        "input_tokens",
        "output_tokens",
        "total_tokens",
        "error_kind",
        "response_truncated",
        "tool_calls",
        "tool_errors",
        "tool_latency_ms",
        *(f"eval:{e}" for e in context.evaluator_ids),
    ]
    if include_responses:
        columns.append("response_text")
    return columns


def _cell(value: object) -> str:
    return "" if value is None else str(value)


def _csv_row(
    row: ExportRow, evaluator_ids: list[str], include_responses: bool
) -> list[str]:
    cells = [
        _cell(row.case_position),
        neutralize(row.provider),
        neutralize(row.model),
        neutralize(row.status),
        _cell(row.attempts),
        _cell(row.latency_ms),
        _cell(row.input_tokens),
        _cell(row.output_tokens),
        _cell(row.total_tokens),
        neutralize(_cell(row.error_kind)),
        "true" if row.response_truncated else "false",
        _cell(row.tool_calls),
        _cell(row.tool_errors),
        _cell(row.tool_latency_ms),
        *(neutralize(_cell(row.evaluations.get(e))) for e in evaluator_ids),
    ]
    if include_responses:
        cells.append(neutralize(_cell(row.response_text)))
    return cells


def _render(rows: list[list[str]]) -> str:
    buffer = io.StringIO()
    csv.writer(buffer).writerows(rows)
    return buffer.getvalue()


async def csv_stream(
    scope: SessionScope, context: ExportContext, include_responses: bool
) -> AsyncIterator[str]:
    """Header row, then one row per result. Text cells starting with a
    formula character carry a leading single quote (documented alteration). A
    failure mid-stream is logged and re-raised so the response is aborted
    rather than ending as a short but valid-looking CSV."""
    count = 0
    try:
        yield _render([csv_columns(context, include_responses)])
        async for batch in iter_rows(
            scope, context.experiment_id, include_responses
        ):
            yield _render(
                [
                    _csv_row(r, context.evaluator_ids, include_responses)
                    for r in batch
                ]
            )
            count += len(batch)
    except Exception as exc:
        logger.error(
            "export failed experiment_id=%s format=csv rows=%d error=%s",
            context.experiment_id,
            count,
            type(exc).__name__,
        )
        raise
    logger.info(
        "export done experiment_id=%s format=csv rows=%d",
        context.experiment_id,
        count,
    )
