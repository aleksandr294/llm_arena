import uuid
from collections.abc import Sequence

from sqlalchemy import ColumnElement, select, update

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

    async def list_visible(
        self,
        organization_id: uuid.UUID | None,
        *,
        all_scopes: bool = False,
        include_inactive: bool = False,
    ) -> Sequence[McpServer]:
        """External definitions plus those of ``organization_id``; every
        definition when ``all_scopes``. Ordered by name."""
        query = select(McpServer)
        if not all_scopes:
            visible: ColumnElement[bool] = McpServer.organization_id.is_(None)
            if organization_id is not None:
                visible = visible | (
                    McpServer.organization_id == organization_id
                )
            query = query.where(visible)
        if not include_inactive:
            query = query.where(McpServer.is_active.is_(True))
        result = await self.session.scalars(
            query.order_by(McpServer.name_lower, McpServer.id)
        )
        return result.all()

    async def list_encrypted(self) -> Sequence[tuple[uuid.UUID, str]]:
        """Id and token of every definition that has credentials, in every
        scope and including inactive ones, ordered by id."""
        result = await self.session.execute(
            select(McpServer.id, McpServer.encrypted_credentials)
            .where(McpServer.encrypted_credentials.is_not(None))
            .order_by(McpServer.id)
        )
        # The WHERE clause excludes NULL tokens.
        return [(row[0], row[1]) for row in result.all() if row[1] is not None]

    async def replace_token(
        self, server_id: uuid.UUID, old_token: str, new_token: str
    ) -> bool:
        """Swap the token only if it is still ``old_token`` (a concurrent
        update wins), leaving ``updated_at`` alone: re-encryption is not an
        edit of the definition. False when the row changed meanwhile."""
        result = await self.session.execute(
            update(McpServer)
            .where(
                McpServer.id == server_id,
                McpServer.encrypted_credentials == old_token,
            )
            .values(
                encrypted_credentials=new_token,
                updated_at=McpServer.updated_at,
            )
            .execution_options(synchronize_session=False)
        )
        return bool(getattr(result, "rowcount", 0))
