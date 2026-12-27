"""Export generators over seeded data: need PostgreSQL (``DATABASE_URL``)."""

import csv
import io
import json
import uuid
from collections.abc import AsyncIterator
from functools import partial
from typing import Any

import pytest
from sqlalchemy import text, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from components.core.database import SessionScope, session_scope
from components.core.enums import Role
from components.experiments.exceptions import ExperimentNotFoundError
from components.experiments.models import Experiment
from components.metrics import export
from components.metrics.dependencies import build_metrics_service
from components.metrics.export import csv_stream, json_stream, prepare_export
from components.metrics.service import MetricsService
from components.metrics.utils import neutralize
from tests.access import ROOT, seed_principal
from tests.metrics.helpers import Call, Row, seed
from tests.security.helpers import MARK, SAMPLE_IDS, SAMPLES

Factory = async_sessionmaker[AsyncSession]


def _scope(factory: Factory) -> SessionScope:
    return partial(session_scope, factory)


def _metrics(session: AsyncSession) -> MetricsService:
    return build_metrics_service(session)


TRICKY = 'a,b "quoted"\nline2 é中\U0001f600'


async def _collect(stream: AsyncIterator[str]) -> list[str]:
    return [chunk async for chunk in stream]


async def _json(
    factory: Factory, experiment_id: uuid.UUID, include: bool = True
) -> tuple[dict[str, Any], int]:
    context = await prepare_export(
        _scope(factory), ROOT, experiment_id, _metrics
    )
    chunks = await _collect(json_stream(_scope(factory), context, include))
    return json.loads("".join(chunks)), len(chunks)


async def _csv(
    factory: Factory, experiment_id: uuid.UUID, include: bool = False
) -> list[list[str]]:
    context = await prepare_export(
        _scope(factory), ROOT, experiment_id, _metrics
    )
    chunks = await _collect(csv_stream(_scope(factory), context, include))
    return list(csv.reader(io.StringIO("".join(chunks), newline="")))


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("=SUM(A1)", "'=SUM(A1)"),
        ("+1", "'+1"),
        ("-1", "'-1"),
        ("@x", "'@x"),
        ("\tx", "'\tx"),
        ("\rx", "'\rx"),
        ("plain", "plain"),
        ("", ""),
        ("a=b", "a=b"),
        ("|cmd", "'|cmd"),
        (" =1+1", "' =1+1"),
        ("  +1", "'  +1"),
        ("\n@x", "'\n@x"),
        (" \t-1", "' \t-1"),
        (" plain", " plain"),
        ("   ", "   "),
        ("a|b", "a|b"),
    ],
)
def test_neutralize(value: str, expected: str) -> None:
    assert neutralize(value) == expected


@pytest.mark.parametrize("sample", SAMPLES, ids=SAMPLE_IDS)
@pytest.mark.parametrize("lead", [" ", "  ", "\n", " \t ", "|"])
def test_neutralize_with_hostile_corpus_behind_blanks_or_pipe(
    sample: str, lead: str
) -> None:
    text = lead + sample
    starts_formula = text.lstrip(" \t\r\n\f\v").startswith(
        ("=", "+", "-", "@", "\t", "\r", "|")
    ) or text.startswith(("\t", "\r"))
    assert neutralize(text) == ("'" + text if starts_formula else text)
    if lead == "|":
        assert neutralize(text).startswith("'|")


async def test_json_export_round_trips_and_spans_batches(
    session_factory: Factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(export, "EXPORT_BATCH_SIZE", 2)
    rows = [
        Row(
            p,
            model=m,
            latency=10.0 * p,
            tokens=(p, p, 2 * p),
            text=TRICKY if p == 3 else f"r{p}",
            evals={"ex": "passed"},
        )
        for p in range(1, 6)
        for m in ("m1", "m2")
    ]
    experiment_id = await seed(
        session_factory, rows, models=("m1", "m2"), evaluators=("ex",)
    )
    doc, chunks = await _json(session_factory, experiment_id)
    assert chunks > 3  # header + several batches + trailer
    results = doc["results"]
    assert len(results) == 10
    keys = [(r["case_position"], r["model"]) for r in results]
    assert keys == sorted(keys)
    assert len(set(keys)) == 10
    assert doc["finished"] is True
    assert doc["status"] == "completed"
    assert doc["experiment"]["prompt_template"] == "{input}"
    assert doc["experiment"]["evaluator_config"]["evaluators"][0]["id"] == "ex"
    assert [t["model"] for t in doc["experiment"]["config"]["targets"]] == [
        "m1",
        "m2",
    ]
    assert len(doc["comparison"]["targets"]) == 2
    assert "pricing" in doc["comparison"]
    third = next(r for r in results if r["case_position"] == 3)
    assert third["response_text"] == TRICKY  # exact text, no prefixing
    assert third["rendered_prompt"] == "SECRET-PROMPT-3"
    assert third["evaluations"] == [{"evaluator_id": "ex", "status": "passed"}]
    assert third["total_tokens"] == 6


async def test_json_include_responses_false_omits_text(
    session_factory: Factory,
) -> None:
    experiment_id = await seed(session_factory, [Row(1, text="hidden")])
    doc, _ = await _json(session_factory, experiment_id, include=False)
    (row,) = doc["results"]
    assert "response_text" not in row
    assert "rendered_prompt" not in row
    assert row["latency_ms"] is None
    assert row["input_tokens"] is None


async def test_json_empty_experiment_is_valid(
    session_factory: Factory,
) -> None:
    experiment_id = await seed(session_factory, [])
    doc, _ = await _json(session_factory, experiment_id)
    assert doc["results"] == []


async def test_csv_export_parses_back(
    session_factory: Factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(export, "EXPORT_BATCH_SIZE", 2)
    rows = [
        Row(
            p,
            model=m,
            latency=1.5,
            tokens=(1, 2, 3),
            evals={"ex": "passed", "has": "failed"},
            text=TRICKY,
        )
        for p in range(1, 4)
        for m in ("m1", "m2")
    ]
    experiment_id = await seed(
        session_factory,
        rows,
        models=("m1", "m2"),
        evaluators=("ex", "has"),
    )
    table = await _csv(session_factory, experiment_id, include=True)
    assert table[0] == [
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
        "eval:ex",
        "eval:has",
        "response_text",
    ]
    assert len(table) == 7  # header + 3 cases x 2 targets
    first = table[1]
    assert first[:5] == ["1", "openai", "m1", "succeeded", "1"]
    assert first[5:9] == ["1.5", "1", "2", "3"]
    assert first[9] == ""
    assert first[10] == "false"
    assert first[11:14] == ["0", "0", ""]
    assert first[14:16] == ["passed", "failed"]
    assert first[16] == TRICKY
    assert all(len(r) == 14 for r in table)


async def test_csv_unknowns_are_empty_and_responses_optional(
    session_factory: Factory,
) -> None:
    experiment_id = await seed(
        session_factory,
        [Row(1, status="failed", error_kind="timeout", text="secret")],
        evaluators=("ex",),
    )
    table = await _csv(session_factory, experiment_id, include=False)
    assert "response_text" not in table[0]
    assert table[1] == [
        "1",
        "openai",
        "m1",
        "failed",
        "1",
        "",
        "",
        "",
        "",
        "timeout",
        "false",
        "0",
        "0",
        "",
        "",
    ]


async def test_csv_formula_cells_are_prefixed(
    session_factory: Factory,
) -> None:
    hostile = '=HYPERLINK("http://evil","x")'
    experiment_id = await seed(
        session_factory,
        [
            Row(1, text=hostile, model="=m"),
            Row(2, status="failed", error_kind="@kind", text="-1"),
            Row(3, text="\tTAB"),
            Row(4, text="\rCR"),
            Row(5, text="+1"),
        ],
        models=("=m", "m1"),
    )
    table = await _csv(session_factory, experiment_id, include=True)
    by_pos = {r[0]: r for r in table[1:]}
    assert by_pos["1"][2] == "'=m"
    assert by_pos["1"][-1] == "'" + hostile
    assert by_pos["2"][9] == "'@kind"
    assert by_pos["2"][-1] == "'-1"
    assert by_pos["3"][-1] == "'\tTAB"
    assert by_pos["4"][-1] == "'\rCR"
    assert by_pos["5"][-1] == "'+1"


async def test_running_experiment_exports_with_finished_false(
    session_factory: Factory,
) -> None:
    experiment_id = await seed(
        session_factory,
        [Row(1), Row(2, status="pending"), Row(3, status="running")],
    )
    async with session_factory() as session:
        await session.execute(
            update(Experiment)
            .where(Experiment.id == experiment_id)
            .values(status="running")
        )
        await session.commit()
    doc, _ = await _json(session_factory, experiment_id)
    assert doc["finished"] is False
    assert doc["status"] == "running"
    assert [r["status"] for r in doc["results"]] == [
        "succeeded",
        "pending",
        "running",
    ]
    table = await _csv(session_factory, experiment_id)
    assert len(table) == 4


async def test_unknown_experiment_raises(session_factory: Factory) -> None:
    with pytest.raises(ExperimentNotFoundError):
        await prepare_export(
            _scope(session_factory), ROOT, uuid.uuid4(), _metrics
        )


async def test_stream_failure_truncates_without_trailer(
    session_factory: Factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    experiment_id = await seed(session_factory, [Row(1), Row(2)])
    context = await prepare_export(
        _scope(session_factory), ROOT, experiment_id, _metrics
    )

    async def boom(*args: object, **kwargs: object) -> Any:
        raise RuntimeError("db gone")
        yield  # pragma: no cover

    monkeypatch.setattr(export, "iter_rows", boom)
    chunks: list[str] = []

    async def drain() -> None:
        async for chunk in json_stream(_scope(session_factory), context, True):
            chunks.append(chunk)

    with pytest.raises(RuntimeError, match="db gone"):
        await drain()
    text = "".join(chunks)
    assert not text.endswith("]}")
    with pytest.raises(json.JSONDecodeError):
        json.loads(text)


@pytest.mark.parametrize("fmt", ["json", "csv"])
async def test_failing_batch_aborts_the_stream_and_logs_no_row_content(
    session_factory: Factory,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    fmt: str,
) -> None:
    monkeypatch.setattr(export, "EXPORT_BATCH_SIZE", 2)
    experiment_id = await seed(
        session_factory, [Row(p, text=f"{MARK}{p}") for p in range(1, 6)]
    )
    context = await prepare_export(
        _scope(session_factory), ROOT, experiment_id, _metrics
    )
    original = export._read_batch
    calls = 0

    async def second_batch_fails(*args: Any, **kwargs: Any) -> Any:
        nonlocal calls
        calls += 1
        if calls == 2:
            raise RuntimeError(f"secret {MARK}")
        return await original(*args, **kwargs)

    monkeypatch.setattr(export, "_read_batch", second_batch_fails)
    stream = (json_stream if fmt == "json" else csv_stream)(
        _scope(session_factory), context, True
    )
    chunks: list[str] = []

    async def drain() -> None:
        async for chunk in stream:
            chunks.append(chunk)

    with caplog.at_level("INFO"), pytest.raises(RuntimeError):
        await drain()
    assert MARK in "".join(chunks)  # the first batch was sent
    assert "export failed" in caplog.text and "rows=2" in caplog.text
    assert "RuntimeError" in caplog.text
    assert MARK not in caplog.text and "secret" not in caplog.text
    assert "export done" not in caplog.text


@pytest.mark.parametrize("fmt", ["json", "csv"])
async def test_successful_export_logs_only_counts(
    session_factory: Factory,
    caplog: pytest.LogCaptureFixture,
    fmt: str,
) -> None:
    experiment_id = await seed(session_factory, [Row(1, text=MARK)])
    with caplog.at_level("INFO"):
        if fmt == "json":
            await _json(session_factory, experiment_id)
        else:
            await _csv(session_factory, experiment_id, True)
    assert f"export done experiment_id={experiment_id} format={fmt} rows=1" in (
        caplog.text
    )
    assert MARK not in caplog.text


async def test_keyset_query_uses_the_export_index_without_a_sort(
    session_factory: Factory,
) -> None:
    experiment_id = await seed(
        session_factory, [Row(p) for p in range(1, 4)], models=("m1", "m2")
    )
    stmt = export._batch_statement(
        experiment_id, False, (1, "p", "m", uuid.uuid4())
    )
    async with session_factory() as session:
        # Tiny tables favor a sequential scan; the question is whether the
        # index can serve the ordering at all.
        await session.execute(text("SET LOCAL enable_seqscan = off"))
        await session.execute(text("SET LOCAL enable_bitmapscan = off"))
        compiled = stmt.compile(
            session.bind, compile_kwargs={"literal_binds": True}
        )
        plan = (
            (await session.execute(text("EXPLAIN " + str(compiled))))
            .scalars()
            .all()
        )
    text_plan = "\n".join(plan)
    assert "ix_experiment_results_export_order" in text_plan
    assert "Sort" not in text_plan


async def test_prepare_export_hides_out_of_scope_experiments(
    session_factory: Factory,
) -> None:
    owner = await seed_principal(session_factory)
    experiment_id = await seed(session_factory, [Row(1)], owner=owner)
    colleague = await seed_principal(
        session_factory, Role.STAFF, owner.organization_id
    )
    admin = await seed_principal(
        session_factory, Role.ADMIN, owner.organization_id
    )
    stranger_admin = await seed_principal(session_factory, Role.ADMIN)
    for principal in (colleague, stranger_admin):
        with pytest.raises(ExperimentNotFoundError):
            await prepare_export(
                _scope(session_factory), principal, experiment_id, _metrics
            )
    for principal in (owner, admin, ROOT):
        context = await prepare_export(
            _scope(session_factory), principal, experiment_id, _metrics
        )
        assert context.experiment_id == experiment_id


async def test_truncation_flag_in_json_and_csv_with_and_without_text(
    session_factory: Factory,
) -> None:
    experiment_id = await seed(
        session_factory,
        [Row(1, text="cut", truncated=True), Row(2, text="whole")],
    )
    for include in (True, False):
        doc, _ = await _json(session_factory, experiment_id, include)
        assert [r["response_truncated"] for r in doc["results"]] == [
            True,
            False,
        ]
        table = await _csv(session_factory, experiment_id, include)
        column = table[0].index("response_truncated")
        assert [r[column] for r in table[1:]] == ["true", "false"]


async def test_rows_carry_tool_counts_and_json_carries_the_trace(
    session_factory: Factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(export, "EXPORT_BATCH_SIZE", 3)
    monkeypatch.setattr(export, "TRACE_CHUNK_SIZE", 2)
    rows = [
        Row(
            p,
            calls=[
                Call(output=f"o{p}-{i}", is_error=i == 1, latency=1.5)
                for i in range(p % 3)
            ],
        )
        for p in range(1, 8)
    ]
    experiment_id = await seed(session_factory, rows)

    doc, _ = await _json(session_factory, experiment_id)
    by_pos = {r["case_position"]: r for r in doc["results"]}
    assert len(by_pos) == 7
    assert by_pos[3]["tool_calls"] == 0
    assert by_pos[3]["tool_latency_ms"] is None
    assert by_pos[3]["tool_trace"] == []
    two = by_pos[5]
    assert (two["tool_calls"], two["tool_errors"]) == (2, 1)
    assert two["tool_latency_ms"] == 3.0
    assert [e["output"] for e in two["tool_trace"]] == ["o5-0", "o5-1"]
    assert [e["position"] for e in two["tool_trace"]] == [0, 1]
    assert two["tool_trace"][1]["is_error"] is True
    assert set(two["tool_trace"][0]) == {
        "round",
        "position",
        "tool",
        "arguments",
        "arguments_truncated",
        "output",
        "output_truncated",
        "is_error",
        "latency_ms",
    }
    # Comparison in the header carries the tool metrics.
    assert doc["comparison"]["targets"][0]["tools"]["calls"] == 7

    plain, _ = await _json(session_factory, experiment_id, include=False)
    assert all("tool_trace" not in r for r in plain["results"])
    assert sum(r["tool_calls"] for r in plain["results"]) == 7

    table = await _csv(session_factory, experiment_id)
    header = table[0]
    column = {name: header.index(name) for name in header}
    row5 = next(r for r in table[1:] if r[0] == "5")
    assert row5[column["tool_calls"]] == "2"
    assert row5[column["tool_errors"]] == "1"
    assert row5[column["tool_latency_ms"]] == "3.0"
