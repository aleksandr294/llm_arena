"""DB-free doubles for the MCP server access and test-connection tests."""

import uuid
from datetime import UTC, datetime
from typing import Any

from cryptography.fernet import Fernet

from components.core.crypto import CredentialCipher
from components.core.enums import Role
from components.core.schemas import Principal
from components.mcp_servers.models import McpServer
from components.mcp_servers.service import McpServerService
from components.third_party.mcp.enums import McpTransport
from components.third_party.mcp.schemas import (
    McpToolResultSchema,
    McpToolSchema,
)
from components.third_party.mcp.service import McpService

ORG = uuid.uuid4()
OTHER_ORG = uuid.uuid4()
SECRET = "s3cr3t-token-VALUE"
TENANT = "TENANT-SECRET-1"

STAFF = Principal(uuid.uuid4(), ORG, Role.STAFF)
ADMIN = Principal(uuid.uuid4(), ORG, Role.ADMIN)
OTHER_ADMIN = Principal(uuid.uuid4(), OTHER_ORG, Role.ADMIN)
SUPERADMIN = Principal(uuid.uuid4(), None, Role.SUPERADMIN)


async def public_resolver(host: str, port: int) -> list[str]:
    return ["93.184.216.34"]


async def private_resolver(host: str, port: int) -> list[str]:
    return ["10.0.0.5"]


class FakeSession:
    def __init__(self) -> None:
        self.rollbacks = 0

    async def rollback(self) -> None:
        self.rollbacks += 1


class FakeRepository:
    def __init__(self, servers: list[McpServer]) -> None:
        self.servers = servers

    async def get(self, server_id: uuid.UUID) -> McpServer | None:
        return next((s for s in self.servers if s.id == server_id), None)


class FakeClient:
    """Records how it was built; ``fail`` is raised by ``list_tools``."""

    def __init__(
        self,
        url: str,
        transport: McpTransport,
        headers: dict[str, str],
        timeout: float,
        fail: Exception | None = None,
    ) -> None:
        self.url, self.transport = url, transport
        self.headers, self.timeout = headers, timeout
        self.fail = fail
        self.closed = False

    async def connect(self) -> None:
        return None

    async def list_tools(self) -> list[McpToolSchema]:
        if self.fail is not None:
            raise self.fail
        return [McpToolSchema(name="search", description="Find things")]

    async def call_tool(
        self, name: str, arguments: dict[str, Any]
    ) -> McpToolResultSchema:
        raise NotImplementedError

    async def aclose(self) -> None:
        self.closed = True


class Factory:
    def __init__(self, fail: Exception | None = None) -> None:
        self.fail = fail
        self.clients: list[FakeClient] = []

    def __call__(
        self,
        url: str,
        transport: McpTransport,
        headers: dict[str, str],
        timeout: float,
    ) -> McpService:
        client = FakeClient(url, transport, headers, timeout, self.fail)
        self.clients.append(client)
        return McpService(client, connect_timeout=timeout, call_timeout=timeout)


def make_server(
    cipher: CredentialCipher,
    organization_id: uuid.UUID | None = ORG,
    **overrides: Any,
) -> McpServer:
    now = datetime.now(UTC)
    values: dict[str, Any] = {
        "id": uuid.uuid4(),
        "organization_id": organization_id,
        "owner_id": None,
        "name": "Search",
        "name_lower": "search",
        "url": "https://mcp.example.com/mcp?x=1",
        "transport": "streamable_http",
        "auth_type": "bearer",
        "auth_params": {},
        "additional_args": {
            "headers": {"X-Trace": "1"},
            "query_params": {"region": "eu"},
        },
        "encrypted_credentials": cipher.encrypt(
            {
                "secret": SECRET,
                "secret_args": {"headers": {"X-Tenant": TENANT}},
            }
        ),
        "has_secret": True,
        "secret_args_keys": ["headers"],
        "is_active": True,
        "created_at": now,
        "updated_at": now,
    }
    values.update(overrides)
    return McpServer(**values)


def make_cipher() -> CredentialCipher:
    return CredentialCipher([Fernet.generate_key().decode()])


def make_service(
    servers: list[McpServer],
    cipher: CredentialCipher | None,
    factory: Factory | None = None,
    resolver: Any = public_resolver,
) -> tuple[McpServerService, FakeSession]:
    session = FakeSession()
    service = McpServerService(
        session,  # type: ignore[arg-type]
        cipher,
        connection_factory=factory,
        resolver=resolver,
    )
    service.servers = FakeRepository(servers)  # type: ignore[assignment]
    return service, session
