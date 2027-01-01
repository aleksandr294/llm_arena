"""Integration tests: need PostgreSQL (``DATABASE_URL``). The runner stores
the tool-call trace together with the outcome."""

import uuid
from datetime import timedelta
from typing import Any, cast

from sqlalchemy import func, select, update

from components.experiments.dependencies import build_experiment_service
from components.experiments.enums import ExperimentStatus, ResultStatus
from components.experiments.models import (
    Experiment,
    ExperimentResult,
    ExperimentToolCall,
)
from components.experiments.runner import ExperimentRunner
from components.third_party.llm.enums import LLMErrorKind
from components.third_party.llm.schemas import LLMToolCallSchema
from components.third_party.mcp.schemas import (
    McpToolResultSchema,
    McpToolSchema,
)
from components.third_party.mcp.service import McpService
from tests.access import ROOT
from tests.experiments.helpers import (
    TOOL_SCHEMA,
    Factory,
    FakeLLM,
    make_tool_experiment,
    provider_error,
    response,
    scope_of,
)

SERVER = uuid.uuid4()


class _Mcp:
    def __init__(self, outputs: list[McpToolResultSchema]) -> None:
        self.outputs = list(outputs)

    async def list_tools(self) -> list[McpToolSchema]:
        return [
            McpToolSchema(
                name="read", description="d", input_schema=TOOL_SCHEMA
            )
        ]

    async def call_tool(
        self, name: str, arguments: dict[str, Any]
    ) -> McpToolResultSchema:
        if self.outputs:
            return self.outputs.pop(0)
        return McpToolResultSchema(tool_name=name, text="data")

    async def aclose(self) -> None:
        return None


def _asks(*names: str) -> Any:
    calls = tuple(
        LLMToolCallSchema(id=f"c{i}", name=n, arguments={"i": i})
        for i, n in enumerate(names)
    )
    return response("").model_copy(update={"tool_calls": calls})


async def _tool_experiment(factory: Factory) -> tuple[uuid.UUID, uuid.UUID]:
    return await make_tool_experiment(factory, SERVER)


def _runner(factory: Factory, llm: FakeLLM, mcp: _Mcp) -> ExperimentRunner:
    async def opener(_: uuid.UUID) -> McpService:
        return cast(McpService, mcp)

    async def no_sleep(_: float) -> None:
        return None

    return ExperimentRunner(
        scope_of(factory),
        llm.as_service(),
        sleep=no_sleep,
        jitter=lambda: 0.0,
        mcp_opener=opener,
    )


async def _trace(
    factory: Factory, result_id: uuid.UUID
) -> list[ExperimentToolCall]:
    async with factory() as s:
        rows = await s.scalars(
            select(ExperimentToolCall)
            .where(ExperimentToolCall.result_id == result_id)
            .order_by(ExperimentToolCall.round, ExperimentToolCall.position)
        )
        return list(rows.all())


async def test_trace_is_stored_with_the_outcome(
    session_factory: Factory,
) -> None:
    _, result_id = await _tool_experiment(session_factory)
    mcp = _Mcp(
        [
            McpToolResultSchema(tool_name="read", text="first"),
            McpToolResultSchema(tool_name="read", text="oops", is_error=True),
        ]
    )
    llm = FakeLLM([_asks("read", "read"), response("final")])
    await _runner(session_factory, llm, mcp).run(result_id)

    rows = await _trace(session_factory, result_id)
    assert [(r.round, r.position, r.tool) for r in rows] == [
        (1, 0, "read"),
        (1, 1, "read"),
    ]
    assert [r.output for r in rows] == ["first", "oops"]
    assert [r.is_error for r in rows] == [False, True]
    assert rows[1].arguments == {"i": 1}
    assert all(r.latency_ms >= 0 for r in rows)
    async with session_factory() as s:
        result = await s.get(ExperimentResult, result_id)
        assert result is not None
        assert result.status == ResultStatus.SUCCEEDED


async def test_failed_result_keeps_its_trace(session_factory: Factory) -> None:
    _, result_id = await _tool_experiment(session_factory)
    llm = FakeLLM([_asks("read"), provider_error(LLMErrorKind.AUTHENTICATION)])
    await _runner(session_factory, llm, _Mcp([])).run(result_id)
    async with session_factory() as s:
        result = await s.get(ExperimentResult, result_id)
        assert result is not None
        assert result.status == ResultStatus.FAILED
    assert len(await _trace(session_factory, result_id)) == 1


async def test_stale_outcome_stores_no_trace(session_factory: Factory) -> None:
    _, result_id = await _tool_experiment(session_factory)

    class Reclaims(_Mcp):
        async def call_tool(
            self, name: str, arguments: dict[str, Any]
        ) -> McpToolResultSchema:
            # Another worker takes the claim over meanwhile.
            async with session_factory() as s:
                await s.execute(
                    update(ExperimentResult)
                    .where(ExperimentResult.id == result_id)
                    .values(started_at=func.now() - timedelta(hours=1))
                )
                await s.commit()
            return await super().call_tool(name, arguments)

    llm = FakeLLM([_asks("read"), response("final")])
    await _runner(session_factory, llm, Reclaims([])).run(result_id)
    assert await _trace(session_factory, result_id) == []


async def test_retry_failed_replaces_the_trace(
    session_factory: Factory,
) -> None:
    experiment_id, result_id = await _tool_experiment(session_factory)
    failing = FakeLLM([_asks("read", "read"), _asks("read")] * 3)
    await _runner(session_factory, failing, _Mcp([])).run(result_id)
    assert len(await _trace(session_factory, result_id)) > 0

    async with session_factory() as s:
        service = build_experiment_service(
            s, FakeLLM().as_service(), _no_enqueue
        )
        experiment = await s.get(Experiment, experiment_id)
        assert experiment is not None
        assert experiment.status == ExperimentStatus.FAILED
        await service.retry_failed(ROOT, experiment_id)
    assert await _trace(session_factory, result_id) == []

    llm = FakeLLM([_asks("read"), response("final")])
    await _runner(session_factory, llm, _Mcp([])).run(result_id)
    rows = await _trace(session_factory, result_id)
    assert [(r.round, r.position) for r in rows] == [(1, 0)]


async def _no_enqueue(_: Any) -> None:
    return None
