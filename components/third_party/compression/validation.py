"""Validation of what goes to and comes back from a compressor.

A remote answer is untrusted: its size, shape and growth are checked before
anything is used.
"""

import json
from typing import Any

from pydantic import ValidationError

from components.third_party.compression.enums import CompressionReason
from components.third_party.compression.exceptions import CompressionError
from components.third_party.compression.schemas import (
    CompressionMessageSchema,
    CompressionResultSchema,
    CompressionStatsSchema,
    ToolDefinition,
)

MAX_MESSAGES = 1000
MAX_TOTAL_CHARS = 2_000_000
MAX_RESPONSE_BYTES = 4 * 1024 * 1024
MAX_TOOLS = 256
MAX_TOOLS_BYTES = 256 * 1024
MAX_STAT_VALUE = 10**12


def total_chars(messages: list[CompressionMessageSchema]) -> int:
    return sum(len(m.content) for m in messages)


def check_request(
    messages: list[CompressionMessageSchema],
    tools: list[ToolDefinition] | None,
) -> None:
    if not messages or len(messages) > MAX_MESSAGES:
        raise CompressionError(
            CompressionReason.INVALID_REQUEST, "unsupported message count"
        )
    if total_chars(messages) > MAX_TOTAL_CHARS:
        raise CompressionError(
            CompressionReason.TOO_LARGE, "messages are too large"
        )
    if tools:
        try:
            size = len(json.dumps(tools, allow_nan=False).encode())
        except (ValueError, TypeError, RecursionError):
            raise CompressionError(
                CompressionReason.INVALID_REQUEST, "tools are not JSON"
            ) from None
        if len(tools) > MAX_TOOLS or size > MAX_TOOLS_BYTES:
            raise CompressionError(
                CompressionReason.TOO_LARGE, "tools are too large"
            )


def parse_json_bytes(body: bytes) -> Any:
    if len(body) > MAX_RESPONSE_BYTES:
        raise CompressionError(
            CompressionReason.TOO_LARGE, "response is too large"
        )
    try:
        return json.loads(body)
    except (ValueError, RecursionError):
        raise CompressionError(
            CompressionReason.MALFORMED_RESPONSE, "response is not JSON"
        ) from None


def _stat(value: Any) -> int | None:
    # bool is an int subclass; a reported count is never a flag.
    if (
        isinstance(value, int)
        and not isinstance(value, bool)
        and 0 <= value <= MAX_STAT_VALUE
    ):
        return value
    return None


def build_result(
    payload: Any, sent: list[CompressionMessageSchema]
) -> CompressionResultSchema:
    """Validate an untrusted ``{messages, stats?}`` answer against what was
    sent: known roles only, no more messages and no more text than sent."""
    if not isinstance(payload, dict) or not isinstance(
        payload.get("messages"), list
    ):
        raise CompressionError(
            CompressionReason.MALFORMED_RESPONSE, "unexpected response shape"
        )
    raw = payload["messages"]
    if not raw or len(raw) > len(sent):
        raise CompressionError(
            CompressionReason.MALFORMED_RESPONSE, "unexpected message count"
        )
    try:
        messages = [CompressionMessageSchema.model_validate(m) for m in raw]
    except ValidationError:
        raise CompressionError(
            CompressionReason.MALFORMED_RESPONSE, "invalid message"
        ) from None
    if {m.role for m in messages} - {m.role for m in sent}:
        raise CompressionError(
            CompressionReason.MALFORMED_RESPONSE, "unknown message role"
        )
    before, after = total_chars(sent), total_chars(messages)
    if after > before:
        raise CompressionError(
            CompressionReason.TOO_LARGE, "result is larger than the input"
        )
    reported = payload.get("stats")
    reported = reported if isinstance(reported, dict) else {}
    return CompressionResultSchema(
        messages=messages,
        stats=CompressionStatsSchema(
            tokens_before=_stat(reported.get("tokens_before")),
            tokens_after=_stat(reported.get("tokens_after")),
            chars_before=before,
            chars_after=after,
        ),
    )
