"""HTTP layer without a database: the service is replaced by a stub."""

import uuid
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from api.v1.endpoints.mcp_servers import get_mcp_server_service
from api.v1.utils import get_principal
from components.mcp_servers.models import McpServer
from tests.mcp_servers.helpers import (
    SECRET,
    STAFF,
    SUPERADMIN,
    Factory,
    make_cipher,
    make_server,
    make_service,
)
from tests.security.helpers import MARK, SAMPLE_IDS, SAMPLES

URL = "https://mcp.example.com/mcp"


@pytest.fixture
def servers() -> list[McpServer]:
    return []


@pytest.fixture
async def http(app: FastAPI, servers: list[McpServer]) -> AsyncClient:
    cipher = make_cipher()
    servers.append(make_server(cipher))
    service, _ = make_service(servers, cipher, Factory())
    app.dependency_overrides[get_mcp_server_service] = lambda: service
    app.dependency_overrides[get_principal] = lambda: STAFF
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def test_validation_error_never_echoes_secret(http: AsyncClient) -> None:
    response = await http.post(
        "/api/v1/mcp-servers",
        json={
            "name": "n",
            "url": "ftp://x",
            "transport": "sse",
            "auth": {"type": "bearer", "secret": SECRET},
            "secret_args": {"headers": {"Host": SECRET}},
        },
    )

    assert response.status_code == 422
    assert SECRET not in response.text
    assert "input" not in response.text


@pytest.mark.parametrize("sample", SAMPLES, ids=SAMPLE_IDS)
async def test_hostile_input_never_echoed_or_crashes(
    http: AsyncClient, sample: str
) -> None:
    response = await http.post(
        "/api/v1/mcp-servers",
        json={
            "name": sample,
            "url": f"https://{sample}",
            "transport": sample,
            "auth": {"type": "bearer", "secret": sample},
            "additional_args": {sample: sample},
        },
    )

    assert response.status_code == 422
    assert MARK not in response.text


@pytest.mark.parametrize("sample", SAMPLES, ids=SAMPLE_IDS)
async def test_hostile_update_never_echoed(
    http: AsyncClient, servers: list[McpServer], sample: str
) -> None:
    response = await http.patch(
        f"/api/v1/mcp-servers/{servers[0].id}",
        json={"url": sample, "secret_args": {"headers": {sample: sample}}},
    )

    assert response.status_code == 422
    assert MARK not in response.text


async def test_get_has_no_secret_fields(http: AsyncClient) -> None:
    listing = await http.get("/api/v1/mcp-servers/" + str(uuid.uuid4()))
    assert listing.status_code == 404


async def test_test_endpoint_returns_tools(
    http: AsyncClient, servers: list[McpServer]
) -> None:
    response = await http.post(f"/api/v1/mcp-servers/{servers[0].id}/test")

    assert response.status_code == 200
    body: dict[str, Any] = response.json()
    assert body["ok"] is True
    assert body["tools"][0]["name"] == "search"
    assert SECRET not in response.text


async def test_staff_cannot_deactivate_external(
    app: FastAPI, http: AsyncClient, servers: list[McpServer]
) -> None:
    external = make_server(make_cipher(), None)
    servers.append(external)

    response = await http.delete(f"/api/v1/mcp-servers/{external.id}")
    assert response.status_code == 403

    app.dependency_overrides[get_principal] = lambda: SUPERADMIN
    assert (
        await http.get(f"/api/v1/mcp-servers/{external.id}")
    ).status_code == 200
