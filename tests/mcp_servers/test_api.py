"""Integration tests: need PostgreSQL (``DATABASE_URL``)."""

from typing import Any

import pytest
from cryptography.fernet import Fernet
from fastapi import FastAPI

from api.v1.endpoints.mcp_servers import get_mcp_server_service
from api.v1.utils import SessionDep
from components.core.crypto import CredentialCipher
from components.mcp_servers.service import McpServerService
from tests.access import Actors
from tests.mcp_servers.helpers import (
    SECRET,
    TENANT,
    Factory,
    public_resolver,
)

BASE = "/api/v1/mcp-servers"


@pytest.fixture(autouse=True, name="factory")
def _factory(app: FastAPI, actors: Actors) -> Factory:
    made = Factory()
    cipher = CredentialCipher([Fernet.generate_key().decode()])

    def build(session: SessionDep) -> McpServerService:
        return McpServerService(
            session,
            cipher,
            connection_factory=made,
            resolver=public_resolver,
        )

    app.dependency_overrides[get_mcp_server_service] = build
    return made


def _body(name: str = "Search", **overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "name": name,
        "url": "https://mcp.example.com/mcp",
        "transport": "streamable_http",
        "auth": {"type": "bearer", "secret": SECRET},
        "secret_args": {"headers": {"X-Tenant": TENANT}},
    }
    body.update(overrides)
    return body


async def test_create_returns_no_secrets(actors: Actors) -> None:
    client = await actors.client("staff_a")

    response = await client.post(BASE, json=_body())

    assert response.status_code == 201
    body = response.json()
    assert body["has_secret"] is True
    assert body["secret_args_keys"] == ["headers"]
    assert body["organization_id"] == str(actors.org_id)
    assert SECRET not in response.text
    assert TENANT not in response.text
    got = await client.get(f"{BASE}/{body['id']}")
    assert got.json() == body


async def test_org_members_share_servers_other_org_cannot_see(
    actors: Actors,
) -> None:
    created = (
        await (await actors.client("staff_a")).post(BASE, json=_body())
    ).json()

    for name, expected in (("staff_b", 200), ("admin", 200)):
        client = await actors.client(name)
        assert (await client.get(f"{BASE}/{created['id']}")).status_code == (
            expected
        )
    other = await actors.client("admin_other")
    assert (await other.get(f"{BASE}/{created['id']}")).status_code == 404
    assert (await other.get(BASE)).json() == []
    assert (
        await other.patch(f"{BASE}/{created['id']}", json={"name": "x"})
    ).status_code == 404


async def test_duplicate_name_conflicts_case_insensitively(
    actors: Actors,
) -> None:
    client = await actors.client("staff_a")
    await client.post(BASE, json=_body("Search"))

    response = await client.post(BASE, json=_body("SEARCH"))

    assert response.status_code == 409


async def test_external_server_visible_to_all_managed_by_superadmin(
    actors: Actors,
) -> None:
    root = await actors.client("superadmin")
    created = await root.post(BASE, json=_body("Global"))
    assert created.status_code == 201
    assert created.json()["organization_id"] is None
    server_id = created.json()["id"]

    for name in ("staff_a", "admin_other"):
        client = await actors.client(name)
        assert [s["id"] for s in (await client.get(BASE)).json()] == [server_id]
        assert (await client.get(f"{BASE}/{server_id}")).status_code == 200
        assert (
            await client.patch(f"{BASE}/{server_id}", json={"name": "x"})
        ).status_code == 403
        assert (await client.delete(f"{BASE}/{server_id}")).status_code == 403
    assert (
        await root.patch(f"{BASE}/{server_id}", json={"name": "Renamed"})
    ).json()["name"] == "Renamed"


async def test_update_and_deactivate(actors: Actors) -> None:
    client = await actors.client("staff_a")
    server_id = (await client.post(BASE, json=_body())).json()["id"]

    updated = await client.patch(
        f"{BASE}/{server_id}",
        json={"secret_args": {"query_params": {"k": "v"}}},
    )
    assert updated.status_code == 200
    assert updated.json()["secret_args_keys"] == ["query_params"]
    assert updated.json()["has_secret"] is True

    assert (await client.delete(f"{BASE}/{server_id}")).status_code == 204
    assert (await client.get(BASE)).json() == []
    listed = await client.get(BASE, params={"include_inactive": "true"})
    assert listed.json()[0]["is_active"] is False


async def test_blocked_url_is_rejected_on_save(
    actors: Actors, app: FastAPI
) -> None:
    client = await actors.client("staff_a")

    response = await client.post(
        BASE, json=_body(url="http://mcp.example.com/mcp")
    )

    assert response.status_code == 422
    assert response.json()["detail"] == "MCP server URL is not allowed"


async def test_test_endpoint(actors: Actors, factory: Factory) -> None:
    client = await actors.client("staff_a")
    server_id = (await client.post(BASE, json=_body())).json()["id"]

    response = await client.post(f"{BASE}/{server_id}/test")

    assert response.status_code == 200
    assert response.json()["ok"] is True
    assert factory.clients[0].headers["Authorization"] == f"Bearer {SECRET}"
    other = await actors.client("admin_other")
    assert (await other.post(f"{BASE}/{server_id}/test")).status_code == 404
