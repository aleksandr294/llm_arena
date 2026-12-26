from typing import Any

import pytest
from pydantic import ValidationError

from components.datasets.schemas import TestCaseCreateSchema
from components.evaluation.evaluators import build_evaluator
from components.evaluation.schemas import (
    EvaluationOutcome,
    parse_evaluator_config,
)

SECRET = "SENTINEL-tool-value"


def run(
    entry: dict[str, Any],
    calls: list[dict[str, Any]] | None,
    expected: list[dict[str, Any]] | None = None,
) -> EvaluationOutcome:
    config = parse_evaluator_config({"evaluators": [{"id": "x", **entry}]})
    return build_evaluator(config.evaluators[0]).evaluate(
        "text", None, calls, expected
    )


def call(name: str, **arguments: Any) -> dict[str, Any]:
    return {"id": "1", "name": name, "arguments": arguments}


def test_tool_called_by_name() -> None:
    entry = {"type": "tool_called", "name": "search"}
    assert run(entry, [call("search")]).status == "passed"
    out = run(entry, [call("other")])
    assert (out.status, out.details["reason"]) == ("failed", "not_called")
    assert run(entry, []).status == "failed"


def test_tool_called_min_times() -> None:
    entry = {"type": "tool_called", "name": "a", "min_times": 2}
    assert run(entry, [call("a")]).status == "failed"
    assert run(entry, [call("a"), call("a")]).status == "passed"


def test_tool_called_uses_expected_calls() -> None:
    entry = {"type": "tool_called"}
    expected = [{"name": "a"}, {"name": "b"}]
    assert run(entry, [call("a"), call("b")], expected).status == "passed"
    out = run(entry, [call("a")], expected)
    assert out.status == "failed"
    assert out.details["missing_indexes"] == [1]
    assert run(entry, [call("a")]).status == "skipped"


def test_args_match_subset_and_exact() -> None:
    expected = [{"name": "s", "arguments": {"q": "x"}}]
    subset = {"type": "tool_args_match"}
    exact = {"type": "tool_args_match", "mode": "exact"}
    calls = [call("s", q="x", n=1)]
    assert run(subset, calls, expected).status == "passed"
    assert run(exact, calls, expected).status == "failed"
    assert run(exact, [call("s", q="x")], expected).status == "passed"
    out = run(subset, [call("s", q="y")], expected)
    assert out.details == {
        "reason": "arguments_mismatch",
        "mismatched_indexes": [0],
    }
    assert run(subset, [call("t", q="x")], expected).status == "failed"


def test_args_match_skips_without_expectation_or_calls() -> None:
    entry = {"type": "tool_args_match"}
    out = run(entry, [call("s")], [{"name": "s"}])
    assert out.details["reason"] == "no_expected_arguments"
    out = run(entry, None, [{"name": "s", "arguments": {}}])
    assert (out.status, out.details["reason"]) == (
        "skipped",
        "tool_calls_unavailable",
    )


def test_max_tool_calls() -> None:
    entry = {"type": "max_tool_calls", "max_calls": 1}
    assert run(entry, []).status == "passed"
    assert run(entry, [call("a")]).status == "passed"
    out = run(entry, [call("a"), call("a")])
    assert (out.status, out.details["count"]) == ("failed", 2)


@pytest.mark.parametrize(
    "entry",
    [
        {"type": "tool_called", "name": "a"},
        {"type": "tool_args_match"},
        {"type": "max_tool_calls", "max_calls": 0},
    ],
)
def test_unrecorded_calls_are_skipped_not_invented(
    entry: dict[str, Any],
) -> None:
    expected = [{"name": "a", "arguments": {"k": 1}}]
    out = run(entry, None, expected)
    assert out.status == "skipped"
    assert out.details["reason"] == "tool_calls_unavailable"


def test_details_never_carry_tool_names_or_values() -> None:
    calls = [call(SECRET, k=SECRET)]
    expected = [{"name": "a", "arguments": {"k": SECRET + "2"}}]
    for entry in (
        {"type": "tool_called"},
        {"type": "tool_args_match"},
        {"type": "max_tool_calls", "max_calls": 0},
    ):
        assert SECRET not in str(run(entry, calls, expected).details)


@pytest.mark.parametrize(
    "entry",
    [
        {"type": "max_tool_calls"},
        {"type": "max_tool_calls", "max_calls": -1},
        {"type": "tool_called", "min_times": 0},
        {"type": "tool_called", "name": ""},
        {"type": "tool_args_match", "mode": "fuzzy"},
        {"type": "tool_args_match", "extra": 1},
    ],
)
def test_invalid_params_are_rejected(entry: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        parse_evaluator_config({"evaluators": [{"id": "x", **entry}]})


def test_case_expected_tool_calls_validation() -> None:
    ok = TestCaseCreateSchema(
        input="i", expected_tool_calls=[{"name": "a", "arguments": {"q": 1}}]
    )
    assert ok.expected_tool_calls is not None
    assert TestCaseCreateSchema(input="i").expected_tool_calls is None
    for bad in (
        [{"name": ""}],
        [{"name": "a\x00"}],
        [{"name": "a", "arguments": {"k": "\x00"}}],
        [{"name": "a", "extra": 1}],
        [{"name": "a"}] * 21,
    ):
        with pytest.raises(ValidationError):
            TestCaseCreateSchema(input="i", expected_tool_calls=bad)
