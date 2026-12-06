import asyncio
from typing import Any

from components.third_party.mcp.client import McpClientPort
from components.third_party.mcp.exceptions import McpTimeoutError
from components.third_party.mcp.schemas import (
    McpToolResultSchema,
    McpToolSchema,
)


class McpService:
    """Talks to one MCP server through a client. The connection is opened
    lazily, reused, and released by ``aclose``. Every remote step has an
    explicit timeout and fails as ``McpTimeoutError``."""

    def __init__(
        self,
        client: McpClientPort,
        *,
        connect_timeout: float = 10.0,
        call_timeout: float = 60.0,
    ) -> None:
        if connect_timeout <= 0 or call_timeout <= 0:
            raise ValueError("timeouts must be positive")
        self._client = client
        self._connect_timeout = connect_timeout
        self._call_timeout = call_timeout
        self._lock = asyncio.Lock()
        self._connected = False

    async def _ensure_connected(self) -> None:
        async with self._lock:
            if self._connected:
                return
            try:
                async with asyncio.timeout(self._connect_timeout):
                    await self._client.connect()
            except TimeoutError:
                await self._client.aclose()
                raise McpTimeoutError("connect timed out") from None
            self._connected = True

    async def list_tools(self) -> list[McpToolSchema]:
        await self._ensure_connected()
        try:
            async with asyncio.timeout(self._call_timeout):
                return await self._client.list_tools()
        except TimeoutError:
            raise McpTimeoutError("list_tools timed out") from None

    async def call_tool(
        self, name: str, arguments: dict[str, Any] | None = None
    ) -> McpToolResultSchema:
        await self._ensure_connected()
        try:
            async with asyncio.timeout(self._call_timeout):
                return await self._client.call_tool(name, arguments or {})
        except TimeoutError:
            raise McpTimeoutError("call_tool timed out") from None

    async def aclose(self) -> None:
        async with self._lock:
            self._connected = False
            await self._client.aclose()
