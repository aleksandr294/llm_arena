from enum import StrEnum


class UrlRejectionReason(StrEnum):
    """Why a URL was refused. For logs and tests only: never shown to
    users, because it would reveal what exists on the internal network."""

    MALFORMED = "malformed"
    SCHEME = "scheme"
    USERINFO = "userinfo"
    BLOCKED_HOST = "blocked_host"
    UNRESOLVED = "unresolved"
    BLOCKED_ADDRESS = "blocked_address"
