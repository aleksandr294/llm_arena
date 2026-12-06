import base64

from pydantic import SecretStr

from components.third_party.mcp.enums import McpAuthType
from components.third_party.mcp.exceptions import McpAuthError

_DEFAULT_HEADER = "X-API-Key"


def build_headers(
    auth_type: McpAuthType,
    params: dict[str, str] | None = None,
    secret: SecretStr | None = None,
) -> dict[str, str]:
    """Request headers for a server's auth configuration.

    ``params``: ``header_name`` for ``header`` (default ``X-API-Key``),
    ``username`` for ``basic``. Errors name the problem, never the secret.
    """
    if auth_type is McpAuthType.NONE:
        return {}
    value = "" if secret is None else secret.get_secret_value()
    if not value:
        raise McpAuthError(f"a secret is required for {auth_type.value} auth")
    params = params or {}
    if auth_type is McpAuthType.BEARER:
        return {"Authorization": f"Bearer {value}"}
    if auth_type is McpAuthType.HEADER:
        name = params.get("header_name") or _DEFAULT_HEADER
        if any(c in name for c in "\r\n:") or not name.isascii():
            raise McpAuthError("invalid header_name")
        return {name: value}
    username = params.get("username")
    if not username or ":" in username:
        raise McpAuthError("basic auth needs a valid username")
    token = base64.b64encode(f"{username}:{value}".encode()).decode()
    return {"Authorization": f"Basic {token}"}
