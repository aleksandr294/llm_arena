import uuid
from collections.abc import Sequence

from sqlalchemy import select

from components.core.repository import BaseRepository
from components.mcp_servers.models import McpServer


class McpServerRepository(BaseRepository[McpServer]):
    """Queries only; the scope is passed explicitly and access rules belong
    to the caller."""

    model = McpServer

    async def list_scope(
        self, organization_id: uuid.UUID | None, include_inactive: bool = False
    ) -> Sequence[McpServer]:
        """Definitions of one organization, or the external ones when
        ``organization_id`` is None, ordered by name."""
        scope = (
            McpServer.organization_id.is_(None)
            if organization_id is None
            else McpServer.organization_id == organization_id
        )
        query = select(McpServer).where(scope)
        if not include_inactive:
            query = query.where(McpServer.is_active.is_(True))
        result = await self.session.scalars(
            query.order_by(McpServer.name_lower, McpServer.id)
        )
        return result.all()
