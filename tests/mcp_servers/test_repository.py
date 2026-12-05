"""Integration tests: need PostgreSQL (``DATABASE_URL``)."""

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from components.mcp_servers.models import McpServer
from components.mcp_servers.repository import McpServerRepository
from components.organizations.repository import OrganizationRepository


async def _server(
    session: AsyncSession,
    name: str,
    organization_id: uuid.UUID | None,
    is_active: bool = True,
) -> McpServer:
    return await McpServerRepository(session).add(
        McpServer(
            name=name,
            name_lower=name.lower(),
            organization_id=organization_id,
            url="https://mcp.example.com",
            transport="sse",
            is_active=is_active,
        )
    )


async def test_list_scope_filters_by_organization_and_activity(
    db_session: AsyncSession,
) -> None:
    orgs = OrganizationRepository(db_session)
    org_a = (await orgs.create("A")).id
    org_b = (await orgs.create("B")).id
    await _server(db_session, "b-search", org_a)
    await _server(db_session, "A-search", org_a)
    await _server(db_session, "old", org_a, is_active=False)
    await _server(db_session, "other-org", org_b)
    await _server(db_session, "external", None)
    repo = McpServerRepository(db_session)

    active_a = [s.name for s in await repo.list_scope(org_a)]
    all_a = [
        s.name for s in await repo.list_scope(org_a, include_inactive=True)
    ]
    external = [s.name for s in await repo.list_scope(None)]

    assert active_a == ["A-search", "b-search"]
    assert all_a == ["A-search", "b-search", "old"]
    assert external == ["external"]
    assert [s.name for s in await repo.list_scope(uuid.uuid4())] == []
