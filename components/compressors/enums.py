from enum import StrEnum


class CompressorKind(StrEnum):
    BUILTIN = "builtin"
    REMOTE = "remote"


class CompressorProtocol(StrEnum):
    """How a remote compressor is called: an MCP server with the tool
    ``compress``, or ``POST {messages}`` over plain HTTP."""

    MCP = "mcp"
    HTTP = "http"


class CompressorTestFailureKind(StrEnum):
    """Why a test failed: the ``CompressionReason`` values plus the two
    failures that happen before the call."""

    UNAVAILABLE = "unavailable"
    CONNECTION = "connection"
    AUTH = "auth"
    TIMEOUT = "timeout"
    MALFORMED_RESPONSE = "malformed_response"
    TOO_LARGE = "too_large"
    INVALID_REQUEST = "invalid_request"
    FAILED = "failed"
    URL_REJECTED = "url_rejected"
    CREDENTIALS_UNAVAILABLE = "credentials_unavailable"
