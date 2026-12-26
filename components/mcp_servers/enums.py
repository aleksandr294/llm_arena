from enum import StrEnum


class McpTransport(StrEnum):
    """Network transports only: a transport that starts a local process
    (``stdio``) would run a user-configured command on the worker."""

    STREAMABLE_HTTP = "streamable_http"
    SSE = "sse"


class McpAuthType(StrEnum):
    NONE = "none"
    BEARER = "bearer"
    API_KEY_HEADER = "api_key_header"
    BASIC = "basic"


class McpTestFailureKind(StrEnum):
    """Why a connection test failed; the first four mirror
    ``McpErrorKind``."""

    CONNECTION = "connection"
    AUTH = "auth"
    TIMEOUT = "timeout"
    TOOL = "tool"
    MALFORMED_RESPONSE = "malformed_response"
    URL_REJECTED = "url_rejected"
    CREDENTIALS_UNAVAILABLE = "credentials_unavailable"
