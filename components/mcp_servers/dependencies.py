"""Wiring of ``McpServerService``: the one place where it is constructed."""

from sqlalchemy.ext.asyncio import AsyncSession

from components.core.config import SettingsSchema, split_credential_keys
from components.core.crypto import CredentialCipher
from components.mcp_servers.service import McpServerService


def build_credential_cipher(
    settings: SettingsSchema,
) -> CredentialCipher | None:
    """None when ``CREDENTIALS_ENCRYPTION_KEYS`` is unset."""
    keys = settings.credentials_encryption_keys
    if keys is None:
        return None
    return CredentialCipher(split_credential_keys(keys))


def build_mcp_server_service(
    session: AsyncSession, settings: SettingsSchema
) -> McpServerService:
    return McpServerService(session, build_credential_cipher(settings))
