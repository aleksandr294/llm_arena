from enum import StrEnum


class McpTransport(StrEnum):
    STREAMABLE_HTTP = "streamable_http"
    SSE = "sse"


class McpAuthType(StrEnum):
    NONE = "none"
    BEARER = "bearer"
    HEADER = "header"
    BASIC = "basic"


class McpErrorKind(StrEnum):
    CONNECTION = "connection"
    AUTH = "auth"
    TIMEOUT = "timeout"
    TOOL = "tool"
    MALFORMED_RESPONSE = "malformed_response"


class UrlRejectionReason(StrEnum):
    """Why a URL was refused. For logs and tests only: never shown to
    users, because it would reveal what exists on the internal network."""

    MALFORMED = "malformed"
    SCHEME = "scheme"
    USERINFO = "userinfo"
    BLOCKED_HOST = "blocked_host"
    UNRESOLVED = "unresolved"
    BLOCKED_ADDRESS = "blocked_address"
