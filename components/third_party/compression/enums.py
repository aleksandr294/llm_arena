from enum import StrEnum


class CompressionReason(StrEnum):
    """Why a compression failed. The error ``kind`` is always
    ``compression``; this is its normalized detail."""

    UNAVAILABLE = "unavailable"
    CONNECTION = "connection"
    AUTH = "auth"
    TIMEOUT = "timeout"
    MALFORMED_RESPONSE = "malformed_response"
    TOO_LARGE = "too_large"
    INVALID_REQUEST = "invalid_request"
    FAILED = "failed"


class BuiltinCompressor(StrEnum):
    """The closed set of in-process libraries: each needs a dependency."""

    HEADROOM = "headroom"
