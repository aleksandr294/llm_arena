from typing import Any

import pytest
from pydantic import BaseModel, ValidationError, model_validator

from components.mcp_servers.utils import (
    ALWAYS_RESERVED_HEADERS,
    ARGS_MAX_BYTES,
    redacted_errors,
    validate_args,
)


def _validate(
    value: dict[str, Any], reserved: frozenset[str] = ALWAYS_RESERVED_HEADERS
) -> dict[str, Any]:
    return validate_args(value, field="additional_args", reserved=reserved)


def test_unknown_keys_kept_unchanged() -> None:
    value = {
        "region": "eu",
        "nested": {"a": [1, 2.5, None, True]},
        "headers": {"X-Trace": "1"},
    }

    assert _validate(value) == value


def test_interpreted_keys_accepted() -> None:
    _validate(
        {
            "headers": {"X-A": "1"},
            "query_params": {"q": ""},
            "timeout_seconds": 120,
        }
    )


@pytest.mark.parametrize(
    "value",
    [
        {"headers": {"X-A": "a\r\nInjected: 1"}},
        {"headers": {"X-A\n": "a"}},
        {"other": "line\nbreak"},
        {"other": ["ok", {"k\r": "v"}]},
        {"other": "nul\x00"},
    ],
)
def test_line_breaks_and_nul_rejected(value: dict[str, Any]) -> None:
    with pytest.raises(ValueError, match="NUL or line breaks") as exc:
        _validate(value)
    assert "Injected" not in str(exc.value)


def test_size_limit() -> None:
    _validate({"blob": "x" * (ARGS_MAX_BYTES - 20)})
    with pytest.raises(ValueError, match="bytes"):
        _validate({"blob": "x" * ARGS_MAX_BYTES})


def test_depth_limit() -> None:
    _validate({"a": {"b": {"c": {"d": "e"}}}})  # 4 objects deep
    with pytest.raises(ValueError, match="levels"):
        _validate({"a": {"b": {"c": {"d": {"e": {"f": 1}}}}}})


def test_hostile_depth_does_not_recurse() -> None:
    value: dict[str, Any] = {}
    for _ in range(100_000):
        value = {"a": value}
    with pytest.raises(ValueError, match="levels"):
        _validate(value)


def test_nan_rejected() -> None:
    with pytest.raises(ValueError, match="NaN"):
        _validate({"x": float("nan")})


@pytest.mark.parametrize("timeout", [0, -1, 120.5, 1000, True, "10"])
def test_invalid_timeout(timeout: Any) -> None:
    with pytest.raises(ValueError, match="timeout_seconds"):
        _validate({"timeout_seconds": timeout})


@pytest.mark.parametrize(
    "headers",
    [{"X-A": {"nested": "x"}}, {"X-A": 1}, {"": "x"}, ["X-A"], "X-A: 1"],
)
def test_headers_must_be_flat_string_map(headers: Any) -> None:
    with pytest.raises(ValueError, match="headers"):
        _validate({"headers": headers})


def test_query_params_must_be_flat_string_map() -> None:
    with pytest.raises(ValueError, match="query_params"):
        _validate({"query_params": {"q": ["a"]}})


@pytest.mark.parametrize("name", ["X Key", "X:Key", "Ключ", "X(1)"])
def test_invalid_header_name(name: str) -> None:
    with pytest.raises(ValueError, match="invalid header name"):
        _validate({"headers": {name: "v"}})


@pytest.mark.parametrize(
    "name", ["Host", "content-length", "Transfer-Encoding", "CONNECTION"]
)
def test_always_reserved_headers(name: str) -> None:
    with pytest.raises(ValueError, match="reserved"):
        _validate({"headers": {name: "v"}})


def test_auth_header_reserved_ignoring_case() -> None:
    with pytest.raises(ValueError, match="reserved"):
        _validate(
            {"headers": {"AUTHORIZATION": "v"}},
            ALWAYS_RESERVED_HEADERS | {"authorization"},
        )


class _Model(BaseModel):
    secret_args: dict[str, Any]

    @model_validator(mode="after")
    def _fail(self) -> "_Model":
        raise ValueError("rejected")


def test_redacted_errors_drop_input() -> None:
    with pytest.raises(ValidationError) as exc:
        _Model(secret_args={"headers": {"X-Tenant": "TOPSECRET"}})

    assert "TOPSECRET" in repr(exc.value.errors())  # why redaction exists
    redacted = redacted_errors(exc.value)
    assert "TOPSECRET" not in repr(redacted)
    assert redacted[0]["msg"] == "Value error, rejected"
