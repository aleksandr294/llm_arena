"""Integration tests: need PostgreSQL (``DATABASE_URL``)."""

from typing import Any

import pytest
from cryptography.fernet import Fernet
from fastapi import FastAPI

from api.v1.endpoints.compressors import get_compressor_service
from api.v1.utils import SessionDep
from components.compressors.service import CompressorService
from components.core.crypto import CredentialCipher
from tests.access import Actors
from tests.compressors.helpers import SECRET, TENANT, HttpFactory
from tests.mcp_servers.helpers import public_resolver

BASE = "/api/v1/compressors"


@pytest.fixture(autouse=True, name="http")
def _http(app: FastAPI, actors: Actors) -> HttpFactory:
    made = HttpFactory()
    cipher = CredentialCipher([Fernet.generate_key().decode()])

    def build(session: SessionDep) -> CompressorService:
        return CompressorService(
            session, cipher, http_factory=made, resolver=public_resolver
        )

    app.dependency_overrides[get_compressor_service] = build
    return made


def _remote(name: str = "Squeeze", **overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "name": name,
        "kind": "remote",
        "protocol": "http",
        "url": "https://c.example.com/compress",
        "auth": {"type": "bearer", "secret": SECRET},
        "secret_args": {"headers": {"X-Tenant": TENANT}},
    }
    body.update(overrides)
    return body


async def test_create_remote_returns_no_secrets(actors: Actors) -> None:
    client = await actors.client("staff_a")

    response = await client.post(BASE, json=_remote())

    assert response.status_code == 201
    body = response.json()
    assert body["has_secret"] is True
    assert body["secret_args_keys"] == ["headers"]
    assert body["organization_id"] == str(actors.org_id)
    assert SECRET not in response.text
    assert TENANT not in response.text
    assert (await client.get(f"{BASE}/{body['id']}")).json() == body


async def test_create_builtin_and_test_reports_unavailable_or_ok(
    actors: Actors,
) -> None:
    client = await actors.client("staff_a")
    created = await client.post(
        BASE, json={"name": "H", "kind": "builtin", "builtin_name": "headroom"}
    )
    assert created.status_code == 201
    assert created.json()["url"] is None

    tested = await client.post(f"{BASE}/{created.json()['id']}/test")

    # Headroom is an optional dependency: either it runs or it is reported.
    assert tested.status_code == 200
    body = tested.json()
    assert body["ok"] or body["error_kind"] in ("unavailable", "failed")


async def test_test_endpoint_compresses_sample(actors: Actors) -> None:
    client = await actors.client("staff_a")
    item_id = (await client.post(BASE, json=_remote())).json()["id"]

    response = await client.post(f"{BASE}/{item_id}/test")

    assert response.status_code == 200
    assert response.json()["ok"] is True
    assert SECRET not in response.text


async def test_other_org_cannot_see_and_external_is_superadmin_only(
    actors: Actors,
) -> None:
    created = (
        await (await actors.client("staff_a")).post(BASE, json=_remote())
    ).json()
    other = await actors.client("admin_other")
    assert (await other.get(f"{BASE}/{created['id']}")).status_code == 404
    assert (await other.get(BASE)).json() == []

    root = await actors.client("superadmin")
    external = (await root.post(BASE, json=_remote("Global"))).json()
    assert external["organization_id"] is None
    assert (
        await other.patch(f"{BASE}/{external['id']}", json={"name": "x"})
    ).status_code == 403
    assert (await other.get(f"{BASE}/{external['id']}")).status_code == 200


async def test_conflict_validation_and_redaction(actors: Actors) -> None:
    client = await actors.client("staff_a")
    await client.post(BASE, json=_remote("Squeeze"))

    assert (await client.post(BASE, json=_remote("SQUEEZE"))).status_code == 409
    invalid = await client.post(
        BASE,
        json=_remote(name="Z", additional_args={"headers": {"Host": SECRET}}),
    )
    assert invalid.status_code == 422
    assert SECRET not in invalid.text
    blocked = await client.post(
        BASE, json=_remote("B", url="http://localhost/x")
    )
    assert blocked.status_code == 422


async def test_deactivate(actors: Actors) -> None:
    client = await actors.client("staff_a")
    item_id = (await client.post(BASE, json=_remote())).json()["id"]

    assert (await client.delete(f"{BASE}/{item_id}")).status_code == 204
    assert (await client.get(BASE)).json() == []
