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
