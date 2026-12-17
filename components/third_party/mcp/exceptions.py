from components.third_party.mcp.enums import UrlRejectionReason

PUBLIC_REJECTION_MESSAGE = "MCP server URL is not allowed"


class McpUrlRejectedError(Exception):
    """The MCP server URL failed the SSRF checks. The message is the same
    for every reason; ``reason`` is for logs only and never holds the host
    or any address."""

    def __init__(self, reason: UrlRejectionReason) -> None:
        super().__init__(PUBLIC_REJECTION_MESSAGE)
        self.reason = reason
