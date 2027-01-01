"""DB-free doubles for the compressor service tests."""

import uuid
from datetime import UTC, datetime
from typing import Any

import httpx

from components.compressors.models import Compressor
from components.compressors.service import CompressorService
from components.core.crypto import CredentialCipher
from components.third_party.compression.base import BaseContextCompressor
from tests.mcp_servers.helpers import (
    ADMIN,
    ORG,
    OTHER_ADMIN,
    OTHER_ORG,
    SECRET,
    STAFF,
    SUPERADMIN,
    TENANT,
    Factory,
    FakeSession,
    make_cipher,
    private_resolver,
    public_resolver,
)

__all__ = [
    "ADMIN",
    "ORG",
    "OTHER_ADMIN",
    "OTHER_ORG",
    "SECRET",
    "STAFF",
    "SUPERADMIN",
    "TENANT",
    "Factory",
    "HttpFactory",
    "StubCompressor",
    "make_cipher",
    "make_compressor",
    "make_service",
    "private_resolver",
    "public_resolver",
]


class FakeRepository:
    def __init__(self, items: list[Compressor]) -> None:
        self.items = items

    async def get(self, item_id: uuid.UUID) -> Compressor | None:
        return next((i for i in self.items if i.id == item_id), None)


class HttpFactory:
    """Builds mock-transport clients and records what was asked."""

    def __init__(self, handler: Any = None) -> None:
        self.handler = handler or self._ok
        self.calls: list[tuple[str, str, dict[str, str], float]] = []

    @staticmethod
    def _ok(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, json={"messages": [{"role": "user", "content": "s"}]}
        )

    def __call__(
        self, validated: Any, headers: dict[str, str], timeout: float
    ) -> httpx.AsyncClient:
        self.calls.append((validated.url, validated.host, headers, timeout))
        return httpx.AsyncClient(
            transport=httpx.MockTransport(self.handler), headers=headers
        )


def make_compressor(
    cipher: CredentialCipher,
    organization_id: uuid.UUID | None = ORG,
    **overrides: Any,
) -> Compressor:
    now = datetime.now(UTC)
    values: dict[str, Any] = {
        "id": uuid.uuid4(),
        "organization_id": organization_id,
        "owner_id": None,
        "name": "Squeeze",
        "name_lower": "squeeze",
        "kind": "remote",
        "builtin_name": None,
        "protocol": "http",
        "transport": None,
        "url": "https://c.example.com/compress?x=1",
        "auth_type": "bearer",
        "auth_params": {},
        "additional_args": {"headers": {"X-Trace": "1"}},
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
    return Compressor(**values)


def make_service(
    items: list[Compressor],
    cipher: CredentialCipher | None,
    *,
    mcp_factory: Factory | None = None,
    http_factory: HttpFactory | None = None,
    builtin_factory: Any = None,
    resolver: Any = public_resolver,
) -> tuple[CompressorService, FakeSession]:
    session = FakeSession()
    service = CompressorService(
        session,  # type: ignore[arg-type]
        cipher,
        mcp_factory=mcp_factory,
        http_factory=http_factory,
        builtin_factory=builtin_factory,
        resolver=resolver,
    )
    service.compressors = FakeRepository(items)  # type: ignore[assignment]
    return service, session


class StubCompressor(BaseContextCompressor):
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.closed = False

    async def compress(self, messages: Any, tools: Any = None) -> Any:
        if self.error is not None:
            raise self.error
        from components.third_party.compression.validation import build_result

        return build_result(
            {"messages": [{"role": "user", "content": "s"}]}, messages
        )

    async def aclose(self) -> None:
        self.closed = True
