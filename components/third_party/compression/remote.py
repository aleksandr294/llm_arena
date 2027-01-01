"""Remote compressors: an HTTP endpoint or an MCP server tool.

Both send ``{"messages": [...], "tools": [...]}`` and expect
``{"messages": [...], "stats": {...}}``. The answer is untrusted and goes
through ``validation.build_result``. Errors never include response text.
"""

import json
from typing import Any

import httpx

from components.third_party.compression.base import BaseContextCompressor
from components.third_party.compression.enums import CompressionReason
from components.third_party.compression.exceptions import CompressionError
from components.third_party.compression.schemas import (
    CompressionMessageSchema,
    CompressionResultSchema,
    ToolDefinition,
)
from components.third_party.compression.validation import (
    MAX_RESPONSE_BYTES,
    build_result,
    check_request,
    parse_json_bytes,
)
from components.third_party.mcp.enums import McpErrorKind
from components.third_party.mcp.exceptions import McpError
from components.third_party.mcp.service import McpService

TOOL_NAME = "compress"

_MCP_REASONS = {
    McpErrorKind.CONNECTION: CompressionReason.CONNECTION,
    McpErrorKind.AUTH: CompressionReason.AUTH,
    McpErrorKind.TIMEOUT: CompressionReason.TIMEOUT,
    McpErrorKind.TOOL: CompressionReason.FAILED,
    McpErrorKind.MALFORMED_RESPONSE: CompressionReason.MALFORMED_RESPONSE,
}


def request_body(
    messages: list[CompressionMessageSchema],
    tools: list[ToolDefinition] | None,
) -> dict[str, Any]:
    return {
        "messages": [m.model_dump() for m in messages],
        "tools": tools or [],
    }


class HttpCompressor(BaseContextCompressor):
    """``POST url``. ``client`` must be DNS-pinned and not follow redirects
    (``build_pinned_client``); it is closed by ``aclose``."""

    def __init__(self, url: str, client: httpx.AsyncClient) -> None:
        self._url = url
        self._client = client

    def __repr__(self) -> str:  # the URL may carry a token in its query
        return "HttpCompressor()"

    async def compress(
        self,
        messages: list[CompressionMessageSchema],
        tools: list[ToolDefinition] | None = None,
    ) -> CompressionResultSchema:
        check_request(messages, tools)
        try:
            async with self._client.stream(
                "POST", self._url, json=request_body(messages, tools)
            ) as response:
                if response.status_code in (401, 403):
                    raise CompressionError(
                        CompressionReason.AUTH, "credentials rejected"
                    )
                if response.status_code != 200:
                    raise CompressionError(
                        CompressionReason.CONNECTION,
                        f"server answered HTTP {response.status_code}",
                    )
                body = bytearray()
                async for chunk in response.aiter_bytes():
                    body.extend(chunk)
                    if len(body) > MAX_RESPONSE_BYTES:
                        raise CompressionError(
                            CompressionReason.TOO_LARGE,
                            "response is too large",
                        )
        except CompressionError:
            raise
        except httpx.TimeoutException:
            raise CompressionError(
                CompressionReason.TIMEOUT, "server did not answer in time"
            ) from None
        except Exception as exc:
            # httpx errors, URL-guard rejections of the pinned transport.
            raise CompressionError(
                CompressionReason.CONNECTION,
                f"request failed ({type(exc).__name__})",
            ) from None
        return build_result(parse_json_bytes(bytes(body)), messages)

    async def aclose(self) -> None:
        await self._client.aclose()


class McpCompressor(BaseContextCompressor):
    """Calls the tool ``compress`` of an MCP server."""

    def __init__(self, service: McpService) -> None:
        self._service = service

    async def compress(
        self,
        messages: list[CompressionMessageSchema],
        tools: list[ToolDefinition] | None = None,
    ) -> CompressionResultSchema:
        check_request(messages, tools)
        try:
            result = await self._service.call_tool(
                TOOL_NAME, request_body(messages, tools)
            )
        except McpError as exc:
            raise CompressionError(
                _MCP_REASONS[exc.kind], "MCP call failed"
            ) from None
        if result.structured_content is not None:
            try:
                size = len(json.dumps(result.structured_content).encode())
            except (ValueError, TypeError):
                size = 0
            if size > MAX_RESPONSE_BYTES:
                raise CompressionError(
                    CompressionReason.TOO_LARGE, "response is too large"
                )
            payload: Any = result.structured_content
        else:
            payload = parse_json_bytes(result.text.encode())
        return build_result(payload, messages)

    async def aclose(self) -> None:
        await self._service.aclose()
