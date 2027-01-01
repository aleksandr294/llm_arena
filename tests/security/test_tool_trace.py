"""Hostile tool names, arguments and outputs in the stored tool-call trace.

The unit tests need no services; the last test needs PostgreSQL
(``DATABASE_URL``) and runs the runner, the store and the API end to end.
"""

import json
import logging
import uuid
from typing import Any, cast

import pytest

from components.experiments.constants import (
    ARGUMENTS_PREVIEW_KEY,
    MAX_STORED_TOOL_ARGUMENTS_CHARS,
    MAX_STORED_TOOL_OUTPUT_CHARS,
)
from components.experiments.runner import ExperimentRunner
from components.experiments.schemas import RunProgressSchema
from components.metrics.export import ExportRow, _json_row
from components.third_party.llm.schemas import LLMToolCallSchema
from components.third_party.mcp.schemas import (
    McpToolResultSchema,
    McpToolSchema,
)
from components.third_party.mcp.service import McpService
from tests.access import Actors
from tests.experiments.helpers import (
    TOOL_SCHEMA,
    Factory,
    FakeLLM,
    make_tool_experiment,
    response,
    scope_of,
)
from tests.security.helpers import (
    MARK,
    NUL_STRIPPED,
    NUL_TEXT,
    SAMPLE_IDS,
    SAMPLES,
    huge_cases,
)


def _call(name: str, arguments: dict[str, Any]) -> LLMToolCallSchema:
    # Unvalidated on purpose: the schema already rejects lone surrogates,
    # the store must not rely on it.
    return LLMToolCallSchema.model_construct(
        id="c1", name=name, arguments=arguments
    )


def _entry(name: str, arguments: dict[str, Any], output: str) -> Any:
    progress = RunProgressSchema(attempts=1)
    progress.record(1, 0, _call(name, arguments), output, False, 1.0)
    (entry,) = progress.trace
    return entry


@pytest.mark.parametrize("sample", SAMPLES, ids=SAMPLE_IDS)
def test_hostile_text_is_stored_verbatim(sample: str) -> None:
    entry = _entry(sample, {sample: [sample, {"k": sample}]}, sample)
    assert entry.tool == sample
    assert entry.arguments == {sample: [sample, {"k": sample}]}
    assert entry.output == sample
    assert not entry.output_truncated and not entry.arguments_truncated


def test_nul_and_lone_surrogates_are_removed_everywhere() -> None:
    entry = _entry(NUL_TEXT + "\ud800", {NUL_TEXT: NUL_TEXT}, NUL_TEXT)
    assert entry.tool == NUL_STRIPPED + "�"
    assert entry.arguments == {NUL_STRIPPED: NUL_STRIPPED}
    assert entry.output == NUL_STRIPPED
    assert "\x00" not in json.dumps(entry.arguments)


@pytest.mark.parametrize("case", list(huge_cases()))
def test_huge_values_are_bounded(case: str) -> None:
    value = huge_cases()[case]()
    entry = _entry(value, {"v": value}, value)
    assert len(entry.tool) <= 255
    assert len(entry.output) <= MAX_STORED_TOOL_OUTPUT_CHARS
    encoded = json.dumps(entry.arguments)
    # A preview is a JSON string of at most the limit (escaping may grow
    # the encoding of the preview itself, not what it holds).
    if entry.arguments_truncated:
        assert list(entry.arguments) == [ARGUMENTS_PREVIEW_KEY]
        preview = entry.arguments[ARGUMENTS_PREVIEW_KEY]
        assert len(preview) <= MAX_STORED_TOOL_ARGUMENTS_CHARS
    else:
        assert len(encoded) <= MAX_STORED_TOOL_ARGUMENTS_CHARS


@pytest.mark.parametrize("sample", SAMPLES, ids=SAMPLE_IDS)
def test_export_row_round_trips_the_trace_exactly(sample: str) -> None:
    trace = [{"tool": sample, "arguments": {sample: sample}, "output": sample}]
    row = ExportRow(
        case_position=1,
        provider="openai",
        model="m1",
        status="succeeded",
        attempts=1,
        latency_ms=None,
        input_tokens=None,
        output_tokens=None,
        total_tokens=None,
        error_kind=None,
        response_truncated=False,
        evaluations={},
        rendered_prompt=None,
        response_text=None,
        tool_calls=1,
    )
    item = json.loads(json.dumps(_json_row(row, True, trace)))
    assert item["tool_trace"] == trace


class _HostileMcp:
    """Answers every call with the next corpus sample."""

    def __init__(self, outputs: list[str]) -> None:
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
        return McpToolResultSchema(tool_name=name, text=self.outputs.pop(0))

    async def aclose(self) -> None:
        return None


async def test_hostile_trace_is_stored_and_served_unchanged(
    actors: Actors,
    session_factory: Factory,
    caplog: pytest.LogCaptureFixture,
) -> None:
    server = uuid.uuid4()
    experiment_id, result_id = await make_tool_experiment(
        session_factory, server, owner=actors.principal("staff_a")
    )
    outputs = [*SAMPLES, NUL_TEXT]
    calls = tuple(
        LLMToolCallSchema(id=f"c{i}", name="read", arguments={"q": text})
        for i, text in enumerate(outputs)
    )
    # A tool name outside the allowlist is recorded as an error.
    calls += (
        LLMToolCallSchema(id="bad", name=f"x{MARK}", arguments={MARK: MARK}),
    )
    asks = response("").model_copy(update={"tool_calls": calls})
    llm = FakeLLM([asks, response("final")])
    mcp = _HostileMcp(outputs)

    async def opener(_: uuid.UUID) -> McpService:
        return cast(McpService, mcp)

    async def no_sleep(_: float) -> None:
        return None

    runner = ExperimentRunner(
        scope_of(session_factory),
        llm.as_service(),
        sleep=no_sleep,
        jitter=lambda: 0.0,
        mcp_opener=opener,
    )
    with caplog.at_level(logging.DEBUG):
        await runner.run(result_id)

    client = await actors.client("staff_a")
    page = await client.get(
        f"/api/v1/experiments/{experiment_id}/results/{result_id}"
        "/tool-calls",
        params={"limit": 100},
    )
    assert page.status_code == 200
    items = page.json()["items"]
    expected = [*SAMPLES, NUL_STRIPPED]
    assert [i["output"] for i in items[: len(expected)]] == expected
    assert [i["arguments"]["q"] for i in items[: len(expected)]] == expected
    last = items[-1]
    assert last["tool"] == f"x{MARK}"
    assert last["is_error"] is True
    assert last["arguments"] == {MARK: MARK}
    # Trace content never reaches the logs.
    assert not [r for r in caplog.records if MARK in r.getMessage()]
