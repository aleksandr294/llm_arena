"""External MCP servers in the panel (superadmin only, secrets write-only)."""

import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from cryptography.fernet import Fernet
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine

from components.core.crypto import CredentialCipher
from components.mcp_servers.models import McpServer
from tests.access import PASSWORD
from tests.admin.helpers import World
from tests.admin.panel_process import API, Panel

KEY = Fernet.generate_key().decode()
SECRET = "panel-secret-VALUE-1"
NEW_SECRET = "panel-secret-VALUE-2"
ARG_VALUE = "ARG-SECRET-VALUE"


@pytest.fixture
def mcp_panel(emails: dict[str, str]) -> Iterator[Panel]:
    running = Panel(extra_env={"CREDENTIALS_ENCRYPTION_KEYS": KEY})
    yield running
    running.close()


def _body(name: str = "Docs", **extra: Any) -> dict[str, Any]:
    return {
        "name": name,
        "url": "https://mcp.example.com/mcp",
        "transport": "streamable_http",
        "auth_type": "bearer",
        "secret": SECRET,
        "secret_args": {"x-token": ARG_VALUE},
        **extra,
    }


def _add(panel: Panel, client: str, body: object) -> Any:
    return panel.request(client, "POST", f"{API}/add/McpServer", json_body=body)


def _change(panel: Panel, client: str, row: object, body: object) -> Any:
    return panel.request(
        client, "PATCH", f"{API}/change/McpServer/{row}", json_body=body
    )


async def _rows(engine: AsyncEngine) -> list[McpServer]:
    async with engine.connect() as conn:
        result = await conn.execute(select(McpServer).order_by(McpServer.name))
        return list(result.all())  # type: ignore[arg-type]


def _decrypt(token: str | None) -> dict[str, Any]:
    assert token is not None
    return CredentialCipher([KEY]).decrypt(token)


async def test_superadmin_creates_an_external_server(
    mcp_panel: Panel, engine: AsyncEngine, world: World, emails: dict[str, str]
) -> None:
    mcp_panel.sign_in("root", emails["superadmin"], PASSWORD)
    reply = _add(
        mcp_panel,
        "root",
        _body(organization_id=str(world.org_ids["a"]), owner_id=None),
    )
    assert reply.status == 200, reply.text
    (row,) = await _rows(engine)
    assert row.organization_id is None
    assert row.owner_id == world.principals["superadmin"].user_id
    assert row.has_secret is True
    assert row.secret_args_keys == ["x-token"]
    assert _decrypt(row.encrypted_credentials) == {
        "secret": SECRET,
        "secret_args": {"x-token": ARG_VALUE},
    }


async def test_secrets_are_never_returned(
    mcp_panel: Panel, engine: AsyncEngine, world: World, emails: dict[str, str]
) -> None:
    mcp_panel.sign_in("root", emails["superadmin"], PASSWORD)
    created = _add(mcp_panel, "root", _body())
    (row,) = await _rows(engine)
    token = row.encrypted_credentials
    texts = [
        created.text,
        mcp_panel.get("root", "/list/McpServer").text,
        mcp_panel.get("root", f"/retrieve/McpServer/{row.id}").text,
        mcp_panel.get("root", "/configuration").text,
        _change(mcp_panel, "root", row.id, {"name": "Renamed"}).text,
    ]
    for text in texts:
        for hidden in (SECRET, ARG_VALUE, token):
            assert hidden not in text
    detail = mcp_panel.get("root", f"/retrieve/McpServer/{row.id}").json()
    assert detail["has_secret"] is True
    assert detail["secret_args_keys"] == ["x-token"]
    assert "encrypted_credentials" not in detail
    assert "secret" not in detail
    assert "secret_args" not in detail


async def test_change_replaces_or_keeps_the_secret(
    mcp_panel: Panel, engine: AsyncEngine, world: World, emails: dict[str, str]
) -> None:
    mcp_panel.sign_in("root", emails["superadmin"], PASSWORD)
    assert _add(mcp_panel, "root", _body()).status == 200
    (row,) = await _rows(engine)

    # The whole form sent back with empty secret inputs keeps credentials.
    keep = {
        "name": "Docs2",
        "auth_type": "bearer",
        "auth_params": {},
        "secret": "",
        "secret_args": "",
    }
    assert _change(mcp_panel, "root", row.id, keep).status == 200
    (kept,) = await _rows(engine)
    assert kept.name == "Docs2"
    assert kept.encrypted_credentials == row.encrypted_credentials

    replace = {"secret": NEW_SECRET, "secret_args": '{"k": "v"}'}
    assert _change(mcp_panel, "root", row.id, replace).status == 200
    (replaced,) = await _rows(engine)
    assert _decrypt(replaced.encrypted_credentials) == {
        "secret": NEW_SECRET,
        "secret_args": {"k": "v"},
    }
    assert replaced.secret_args_keys == ["k"]


async def test_server_set_fields_are_ignored_on_change(
    mcp_panel: Panel, engine: AsyncEngine, world: World, emails: dict[str, str]
) -> None:
    mcp_panel.sign_in("root", emails["superadmin"], PASSWORD)
    assert _add(mcp_panel, "root", _body()).status == 200
    (row,) = await _rows(engine)
    forged = {
        "organization_id": str(world.org_ids["a"]),
        "owner_id": str(uuid.uuid4()),
        "has_secret": False,
        "secret_args_keys": [],
        "encrypted_credentials": "x",
        "name_lower": "x",
    }
    assert _change(mcp_panel, "root", row.id, forged).status == 200
    (after,) = await _rows(engine)
    for column in (
        "organization_id",
        "owner_id",
        "has_secret",
        "secret_args_keys",
        "encrypted_credentials",
        "name_lower",
    ):
        assert getattr(after, column) == getattr(row, column)


async def test_deactivate_but_never_reactivate(
    mcp_panel: Panel, engine: AsyncEngine, world: World, emails: dict[str, str]
) -> None:
    mcp_panel.sign_in("root", emails["superadmin"], PASSWORD)
    assert _add(mcp_panel, "root", _body()).status == 200
    (row,) = await _rows(engine)
    assert (
        _change(mcp_panel, "root", row.id, {"is_active": False}).status == 200
    )
    assert (await _rows(engine))[0].is_active is False
    assert _change(mcp_panel, "root", row.id, {"is_active": True}).status == 422
    assert _change(mcp_panel, "root", row.id, {"is_active": "no"}).status == 422
    delete = mcp_panel.request(
        "root", "DELETE", f"{API}/delete/McpServer/{row.id}"
    )
    assert delete.status == 403


async def test_rejected_input_creates_nothing_and_hides_values(
    mcp_panel: Panel, engine: AsyncEngine, world: World, emails: dict[str, str]
) -> None:
    mcp_panel.sign_in("root", emails["superadmin"], PASSWORD)
    bad = [
        _body(url="ftp://mcp.example.com"),
        _body(transport="stdio"),
        _body(secret=SECRET + "\nInjected: 1"),
        _body(secret_args="{not json " + ARG_VALUE),
        _body(auth_type="bearer", secret=""),
        _body(secret_args={"headers": {"Authorization": ARG_VALUE}}),
    ]
    for body in bad:
        reply = _add(mcp_panel, "root", body)
        assert reply.status == 422, body
        for hidden in (SECRET, ARG_VALUE):
            assert hidden not in reply.text
    assert await _rows(engine) == []


async def test_duplicate_name_is_a_conflict(
    mcp_panel: Panel, engine: AsyncEngine, world: World, emails: dict[str, str]
) -> None:
    mcp_panel.sign_in("root", emails["superadmin"], PASSWORD)
    assert _add(mcp_panel, "root", _body("Docs")).status == 200
    assert _add(mcp_panel, "root", _body("DOCS")).status == 409
    assert len(await _rows(engine)) == 1


@pytest.mark.parametrize("actor", ["staff_a", "admin_a", "admin_b"])
async def test_other_roles_see_and_change_nothing(
    mcp_panel: Panel,
    engine: AsyncEngine,
    world: World,
    emails: dict[str, str],
    actor: str,
) -> None:
    mcp_panel.sign_in("root", emails["superadmin"], PASSWORD)
    assert _add(mcp_panel, "root", _body()).status == 200
    (row,) = await _rows(engine)

    mcp_panel.sign_in("c", emails[actor], PASSWORD)
    assert _add(mcp_panel, "c", _body("Other")).status == 403
    assert _change(mcp_panel, "c", row.id, {"name": "Hijack"}).status == 403
    assert mcp_panel.get("c", f"/retrieve/McpServer/{row.id}").status == 404
    assert mcp_panel.get("c", "/list/McpServer").json()["results"] == []
    assert [r.name for r in await _rows(engine)] == ["Docs"]


async def test_organization_servers_are_not_listed(
    mcp_panel: Panel,
    engine: AsyncEngine,
    session_factory: Any,
    world: World,
    emails: dict[str, str],
) -> None:
    async with session_factory() as session:
        session.add(
            McpServer(
                organization_id=world.org_ids["a"],
                name="Tenant",
                name_lower="tenant",
                url="https://mcp.example.com/t",
                transport="sse",
            )
        )
        await session.commit()
    mcp_panel.sign_in("root", emails["superadmin"], PASSWORD)
    assert _add(mcp_panel, "root", _body()).status == 200
    names = [
        r["name"]
        for r in mcp_panel.get("root", "/list/McpServer").json()["results"]
    ]
    assert names == ["Docs"]
    (tenant,) = [r for r in await _rows(engine) if r.name == "Tenant"]
    assert (
        mcp_panel.get("root", f"/retrieve/McpServer/{tenant.id}").status == 404
    )
    assert _change(mcp_panel, "root", tenant.id, {"name": "X"}).status == 404


async def test_permissions_and_missing_encryption_key(
    engine: AsyncEngine, world: World, emails: dict[str, str]
) -> None:
    panel = Panel()  # no CREDENTIALS_ENCRYPTION_KEYS
    try:
        panel.sign_in("root", emails["superadmin"], PASSWORD)
        models = panel.get("root", "/configuration").json()["models"]
        server = next(m for m in models if m["name"] == "McpServer")
        assert server["permissions"] == ["Add", "Change"]
        reply = _add(panel, "root", _body())
        assert reply.status == 409
        assert SECRET not in reply.text
        assert await _rows(engine) == []
        # Without credentials nothing needs the key.
        plain = {
            "name": "Open",
            "url": "https://mcp.example.com/open",
            "transport": "sse",
            "auth_type": "none",
        }
        assert _add(panel, "root", plain).status == 200
    finally:
        panel.close()
