import asyncio
from contextlib import AsyncExitStack
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from components.third_party.mcp.auth import build_headers
from components.third_party.mcp.client import (
    McpClient,
    map_exception,
    parse_call_result,
    parse_tools,
)
from components.third_party.mcp.enums import McpAuthType, McpErrorKind
from components.third_party.mcp.exceptions import (
    McpAuthError,
    McpConnectionError,
    McpTimeoutError,
    McpToolError,
)
from components.third_party.mcp.schemas import (
    McpToolResultSchema,
    McpToolSchema,
)
from components.third_party.mcp.service import McpService


def _status_error(code: int) -> httpx.HTTPStatusError:
    req = httpx.Request("POST", "https://mcp.test/secret-path")
    return httpx.HTTPStatusError(
        "boom", request=req, response=httpx.Response(code, request=req)
    )


# --- auth -----------------------------------------------------------------


def test_bearer_header() -> None:
    headers = build_headers(McpAuthType.BEARER, None, SecretStr("tok"))
    assert headers == {"Authorization": "Bearer tok"}


def test_custom_header_and_default() -> None:
    s = SecretStr("k")
    assert build_headers(McpAuthType.HEADER, {"header_name": "X-A"}, s) == {
        "X-A": "k"
    }
    assert build_headers(McpAuthType.HEADER, {}, s) == {"X-API-Key": "k"}


def test_basic_header() -> None:
    headers = build_headers(
        McpAuthType.BASIC, {"username": "u"}, SecretStr("p")
    )
    assert headers == {"Authorization": "Basic dTpw"}


def test_none_needs_no_secret() -> None:
    assert build_headers(McpAuthType.NONE) == {}


@pytest.mark.parametrize(
    ("auth_type", "params", "secret"),
    [
        (McpAuthType.BEARER, None, None),
        (McpAuthType.BEARER, None, SecretStr("")),
        (McpAuthType.HEADER, {"header_name": "A\r\nB"}, SecretStr("x")),
        (McpAuthType.BASIC, {}, SecretStr("x")),
        (McpAuthType.BASIC, {"username": "a:b"}, SecretStr("x")),
    ],
)
def test_auth_errors(
    auth_type: McpAuthType,
    params: dict[str, str] | None,
    secret: SecretStr | None,
) -> None:
    with pytest.raises(McpAuthError) as info:
        build_headers(auth_type, params, secret)
    assert info.value.kind is McpErrorKind.AUTH
    assert not info.value.retryable


# --- error mapping --------------------------------------------------------


@pytest.mark.parametrize("code", [401, 403])
def test_map_auth(code: int) -> None:
    err = map_exception(_status_error(code))
    assert isinstance(err, McpAuthError)
    assert "secret-path" not in str(err)


def test_map_other_http_status() -> None:
    err = map_exception(_status_error(500))
    assert isinstance(err, McpConnectionError)
    assert err.retryable


def test_map_timeouts_and_connection() -> None:
    assert isinstance(map_exception(httpx.ReadTimeout("t")), McpTimeoutError)
    assert isinstance(map_exception(TimeoutError()), McpTimeoutError)
    assert isinstance(
        map_exception(httpx.ConnectError("c")), McpConnectionError
    )
    assert map_exception(ConnectionRefusedError()).kind is (
        McpErrorKind.CONNECTION
    )


def test_map_exception_group_unwraps() -> None:
    group = ExceptionGroup("tg", [_status_error(401)])
    assert isinstance(map_exception(group), McpAuthError)


def test_map_value_error_is_malformed() -> None:
    assert map_exception(ValueError("x")).kind is (
        McpErrorKind.MALFORMED_RESPONSE
    )


# --- parsing --------------------------------------------------------------


def test_parse_tools() -> None:
    result = SimpleNamespace(
        tools=[
            SimpleNamespace(
                name="t", description="d", inputSchema={"type": "object"}
            )
        ]
    )
    assert parse_tools(result) == [
        McpToolSchema(
            name="t", description="d", input_schema={"type": "object"}
        )
    ]


@pytest.mark.parametrize(
    "result",
    [
        SimpleNamespace(),
        SimpleNamespace(tools="nope"),
        SimpleNamespace(tools=[SimpleNamespace(name="")]),
        SimpleNamespace(tools=[SimpleNamespace(name=3)]),
        SimpleNamespace(
            tools=[SimpleNamespace(name="a", inputSchema="not-a-dict")]
        ),
    ],
)
def test_parse_tools_malformed(result: Any) -> None:
    with pytest.raises(McpConnectionError) as info:
        parse_tools(result)
    assert info.value.kind is McpErrorKind.MALFORMED_RESPONSE


def test_parse_call_result_text_only() -> None:
    result = SimpleNamespace(
        content=[
            SimpleNamespace(type="text", text="a"),
            SimpleNamespace(type="image", data="zzz"),
            SimpleNamespace(type="text", text="b"),
        ],
        isError=False,
        structuredContent={"k": 1},
    )
    parsed = parse_call_result("t", result)
    assert parsed.text == "a\nb"
    assert parsed.structured_content == {"k": 1}


def test_parse_call_result_tool_error() -> None:
    result = SimpleNamespace(
        content=[SimpleNamespace(type="text", text="LEAK")], isError=True
    )
    with pytest.raises(McpToolError) as info:
        parse_call_result("t", result)
    assert info.value.kind is McpErrorKind.TOOL
    assert "LEAK" not in str(info.value)


def test_parse_call_result_malformed() -> None:
    with pytest.raises(McpConnectionError) as info:
        parse_call_result("t", SimpleNamespace(content=None))
    assert info.value.kind is McpErrorKind.MALFORMED_RESPONSE


# --- client with a fake session ------------------------------------------


class FakeSession:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.closed = False

    async def list_tools(self) -> Any:
        if self.error:
            raise self.error
        return SimpleNamespace(
            tools=[SimpleNamespace(name="t", description=None)]
        )

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> Any:
        if self.error:
            raise self.error
        return SimpleNamespace(
            content=[SimpleNamespace(type="text", text=f"{name}:{arguments}")],
            isError=False,
        )


def _client(
    session: FakeSession | None = None, fail: Exception | None = None
) -> tuple[McpClient, FakeSession]:
    sess = session or FakeSession()

    async def opener(stack: AsyncExitStack) -> Any:
        async def close() -> None:
            sess.closed = True

        stack.push_async_callback(close)
        if fail:
            raise ExceptionGroup("tg", [fail])
        return sess

    return McpClient("https://mcp.test", session_opener=opener), sess


async def test_client_roundtrip_and_close() -> None:
    client, sess = _client()
    await client.connect()
    assert [t.name for t in await client.list_tools()] == ["t"]
    result = await client.call_tool("t", {"a": 1})
    assert result.text == "t:{'a': 1}"
    await client.aclose()
    assert sess.closed
    with pytest.raises(McpConnectionError):
        await client.list_tools()


async def test_client_connect_auth_failure_cleans_up() -> None:
    client, sess = _client(fail=_status_error(401))
    with pytest.raises(McpAuthError):
        await client.connect()
    assert sess.closed


async def test_client_call_failure_is_mapped() -> None:
    client, _ = _client(FakeSession(error=httpx.ReadTimeout("t")))
    await client.connect()
    with pytest.raises(McpTimeoutError):
        await client.call_tool("t", {})


def test_client_repr_hides_headers() -> None:
    client = McpClient("https://u", headers={"Authorization": "Bearer s3"})
    assert "s3" not in repr(client)


# --- service --------------------------------------------------------------


class StubClient:
    def __init__(self, delay: float = 0.0, connect_delay: float = 0.0) -> None:
        self.delay = delay
        self.connect_delay = connect_delay
        self.connects = 0
        self.closes = 0

    async def connect(self) -> None:
        self.connects += 1
        await asyncio.sleep(self.connect_delay)

    async def list_tools(self) -> list[McpToolSchema]:
        await asyncio.sleep(self.delay)
        return [McpToolSchema(name="t")]

    async def call_tool(
        self, name: str, arguments: dict[str, Any]
    ) -> McpToolResultSchema:
        await asyncio.sleep(self.delay)
        return McpToolResultSchema(tool_name=name, text="ok")

    async def aclose(self) -> None:
        self.closes += 1


async def test_service_connects_once() -> None:
    client = StubClient()
    service = McpService(client)
    await asyncio.gather(service.list_tools(), service.call_tool("t"))
    assert client.connects == 1
    await service.aclose()
    assert client.closes == 1
    await service.list_tools()
    assert client.connects == 2


async def test_service_call_timeout() -> None:
    service = McpService(StubClient(delay=1), call_timeout=0.01)
    with pytest.raises(McpTimeoutError):
        await service.call_tool("t", {})
    with pytest.raises(McpTimeoutError):
        await service.list_tools()


async def test_service_connect_timeout_closes_client() -> None:
    client = StubClient(connect_delay=1)
    service = McpService(client, connect_timeout=0.01)
    with pytest.raises(McpTimeoutError) as info:
        await service.list_tools()
    assert info.value.retryable
    assert client.closes == 1


def test_service_rejects_bad_timeouts() -> None:
    with pytest.raises(ValueError, match="positive"):
        McpService(StubClient(), call_timeout=0)
