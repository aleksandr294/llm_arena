"""Hostile input against MCP server definitions: every sample is either
rejected with a validation error or kept unchanged, never crashes, and
secret values never appear in an error."""

import json
from typing import Any

import pytest
from pydantic import ValidationError

from components.mcp_servers.schemas import McpServerCreateSchema, auth_secret
from components.mcp_servers.utils import redacted_errors
from tests.security.helpers import (
    MARK,
    NUL_TEXT,
    SAMPLE_IDS,
    SAMPLES,
    deep_mixed,
    deep_object,
)

URL = "https://mcp.example.com/mcp"
_BREAKS = ("\x00", "\r", "\n")


def _build(**overrides: Any) -> McpServerCreateSchema | ValidationError:
    data: dict[str, Any] = {"name": "Search", "url": URL, "transport": "sse"}
    data.update(overrides)
    try:
        return McpServerCreateSchema.model_validate(data)
    except ValidationError as exc:
        return exc


def _errors_text(exc: ValidationError) -> str:
    return str(exc) + json.dumps(redacted_errors(exc), default=str)


@pytest.mark.parametrize("sample", SAMPLES, ids=SAMPLE_IDS)
def test_name(sample: str) -> None:
    result = _build(name=sample)

    assert isinstance(result, McpServerCreateSchema)
    assert result.name == sample.strip()


@pytest.mark.parametrize("sample", SAMPLES, ids=SAMPLE_IDS)
def test_url_never_echoed(sample: str) -> None:
    for url in (
        sample,
        f"https://mcp.example.com/{sample}",
        f"https://{sample}",
    ):
        result = _build(url=url)
        if isinstance(result, ValidationError):
            assert MARK not in _errors_text(result)
        else:
            assert result.url == url


@pytest.mark.parametrize("sample", SAMPLES, ids=SAMPLE_IDS)
@pytest.mark.parametrize("field", ["additional_args", "secret_args"])
def test_argument_values(sample: str, field: str) -> None:
    args = {"free": sample, "headers": {"X-Sample": sample}, "list": [sample]}
    result = _build(**{field: args})

    if any(ch in sample for ch in _BREAKS):
        assert isinstance(result, ValidationError)
        if field == "secret_args":
            assert MARK not in _errors_text(result)
        return
    assert isinstance(result, McpServerCreateSchema)
    stored = getattr(result, field)
    stored = stored if field == "additional_args" else stored.get_secret_value()
    assert stored == args


@pytest.mark.parametrize("sample", SAMPLES, ids=SAMPLE_IDS)
def test_argument_keys(sample: str) -> None:
    result = _build(additional_args={sample: "v"})

    if any(ch in sample for ch in _BREAKS):
        assert isinstance(result, ValidationError)
    else:
        assert isinstance(result, McpServerCreateSchema)
        assert result.additional_args == {sample: "v"}


@pytest.mark.parametrize("sample", SAMPLES, ids=SAMPLE_IDS)
def test_bearer_secret_never_echoed(sample: str) -> None:
    result = _build(name="", auth={"type": "bearer", "secret": sample})

    assert isinstance(result, ValidationError)
    assert MARK not in _errors_text(result)
    ok = _build(auth={"type": "bearer", "secret": sample})
    if isinstance(ok, ValidationError):
        assert any(ch in sample for ch in _BREAKS)
        assert MARK not in _errors_text(ok)
    else:
        assert auth_secret(ok.auth) == sample
        assert MARK not in repr(ok) + ok.model_dump_json()


def test_nul_rejected_everywhere() -> None:
    for overrides in (
        {"name": NUL_TEXT},
        {"url": f"https://mcp.example.com/{NUL_TEXT}"},
        {"additional_args": {"x": NUL_TEXT}},
        {"secret_args": {NUL_TEXT: "x"}},
        {"auth": {"type": "bearer", "secret": NUL_TEXT}},
    ):
        result = _build(**overrides)
        assert isinstance(result, ValidationError)
        assert MARK not in _errors_text(result)


@pytest.mark.parametrize("depth", [6, 500])
@pytest.mark.parametrize("builder", [deep_object, deep_mixed])
def test_deep_nesting_rejected(depth: int, builder: Any) -> None:
    nested = json.loads(builder(depth))

    assert isinstance(_build(additional_args={"deep": nested}), ValidationError)


def test_extreme_nesting_rejected_without_recursion_error() -> None:
    # Built iteratively: json.loads itself cannot parse this depth.
    nested: dict[str, Any] = {}
    for _ in range(100_000):
        nested = {"a": nested}

    assert isinstance(_build(secret_args={"deep": nested}), ValidationError)
