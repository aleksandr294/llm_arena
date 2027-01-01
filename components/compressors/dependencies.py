"""Wiring of ``CompressorService``: the one place where it is built."""

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from components.compressors.service import CompressorService
from components.core.config import SettingsSchema
from components.mcp_servers.dependencies import (
    build_credential_cipher,
    build_mcp_connection,
)
from components.third_party.mcp.pinned_transport import build_pinned_client
from components.third_party.mcp.url_guard import (
    ValidatedMcpUrl,
    parse_dev_http_hosts,
)


def build_http_client(
    validated: ValidatedMcpUrl, headers: dict[str, str], timeout: float
) -> httpx.AsyncClient:
    return build_pinned_client(validated, timeout=timeout, headers=headers)


def build_compressor_service(
    session: AsyncSession, settings: SettingsSchema
) -> CompressorService:
    return CompressorService(
        session,
        build_credential_cipher(settings),
        mcp_factory=build_mcp_connection,
        http_factory=build_http_client,
        dev_http_hosts=parse_dev_http_hosts(settings.mcp_dev_http_hosts),
    )
