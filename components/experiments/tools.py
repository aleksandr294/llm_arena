"""MCP tools of one experiment result.

A ``ToolBox`` is created per result: it opens one MCP session per server of
the frozen snapshot, checks that the live tool definitions still match the
snapshot, and executes the tool calls of the model. No database session is
held here; the opener loads the server in its own short transaction.

Tool calls are executed again after a redelivery or a lease reclaim, so only
read-only (idempotent) tools are supported.
"""

import asyncio
import logging
import uuid
from collections.abc import Awaitable, Callable, Sequence

from components.core.utils import tool_hash
from components.experiments.schemas import McpServerSnapshotSchema
from components.third_party.llm.limiter import ProviderLimiter
from components.third_party.llm.schemas import LLMToolSchema
from components.third_party.mcp.exceptions import McpError
from components.third_party.mcp.service import McpService

logger = logging.getLogger(__name__)

# Opens (not necessarily connects) the MCP service of a stored server.
# Raises ``McpError`` and never leaves a transaction open.
McpOpener = Callable[[uuid.UUID], Awaitable[McpService]]

# Tool output is untrusted and goes back to the model, so it is bounded.
MAX_TOOL_RESULT_CHARS = 20_000
EMPTY_RESULT = "(empty result)"
CLOSE_TIMEOUT_SECONDS = 5.0


class ToolSetupError(Exception):
    """The tools cannot be used for this result. ``kind`` is the result's
    ``error_kind``; the message is safe to store."""

    def __init__(self, kind: str, message: str) -> None:
        super().__init__(message)
        self.kind = kind
        self.message = message


class ToolBox:
    def __init__(
        self,
        snapshot: Sequence[McpServerSnapshotSchema],
        opener: McpOpener | None,
        limiter: ProviderLimiter,
    ) -> None:
        self._snapshot = snapshot
        self._opener = opener
        # One semaphore per MCP server, keyed by the server id.
        self._limiter = limiter
        self._sessions: list[McpService] = []
        self._routes: dict[str, tuple[uuid.UUID, McpService]] = {}
        self.tools: list[LLMToolSchema] = []

    async def open(self) -> None:
        """Connect to every server and verify its tools. Raises
        ``ToolSetupError``; the caller still has to ``aclose``."""
        if self._opener is None:
            raise ToolSetupError(
                "configuration", "MCP tools are not available on this worker"
            )
        for server in self._snapshot:
            try:
                service = await self._opener(server.server_id)
                self._sessions.append(service)
                async with self._limiter.slot(str(server.server_id)):
                    live = await service.list_tools()
            except McpError as exc:
                raise ToolSetupError(
                    "mcp_unavailable",
                    f"MCP server is unavailable ({exc.kind.value})",
                ) from None
            offered = {tool.name: tool for tool in live}
            for frozen in server.tools:
                current = offered.get(frozen.name)
                if current is None or frozen.hash != tool_hash(
                    current.name, current.description, current.input_schema
                ):
                    # The snapshot is what the experiment was defined with.
                    raise ToolSetupError(
                        "configuration",
                        "MCP tool differs from the frozen snapshot "
                        f"(server {server.server_id}, tool {frozen.name!r})",
                    )
                if frozen.name in self._routes:
                    raise ToolSetupError(
                        "configuration",
                        f"Tool name {frozen.name!r} is offered by "
                        "several servers",
                    )
                self._routes[frozen.name] = (server.server_id, service)
                self.tools.append(
                    LLMToolSchema(
                        name=frozen.name,
                        description=frozen.description or "",
                        input_schema=frozen.input_schema,
                    )
                )

    async def call(
        self, name: str, arguments: dict[str, object]
    ) -> tuple[str, bool]:
        """Run one tool call; returns ``(text, is_error)``. A failure is
        reported to the model, not raised. Only cancellation and the
        caller's deadline escape."""
        route = self._routes.get(name)
        if route is None:
            return f"Tool {name!r} is not available", True
        server_id, service = route
        try:
            async with self._limiter.slot(str(server_id)):
                result = await service.call_tool(name, dict(arguments))
        except McpError as exc:
            # Kind only: messages may carry server text.
            return f"Tool call failed ({exc.kind.value})", True
        text = result.text.replace("\x00", "")[:MAX_TOOL_RESULT_CHARS]
        return text or EMPTY_RESULT, result.is_error

    async def aclose(self) -> None:
        """Close every session; shielded so a cancel in flight does not
        leave connections open. Never raises."""
        sessions, self._sessions = self._sessions, []
        self._routes.clear()
        for service in sessions:
            try:
                await asyncio.shield(
                    asyncio.wait_for(service.aclose(), CLOSE_TIMEOUT_SECONDS)
                )
            except Exception as exc:
                logger.warning(
                    "MCP session close failed (%s)", type(exc).__name__
                )
