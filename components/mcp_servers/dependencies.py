"""Wiring of ``McpServerService``: the one place where it is constructed."""

from sqlalchemy.ext.asyncio import AsyncSession

from components.core.config import SettingsSchema, split_credential_keys
from components.core.crypto import CredentialCipher
from components.mcp_servers.service import McpServerService
from components.third_party.mcp.client import McpClient
from components.third_party.mcp.enums import McpTransport
from components.third_party.mcp.service import McpService
from components.third_party.mcp.url_guard import parse_dev_http_hosts


def build_credential_cipher(
    settings: SettingsSchema,
) -> CredentialCipher | None:
    """None when ``CREDENTIALS_ENCRYPTION_KEYS`` is unset."""
    keys = settings.credentials_encryption_keys
    if keys is None:
        return None
    return CredentialCipher(split_credential_keys(keys))


def build_mcp_connection(
    url: str,
    transport: McpTransport,
    headers: dict[str, str],
    timeout: float,
) -> McpService:
    client = McpClient(url, transport, headers, http_timeout=timeout)
    return McpService(client, connect_timeout=timeout, call_timeout=timeout)


def build_mcp_server_service(
    session: AsyncSession, settings: SettingsSchema
) -> McpServerService:
    return McpServerService(
        session,
        build_credential_cipher(settings),
        connection_factory=build_mcp_connection,
        dev_http_hosts=parse_dev_http_hosts(settings.mcp_dev_http_hosts),
    )
