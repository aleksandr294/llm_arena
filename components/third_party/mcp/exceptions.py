from components.third_party.mcp.enums import McpErrorKind

RETRYABLE_KINDS: frozenset[McpErrorKind] = frozenset(
    {McpErrorKind.CONNECTION, McpErrorKind.TIMEOUT}
)


class McpError(Exception):
    """Normalized MCP failure. Messages must never contain secrets, header
    values or tool arguments/results."""

    default_kind: McpErrorKind = McpErrorKind.CONNECTION

    def __init__(
        self,
        message: str = "",
        *,
        kind: McpErrorKind | None = None,
    ) -> None:
        self.kind = self.default_kind if kind is None else kind
        self.retryable = self.kind in RETRYABLE_KINDS
        super().__init__(
            f"mcp: {self.kind.value}: {message or self.kind.value}"
        )


class McpConnectionError(McpError):
    """The server cannot be reached, dropped the connection or answered
    with an unusable payload (kind ``malformed_response``)."""

    default_kind = McpErrorKind.CONNECTION


class McpAuthError(McpError):
    """Credentials are missing, invalid or rejected (HTTP 401/403)."""

    default_kind = McpErrorKind.AUTH


class McpTimeoutError(McpError):
    default_kind = McpErrorKind.TIMEOUT


class McpToolError(McpError):
    """The server executed the tool and flagged the result as an error."""

    default_kind = McpErrorKind.TOOL
