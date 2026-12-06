import asyncio
import contextlib
from collections.abc import Awaitable, Callable
from contextlib import AsyncExitStack
from typing import Any, Protocol

import httpx

from components.third_party.mcp.enums import McpErrorKind, McpTransport
from components.third_party.mcp.exceptions import (
    McpAuthError,
    McpConnectionError,
    McpError,
    McpTimeoutError,
    McpToolError,
)
from components.third_party.mcp.schemas import (
    McpToolResultSchema,
    McpToolSchema,
)


class McpClientPort(Protocol):
    """What ``McpService`` needs from a client. Timeouts are the service's
    job; the client only maps SDK/HTTP failures to ``McpError``."""

    async def connect(self) -> None: ...

    async def list_tools(self) -> list[McpToolSchema]: ...

    async def call_tool(
        self, name: str, arguments: dict[str, Any]
    ) -> McpToolResultSchema: ...

    async def aclose(self) -> None: ...


# Opens the transport + session on the stack and returns the SDK session.
SessionOpener = Callable[[AsyncExitStack], Awaitable[Any]]


def map_exception(exc: BaseException) -> McpError:
    """Normalize an SDK / httpx / anyio failure. Never includes the
    exception text: it may carry URLs with credentials or header values."""
    if isinstance(exc, McpError):
        return exc
    if isinstance(exc, BaseExceptionGroup):
        # The SDK runs transports in task groups; report the first cause.
        inner = [map_exception(e) for e in exc.exceptions]
        return inner[0] if inner else McpConnectionError("connection failed")
    if isinstance(exc, httpx.HTTPStatusError):
        status = exc.response.status_code
        if status in (401, 403):
            return McpAuthError(f"server rejected credentials (HTTP {status})")
        return McpConnectionError(f"server answered HTTP {status}")
    if isinstance(exc, TimeoutError | httpx.TimeoutException):
        return McpTimeoutError("server did not answer in time")
    if isinstance(exc, httpx.HTTPError | OSError | EOFError):
        return McpConnectionError("could not reach the server")
    return McpConnectionError(
        f"unexpected {type(exc).__name__}",
        kind=(
            McpErrorKind.MALFORMED_RESPONSE
            if isinstance(exc, ValueError | TypeError | AttributeError)
            else None
        ),
    )


def parse_tools(result: Any) -> list[McpToolSchema]:
    raw = getattr(result, "tools", None)
    if not isinstance(raw, list | tuple):
        raise McpConnectionError(
            "tools/list returned no tool list",
            kind=McpErrorKind.MALFORMED_RESPONSE,
        )
    tools: list[McpToolSchema] = []
    for item in raw:
        name = getattr(item, "name", None)
        schema = getattr(item, "inputSchema", None) or {}
        description = getattr(item, "description", None)
        if (
            not isinstance(name, str)
            or not name
            or not isinstance(schema, dict)
            or not (description is None or isinstance(description, str))
        ):
            raise McpConnectionError(
                "tools/list returned an invalid tool",
                kind=McpErrorKind.MALFORMED_RESPONSE,
            )
        tools.append(
            McpToolSchema(
                name=name, description=description, input_schema=schema
            )
        )
    return tools


def parse_call_result(name: str, result: Any) -> McpToolResultSchema:
    content = getattr(result, "content", None)
    if not isinstance(content, list | tuple):
        raise McpConnectionError(
            "tools/call returned no content",
            kind=McpErrorKind.MALFORMED_RESPONSE,
        )
    parts = [
        block.text
        for block in content
        if getattr(block, "type", None) == "text"
        and isinstance(getattr(block, "text", None), str)
    ]
    structured = getattr(result, "structuredContent", None)
    parsed = McpToolResultSchema(
        tool_name=name,
        text="\n".join(parts),
        is_error=getattr(result, "isError", False) is True,
        structured_content=structured if isinstance(structured, dict) else None,
    )
    if parsed.is_error:
        # Tool output is untrusted and may be large: keep it out of the
        # message; callers that need it can use call_tool's raw result.
        raise McpToolError(f"tool {name!r} reported an error")
    return parsed


class McpClient:
    """Adapter over the official ``mcp`` SDK. The SDK is imported lazily so
    importing this module never requires it."""

    def __init__(
        self,
        url: str,
        transport: McpTransport = McpTransport.STREAMABLE_HTTP,
        headers: dict[str, str] | None = None,
        *,
        http_timeout: float = 30.0,
        session_opener: SessionOpener | None = None,
    ) -> None:
        self._url = url
        self._transport = transport
        self._headers = dict(headers or {})
        self._http_timeout = http_timeout
        self._opener = (
            self._open_sdk_session if session_opener is None else session_opener
        )
        self._stack: AsyncExitStack | None = None
        self._session: Any = None

    def __repr__(self) -> str:  # headers may hold secrets
        return f"McpClient(transport={self._transport.value})"

    async def _open_sdk_session(self, stack: AsyncExitStack) -> Any:
        from mcp import ClientSession

        if self._transport is McpTransport.SSE:
            from mcp.client.sse import sse_client

            streams = await stack.enter_async_context(
                sse_client(
                    self._url,
                    headers=self._headers,
                    timeout=self._http_timeout,
                )
            )
        else:
            from mcp.client.streamable_http import (
                streamablehttp_client,
            )

            streams = await stack.enter_async_context(
                streamablehttp_client(
                    self._url,
                    headers=self._headers,
                    timeout=self._http_timeout,
                )
            )
        session = await stack.enter_async_context(
            ClientSession(streams[0], streams[1])
        )
        await session.initialize()
        return session

    async def connect(self) -> None:
        if self._session is not None:
            return
        stack = AsyncExitStack()
        try:
            self._session = await self._opener(stack)
        except asyncio.CancelledError:
            await self._discard(stack)
            raise
        except BaseException as exc:
            await self._discard(stack)
            raise map_exception(exc) from None
        self._stack = stack

    @staticmethod
    async def _discard(stack: AsyncExitStack) -> None:
        with contextlib.suppress(BaseException):
            await stack.aclose()

    def _require_session(self) -> Any:
        if self._session is None:
            raise McpConnectionError("client is not connected")
        return self._session

    async def list_tools(self) -> list[McpToolSchema]:
        session = self._require_session()
        try:
            result = await session.list_tools()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            raise map_exception(exc) from None
        return parse_tools(result)

    async def call_tool(
        self, name: str, arguments: dict[str, Any]
    ) -> McpToolResultSchema:
        session = self._require_session()
        try:
            result = await session.call_tool(name, arguments)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            raise map_exception(exc) from None
        return parse_call_result(name, result)

    async def aclose(self) -> None:
        stack, self._stack, self._session = self._stack, None, None
        if stack is not None:
            await self._discard(stack)
