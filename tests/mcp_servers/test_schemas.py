from typing import Any

import pytest
from pydantic import ValidationError

from components.mcp_servers.enums import McpAuthType
from components.mcp_servers.schemas import (
    McpServerCreateSchema,
    McpServerUpdateSchema,
    auth_params,
    auth_secret,
)
from components.mcp_servers.utils import redacted_errors

SECRET = "s3cr3t-token-VALUE"
URL = "https://mcp.example.com/mcp"


def _create(**overrides: Any) -> McpServerCreateSchema:
    data: dict[str, Any] = {
        "name": "Search",
        "url": URL,
        "transport": "streamable_http",
    }
    data.update(overrides)
    return McpServerCreateSchema.model_validate(data)


def _rejected(**overrides: Any) -> ValidationError:
    with pytest.raises(ValidationError) as exc:
        _create(**overrides)
    return exc.value


def _assert_no_leak(exc: ValidationError, *values: str) -> None:
    rendered = str(exc) + repr(redacted_errors(exc))
    for value in values:
        assert value not in rendered


def test_defaults_to_no_auth() -> None:
    server = _create()

    assert server.auth.type is McpAuthType.NONE
    assert server.additional_args == {}
    assert server.secret_args.get_secret_value() == {}


def test_name_bounded_after_case_folding() -> None:
    # 'İ' lowercases/case-folds to two code points.
    _create(name="İ" * 127)
    exc = _rejected(name="İ" * 255)
    assert exc.errors()[0]["loc"] == ("name",)


def test_name_trimmed_and_bounded() -> None:
    assert _create(name="  Search  ").name == "Search"
    for bad in ["", "   ", "x" * 256, "a\x00b"]:
        exc = _rejected(name=bad)
        assert exc.errors()[0]["loc"] == ("name",)


@pytest.mark.parametrize("transport", ["stdio", "STDIO", "websocket", ""])
def test_only_network_transports(transport: str) -> None:
    _rejected(transport=transport)


@pytest.mark.parametrize("transport", ["streamable_http", "sse"])
def test_network_transports_accepted(transport: str) -> None:
    _create(transport=transport)


@pytest.mark.parametrize(
    "url",
    [
        "http://localhost:8080/mcp",
        "https://MCP.example.com",
        "https://[2001:db8::1]:8443/x?y=1",
    ],
)
def test_valid_urls(url: str) -> None:
    assert _create(url=url).url == url


@pytest.mark.parametrize(
    "url",
    [
        "https://user:pass@mcp.example.com/mcp",
        "https://token@mcp.example.com/mcp",
        "file:///etc/passwd",
        "ftp://host/",
        "javascript:alert(1)",
        "mcp.example.com/mcp",
        "https:///nohost",
        "https://mcp.example.com/mcp#frag",
        "https://mcp.example.com/ mcp",
        "https://mcp.example.com/\nmcp",
        "https://mcp.example.com:99999/",
        "https://mcp.example.com:0/",
        "https://" + "a" * 2050 + ".com",
    ],
)
def test_invalid_urls_rejected_without_echo(url: str) -> None:
    exc = _rejected(url=url)

    assert exc.errors()[0]["loc"] == ("url",)
    _assert_no_leak(exc, "pass@", "token@", "99999", "a" * 50)


def test_bearer_requires_secret() -> None:
    _rejected(auth={"type": "bearer"})
    _rejected(auth={"type": "bearer", "secret": ""})


def test_bearer_round_trip() -> None:
    server = _create(auth={"type": "bearer", "secret": SECRET})

    assert auth_secret(server.auth) == SECRET
    assert auth_params(server.auth) == {}
    assert SECRET not in repr(server) + server.model_dump_json()


def test_api_key_header() -> None:
    server = _create(
        auth={
            "type": "api_key_header",
            "header_name": "X-Api-Key",
            "secret": SECRET,
        }
    )

    assert auth_params(server.auth) == {"header_name": "X-Api-Key"}
    assert auth_secret(server.auth) == SECRET


@pytest.mark.parametrize(
    "name", ["X Key\r\n", "X Key", "", "Host", "content-length"]
)
def test_api_key_header_name_invalid(name: str) -> None:
    _rejected(
        auth={"type": "api_key_header", "header_name": name, "secret": SECRET}
    )


def test_basic() -> None:
    server = _create(
        auth={"type": "basic", "username": "bot", "password": SECRET}
    )

    assert auth_params(server.auth) == {"username": "bot"}
    assert auth_secret(server.auth) == SECRET


@pytest.mark.parametrize("username", ["a:b", "a\nb", ""])
def test_basic_username_invalid(username: str) -> None:
    _rejected(auth={"type": "basic", "username": username, "password": SECRET})


def test_basic_requires_password() -> None:
    _rejected(auth={"type": "basic", "username": "bot"})


def test_none_with_secret_rejected() -> None:
    exc = _rejected(auth={"type": "none", "secret": SECRET})
    _assert_no_leak(exc, SECRET)


@pytest.mark.parametrize(
    "auth",
    [
        {"type": "bearer", "secret": SECRET, "header_name": "X-A"},
        {
            "type": "api_key_header",
            "header_name": "X-A",
            "secret": SECRET,
            "username": "u",
        },
        {"type": "oauth2", "secret": SECRET},
    ],
)
def test_foreign_parameters_rejected(auth: dict[str, Any]) -> None:
    exc = _rejected(auth=auth)
    _assert_no_leak(exc, SECRET)


@pytest.mark.parametrize("field", ["secret", "password"])
def test_secret_with_line_break_rejected_without_echo(field: str) -> None:
    value = SECRET + "\r\nX-Injected: 1"
    auth = (
        {"type": "bearer", "secret": value}
        if field == "secret"
        else {"type": "basic", "username": "u", "password": value}
    )
    exc = _rejected(auth=auth)
    _assert_no_leak(exc, SECRET, "X-Injected")


def test_oversized_secret_rejected() -> None:
    _rejected(auth={"type": "bearer", "secret": "x" * 4097})


def test_unknown_argument_keys_kept() -> None:
    args = {"region": "eu", "headers": {"X-Trace": "1"}}

    assert _create(additional_args=args).additional_args == args


def test_header_injection_in_args_rejected() -> None:
    _rejected(additional_args={"headers": {"X-A": "1\r\nInjected: 1"}})


def test_oversized_and_deep_args_rejected() -> None:
    _rejected(additional_args={"x": "y" * 9000})
    _rejected(secret_args={"a": {"b": {"c": {"d": {"e": {"f": 1}}}}}})


@pytest.mark.parametrize("timeout", [0, 1000])
def test_invalid_timeout(timeout: int) -> None:
    _rejected(additional_args={"timeout_seconds": timeout})


def test_nested_header_value_rejected() -> None:
    _rejected(additional_args={"headers": {"X-A": {"v": 1}}})


@pytest.mark.parametrize(
    ("auth", "header"),
    [
        ({"type": "bearer", "secret": SECRET}, "authorization"),
        (
            {"type": "basic", "username": "u", "password": SECRET},
            "Authorization",
        ),
        (
            {
                "type": "api_key_header",
                "header_name": "X-Api-Key",
                "secret": SECRET,
            },
            "x-api-key",
        ),
    ],
)
@pytest.mark.parametrize("field", ["additional_args", "secret_args"])
def test_auth_header_cannot_be_overridden(
    auth: dict[str, Any], header: str, field: str
) -> None:
    exc = _rejected(auth=auth, **{field: {"headers": {header: "x"}}})
    _assert_no_leak(exc, SECRET)


def test_authorization_allowed_without_auth() -> None:
    _create(secret_args={"headers": {"Authorization": "Token abc"}})


def test_reserved_header_rejected() -> None:
    _rejected(additional_args={"headers": {"Host": "evil.example.com"}})


def test_duplicate_header_across_sets_rejected_without_echo() -> None:
    exc = _rejected(
        additional_args={"headers": {"X-Tenant": "public"}},
        secret_args={"headers": {"x-tenant": "TENANT-SECRET"}},
    )
    _assert_no_leak(exc, "TENANT-SECRET")


def test_error_in_other_field_does_not_leak_secrets() -> None:
    exc = _rejected(
        name="",
        auth={"type": "bearer", "secret": SECRET},
        secret_args={"headers": {"X-Tenant": "TENANT-SECRET"}},
    )
    _assert_no_leak(exc, SECRET, "TENANT-SECRET")


def test_extra_fields_rejected() -> None:
    _rejected(organization_id="00000000-0000-0000-0000-000000000000")


def test_update_is_partial_and_validates_fields() -> None:
    assert McpServerUpdateSchema().model_dump(exclude_unset=True) == {}
    assert McpServerUpdateSchema(name=" New ").name == "New"
    with pytest.raises(ValidationError):
        McpServerUpdateSchema(transport="stdio")
    with pytest.raises(ValidationError):
        McpServerUpdateSchema(url="https://u:p@x.example.com")
    with pytest.raises(ValidationError):
        McpServerUpdateSchema(auth={"type": "bearer"})
