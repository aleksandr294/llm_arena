class UnsafeMCPUrlError(Exception):
    """An MCP server URL is not allowed.

    The message is safe to show to users: it never names resolved addresses
    or resolver errors. ``reason`` is a short code for server-side logs only.
    """

    PUBLIC_MESSAGE = "MCP server URL is not allowed"

    def __init__(self, reason: str) -> None:
        super().__init__(self.PUBLIC_MESSAGE)
        self.reason = reason
