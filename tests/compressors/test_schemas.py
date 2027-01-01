import pytest
from pydantic import ValidationError

from components.compressors.schemas import (
    CompressorCreateSchema,
    CompressorUpdateSchema,
)
from components.mcp_servers.utils import redacted_errors

REMOTE = {
    "name": "C",
    "kind": "remote",
    "protocol": "http",
    "url": "https://c.example.com/x",
}


def test_builtin_and_remote_are_valid() -> None:
    builtin = CompressorCreateSchema.model_validate(
        {"name": "H", "kind": "builtin", "builtin_name": "headroom"}
    )
    assert builtin.url is None
    remote = CompressorCreateSchema.model_validate(
        {**REMOTE, "auth": {"type": "bearer", "secret": "tok"}}
    )
    assert "tok" not in repr(remote)


@pytest.mark.parametrize(
    "body",
    [
        {"name": "H", "kind": "builtin"},
        {"name": "H", "kind": "builtin", "builtin_name": "unknown"},
        {
            "name": "H",
            "kind": "builtin",
            "builtin_name": "headroom",
            "url": "https://a.example.com",
        },
        {
            "name": "H",
            "kind": "builtin",
            "builtin_name": "headroom",
            "auth": {"type": "bearer", "secret": "t"},
        },
        {
            "name": "H",
            "kind": "builtin",
            "builtin_name": "headroom",
            "secret_args": {"headers": {"A": "b"}},
        },
        {"name": "R", "kind": "remote"},
        {"name": "R", "kind": "remote", "protocol": "http"},
        {"name": "R", "kind": "remote", "url": "https://a.example.com"},
        {**REMOTE, "builtin_name": "headroom"},
        {**REMOTE, "transport": "sse"},
        {**REMOTE, "url": "ftp://a.example.com"},
        {**REMOTE, "url": "https://u:p@a.example.com"},
        {**REMOTE, "extra": 1},
        {**REMOTE, "additional_args": {"headers": {"Host": "x"}}},
        {**REMOTE, "additional_args": {"headers": {"A": "b\r\nX: y"}}},
        {**REMOTE, "name": "a\x00b"},
    ],
)
def test_invalid_definitions_are_rejected(body: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        CompressorCreateSchema.model_validate(body)


def test_errors_do_not_echo_secrets() -> None:
    with pytest.raises(ValidationError) as exc:
        CompressorCreateSchema.model_validate(
            {
                **REMOTE,
                "auth": {"type": "bearer", "secret": "LEAKME\nx"},
                "secret_args": {"headers": {"Host": "LEAKME"}},
            }
        )
    assert "LEAKME" not in str(redacted_errors(exc.value))
    assert "LEAKME" not in str(exc.value)


def test_update_cannot_change_kind_or_protocol() -> None:
    with pytest.raises(ValidationError):
        CompressorUpdateSchema.model_validate({"kind": "builtin"})
    with pytest.raises(ValidationError):
        CompressorUpdateSchema.model_validate({"protocol": "mcp"})
