"""Wiring of ``ExperimentService``: the one place where it is constructed."""

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from components.core.config import SettingsSchema
from components.core.database import SessionScope
from components.core.exceptions import CredentialDecryptionError
from components.experiments.service import (
    EnqueueResults,
    ExperimentService,
    McpToolLister,
)
from components.experiments.tools import McpOpener
from components.mcp_servers.dependencies import build_mcp_server_service
from components.mcp_servers.exceptions import (
    CredentialEncryptionNotConfiguredError,
)
from components.third_party.llm.service import LLMService
from components.third_party.mcp.exceptions import (
    McpAuthError,
    McpConnectionError,
    McpUrlRejectedError,
)
from components.third_party.mcp.service import McpService


def build_experiment_service(
    session: AsyncSession,
    llm_service: LLMService,
    enqueue: EnqueueResults,
    mcp_tools: McpToolLister | None = None,
) -> ExperimentService:
    return ExperimentService(session, llm_service, enqueue, mcp_tools)


def build_mcp_opener(
    scope: SessionScope, settings: SettingsSchema
) -> McpOpener:
    """Opener for the runner: loads the server in its own short session and
    ends it before returning, so no transaction is held while the model or
    the tools run."""

    async def open_server(server_id: uuid.UUID) -> McpService:
        async with scope() as session:
            service = build_mcp_server_service(session, settings)
            server = await service.servers.get(server_id)
            if server is None or not server.is_active:
                raise McpConnectionError("MCP server is not available")
            try:
                return await service.open_connection(server)
            except (
                CredentialDecryptionError,
                CredentialEncryptionNotConfiguredError,
            ):
                raise McpAuthError("credentials are unavailable") from None
            except McpUrlRejectedError:
                raise McpConnectionError("server URL is not allowed") from None

    return open_server
