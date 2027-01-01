"""Tool-calling loop of the runner. No database: ``_execute`` is driven
directly with fake LLM and MCP services."""

import asyncio
import uuid
from typing import Any, cast

import pytest

from components.core.database import SessionScope
from components.core.utils import tool_hash
from components.experiments import runner as runner_module
from components.experiments import schemas as schemas_module
from components.experiments.constants import (
    DEADLINE_TOOL_OUTPUT,
    MAX_STORED_TOOL_OUTPUT_CHARS,
)
from components.experiments.enums import ResultStatus
from components.experiments.runner import ExperimentRunner, _Work
from components.experiments.schemas import (
    ExperimentConfigSchema,
    McpServerSnapshotSchema,
    McpToolSnapshotSchema,
    RunProgressSchema,
)
from components.third_party.llm.enums import LLMErrorKind, ProviderName
from components.third_party.llm.schemas import (
    LLMToolCallSchema,
    LLMUsageSchema,
    ModelTargetSchema,
)
from components.third_party.mcp.exceptions import (
    McpConnectionError,
    McpTimeoutError,
)
from components.third_party.mcp.schemas import (
    McpToolResultSchema,
    McpToolSchema,
)
from components.third_party.mcp.service import McpService
from tests.experiments.helpers import FakeLLM, provider_error, response

SERVER = uuid.uuid4()
SERVER_2 = uuid.uuid4()
SCHEMA = {"type": "object", "properties": {}}


def _tool(name: str = "read", description: str = "d") -> McpToolSchema:
    return McpToolSchema(
        name=name, description=description, input_schema=SCHEMA
    )


def _snapshot(
    server_id: uuid.UUID = SERVER, names: tuple[str, ...] = ("read",)
) -> McpServerSnapshotSchema:
    return McpServerSnapshotSchema(
        server_id=server_id,
        name="s",
        tools=[
            McpToolSnapshotSchema(
                name=n,
                description="d",
                input_schema=SCHEMA,
                hash=tool_hash(n, "d", SCHEMA),
            )
            for n in names
        ],
    )


class FakeMcp:
    """Stands in for ``McpService``."""

    def __init__(
        self,
        tools: list[McpToolSchema] | None = None,
        results: list[Any] | None = None,
        delay: float = 0.0,
    ) -> None:
        self.tools = [_tool()] if tools is None else tools
        self.results = list(results or [])
        self.delay = delay
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.closed = 0
        self.started = asyncio.Event()
        self.in_flight = 0
        self.max_in_flight = 0

    async def list_tools(self) -> list[McpToolSchema]:
        return self.tools

    async def call_tool(
        self, name: str, arguments: dict[str, Any]
    ) -> McpToolResultSchema:
        self.calls.append((name, arguments))
        self.started.set()
        self.in_flight += 1
        self.max_in_flight = max(self.max_in_flight, self.in_flight)
        try:
            if self.delay:
                await asyncio.sleep(self.delay)
            item = (
                self.results.pop(0)
                if self.results
                else McpToolResultSchema(tool_name=name, text="data")
            )
            if isinstance(item, Exception):
                raise item
            return cast(McpToolResultSchema, item)
        finally:
            self.in_flight -= 1

    async def aclose(self) -> None:
        self.closed += 1


def _call(i: int = 1, name: str = "read") -> LLMToolCallSchema:
    return LLMToolCallSchema(id=f"c{i}", name=name, arguments={"p": i})


def _asks(*calls: LLMToolCallSchema, tokens: int | None = 10) -> Any:
    base = response("")
    return base.model_copy(
        update={
            "tool_calls": calls,
            "latency_ms": 100.0,
            "usage": LLMUsageSchema(
                input_tokens=tokens, output_tokens=1, total_tokens=None
            ),
        }
    )


def _runner(
    llm: FakeLLM, servers: dict[uuid.UUID, FakeMcp], **extra: Any
) -> tuple[ExperimentRunner, list[uuid.UUID]]:
    opened: list[uuid.UUID] = []

    async def opener(server_id: uuid.UUID) -> McpService:
        opened.append(server_id)
        return cast(McpService, servers[server_id])

    async def no_sleep(_: float) -> None:
        return None

    runner = ExperimentRunner(
        cast(SessionScope, None),
        llm.as_service(),
        sleep=no_sleep,
        jitter=lambda: 0.0,
        mcp_opener=opener,
        **extra,
    )
    return runner, opened


def _work(**config: Any) -> _Work:
    config.setdefault("mcp_snapshot", [_snapshot()])
    config.setdefault("max_attempts", 3)
    return _Work(
        target=ModelTargetSchema(provider=ProviderName.OPENAI, model="m1"),
        prompt="p",
        config=ExperimentConfigSchema(
            targets=[{"provider": "openai", "model": "m1"}], **config
        ),
    )


async def _run(runner: ExperimentRunner, work: _Work, attempts: int = 1) -> Any:
    return await runner._execute(work, RunProgressSchema(attempts=attempts))


async def test_tool_round_trip_sums_usage_and_latency() -> None:
    mcp = FakeMcp()
    llm = FakeLLM([_asks(_call()), response("final")])
    runner, _ = _runner(llm, {SERVER: mcp})
    outcome = await _run(runner, _work())
    assert outcome.status == ResultStatus.SUCCEEDED
    assert outcome.fields["response_text"] == "final"
    assert mcp.calls == [("read", {"p": 1})]
    # 10 + 3 input; total unknown in the first turn -> unknown overall.
    assert outcome.fields["input_tokens"] == 13
    assert outcome.fields["output_tokens"] == 5
    assert outcome.fields["total_tokens"] is None
    assert outcome.fields["latency_ms"] == 112.5
    assert mcp.closed == 1
    second = llm.calls[1][2]
    assert [m.role.value for m in second["messages"]] == ["assistant", "tool"]
    assert second["messages"][1].content == "data"
    assert [t.name for t in second["tools"]] == ["read"]


async def test_unknown_usage_in_a_turn_stays_unknown() -> None:
    llm = FakeLLM([_asks(_call(), tokens=None), response("x")])
    runner, _ = _runner(llm, {SERVER: FakeMcp()})
    outcome = await _run(runner, _work())
    assert outcome.fields["input_tokens"] is None


async def test_no_tools_keeps_plain_call() -> None:
    llm = FakeLLM()
    runner, opened = _runner(llm, {})
    outcome = await _run(runner, _work(mcp_snapshot=[]))
    assert outcome.status == ResultStatus.SUCCEEDED
    assert opened == []
    assert "tools" not in llm.calls[0][2]


async def test_rounds_are_bounded() -> None:
    llm = FakeLLM([_asks(_call(i)) for i in range(1, 6)])
    mcp = FakeMcp()
    runner, _ = _runner(llm, {SERVER: mcp})
    outcome = await _run(runner, _work(max_tool_rounds=2))
    assert outcome.status == ResultStatus.FAILED
    assert outcome.fields["error_kind"] == "tool_rounds_exceeded"
    assert len(mcp.calls) == 2
    assert len(llm.calls) == 3
    assert mcp.closed == 1


async def test_snapshot_drift_is_configuration_error() -> None:
    mcp = FakeMcp(tools=[_tool(description="changed")])
    llm = FakeLLM()
    runner, _ = _runner(llm, {SERVER: mcp})
    outcome = await _run(runner, _work())
    assert outcome.fields["error_kind"] == "configuration"
    assert llm.calls == []
    assert mcp.closed == 1


async def test_missing_tool_is_configuration_error() -> None:
    runner, _ = _runner(FakeLLM(), {SERVER: FakeMcp(tools=[])})
    outcome = await _run(runner, _work())
    assert outcome.fields["error_kind"] == "configuration"


async def test_same_tool_on_two_servers_is_configuration_error() -> None:
    servers = {SERVER: FakeMcp(), SERVER_2: FakeMcp()}
    runner, _ = _runner(FakeLLM(), servers)
    work = _work(mcp_snapshot=[_snapshot(), _snapshot(SERVER_2)])
    outcome = await _run(runner, work)
    assert outcome.fields["error_kind"] == "configuration"
    assert all(m.closed == 1 for m in servers.values())


async def test_without_opener_snapshot_fails_as_configuration() -> None:
    runner = ExperimentRunner(cast(SessionScope, None), FakeLLM().as_service())
    outcome = await _run(runner, _work())
    assert outcome.fields["error_kind"] == "configuration"


async def test_unreachable_server_fails_result() -> None:
    class Down(FakeMcp):
        async def list_tools(self) -> list[McpToolSchema]:
            raise McpConnectionError("secret url")

    mcp = Down()
    runner, _ = _runner(FakeLLM(), {SERVER: mcp})
    outcome = await _run(runner, _work())
    assert outcome.fields["error_kind"] == "mcp_unavailable"
    assert "secret" not in outcome.fields["error_message"]
    assert mcp.closed == 1


async def test_tool_errors_go_back_to_the_model() -> None:
    mcp = FakeMcp(
        results=[
            McpToolResultSchema(tool_name="read", text="boom", is_error=True),
            McpConnectionError("secret"),
            McpTimeoutError("slow"),
        ]
    )
    llm = FakeLLM(
        [
            _asks(_call(1), _call(2), _call(3), _call(4, name="other")),
            response("recovered"),
        ]
    )
    runner, _ = _runner(llm, {SERVER: mcp})
    outcome = await _run(runner, _work())
    assert outcome.status == ResultStatus.SUCCEEDED
    texts = [m.content for m in llm.calls[1][2]["messages"][1:]]
    assert texts[0] == "Error: boom"
    assert texts[1] == "Error: Tool call failed (connection)"
    assert texts[2] == "Error: Tool call failed (timeout)"
    assert "not available" in texts[3]
    assert "secret" not in " ".join(texts)
    assert len(mcp.calls) == 3


async def test_total_deadline_stops_a_slow_tool() -> None:
    mcp = FakeMcp(delay=5)
    llm = FakeLLM([_asks(_call())])
    runner, _ = _runner(llm, {SERVER: mcp})
    work = _work(timeout_seconds=0.05, max_tool_rounds=1)
    outcome = await _run(runner, work)
    assert outcome.fields["error_kind"] == "timeout"
    assert mcp.closed == 1


async def test_model_call_gets_the_remaining_time() -> None:
    llm = FakeLLM([_asks(_call()), response("x")])
    runner, _ = _runner(llm, {SERVER: FakeMcp()})
    await _run(runner, _work(timeout_seconds=30))
    assert llm.calls[1][2]["timeout_seconds"] <= 30


async def test_llm_retry_does_not_rerun_tools() -> None:
    mcp = FakeMcp()
    llm = FakeLLM(
        [
            _asks(_call()),
            provider_error(LLMErrorKind.SERVER_ERROR),
            response("done"),
        ]
    )
    runner, _ = _runner(llm, {SERVER: mcp})
    progress = RunProgressSchema(attempts=1)
    outcome = await runner._execute(_work(), progress)
    assert outcome.status == ResultStatus.SUCCEEDED
    assert len(mcp.calls) == 1
    assert progress.attempts == 2


async def test_redelivery_runs_tools_again_with_a_new_session() -> None:
    mcp = FakeMcp()
    llm = FakeLLM(
        [_asks(_call()), response("a"), _asks(_call()), response("b")]
    )
    runner, opened = _runner(llm, {SERVER: mcp})
    await _run(runner, _work())
    await _run(runner, _work())
    assert len(mcp.calls) == 2
    assert opened == [SERVER, SERVER]
    assert mcp.closed == 2


async def test_cancellation_closes_sessions() -> None:
    mcp = FakeMcp(delay=5)
    llm = FakeLLM([_asks(_call())])
    runner, _ = _runner(llm, {SERVER: mcp})
    task = asyncio.create_task(_run(runner, _work(timeout_seconds=60)))
    await asyncio.wait_for(mcp.started.wait(), 5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert mcp.closed == 1


async def test_per_server_semaphore_bounds_tool_calls() -> None:
    mcp = FakeMcp(delay=0.02)
    runner, _ = _runner(FakeLLM(), {SERVER: mcp}, max_concurrency=2)

    def llm() -> FakeLLM:
        return FakeLLM([_asks(_call(1), _call(2)), response("x")])

    async def one() -> Any:
        sub = ExperimentRunner(
            cast(SessionScope, None),
            llm().as_service(),
            mcp_opener=runner._mcp_opener,
            mcp_limiter=runner._mcp_limiter,
            max_concurrency=2,
        )
        return await _run(sub, _work())

    await asyncio.gather(*(one() for _ in range(4)))
    assert mcp.max_in_flight == 2
    assert mcp.closed == 4


# --- tool-call trace -------------------------------------------------------


async def test_trace_records_each_call_in_order() -> None:
    mcp = FakeMcp(
        results=[
            McpToolResultSchema(tool_name="read", text="one"),
            McpToolResultSchema(tool_name="read", text="bad", is_error=True),
            McpToolResultSchema(tool_name="read", text="three"),
        ]
    )
    llm = FakeLLM(
        [
            _asks(_call(1), _call(2)),
            _asks(_call(3), _call(4, name="other")),
            response("final"),
        ]
    )
    runner, _ = _runner(llm, {SERVER: mcp})
    progress = RunProgressSchema(attempts=1)
    outcome = await runner._execute(_work(), progress)
    assert outcome.status == ResultStatus.SUCCEEDED
    trace = progress.trace
    assert [(e.round, e.position, e.tool) for e in trace] == [
        (1, 0, "read"),
        (1, 1, "read"),
        (2, 0, "read"),
        (2, 1, "other"),
    ]
    assert [e.output for e in trace[:3]] == ["one", "bad", "three"]
    assert [e.is_error for e in trace] == [False, True, False, True]
    assert trace[0].arguments == {"p": 1}
    assert "not available" in trace[3].output
    assert all(e.latency_ms >= 0 for e in trace)
    assert not any(e.output_truncated or e.arguments_truncated for e in trace)


async def test_trace_keeps_calls_of_a_failed_result() -> None:
    llm = FakeLLM([_asks(_call(1)), _asks(_call(2))])
    runner, _ = _runner(llm, {SERVER: FakeMcp()})
    progress = RunProgressSchema(attempts=1)
    outcome = await runner._execute(_work(max_tool_rounds=1), progress)
    assert outcome.fields["error_kind"] == "tool_rounds_exceeded"
    assert [e.round for e in progress.trace] == [1]


async def test_trace_records_the_call_cut_by_the_deadline() -> None:
    llm = FakeLLM([_asks(_call())])
    runner, _ = _runner(llm, {SERVER: FakeMcp(delay=5)})
    progress = RunProgressSchema(attempts=1)
    work = _work(timeout_seconds=0.05, max_tool_rounds=1)
    outcome = await runner._execute(work, progress)
    assert outcome.fields["error_kind"] == "timeout"
    (entry,) = progress.trace
    assert entry.is_error
    assert entry.output == DEADLINE_TOOL_OUTPUT
    assert entry.latency_ms > 0


async def test_trace_bounds_output_and_counts_dropped_calls(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(schemas_module, "MAX_STORED_TOOL_CALLS", 2)
    big = "x" * (MAX_STORED_TOOL_OUTPUT_CHARS + 100)
    mcp = FakeMcp(results=[McpToolResultSchema(tool_name="read", text=big)])
    llm = FakeLLM([_asks(_call(1), _call(2), _call(3)), response("ok")])
    runner, _ = _runner(llm, {SERVER: mcp})
    progress = RunProgressSchema(attempts=1)
    await runner._execute(_work(), progress)
    assert len(mcp.calls) == 3  # every call still runs
    assert len(progress.trace) == 2
    assert progress.dropped_calls == 1
    first = progress.trace[0]
    assert first.output_truncated
    assert len(first.output) == MAX_STORED_TOOL_OUTPUT_CHARS


def test_with_trace_attaches_progress_to_outcome() -> None:
    progress = RunProgressSchema(attempts=1)
    call = _call()
    progress.record(1, 0, call, "out", False, 1.0)
    outcome = runner_module._with_trace(
        ExperimentRunner._failure("x", "y", 1), progress
    )
    assert [e.output for e in outcome.trace] == ["out"]
    # The fallback write has no trace.
    assert ExperimentRunner._failure("x", "y", 1).trace == ()
