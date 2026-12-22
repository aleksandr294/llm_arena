"""Access rules and the connection test, without a database."""

import uuid

import pytest

from components.mcp_servers.enums import McpTestFailureKind
from components.mcp_servers.exceptions import (
    McpServerAccessDeniedError,
    McpServerNotFoundError,
)
from components.mcp_servers.schemas import McpServerUpdateSchema
from components.third_party.mcp.exceptions import (
    McpAuthError,
    McpTimeoutError,
)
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
    make_cipher,
    make_server,
    make_service,
    private_resolver,
)


async def test_members_see_own_and_external_not_other_org() -> None:
    cipher = make_cipher()
    own = make_server(cipher, ORG)
    external = make_server(cipher, None)
    foreign = make_server(cipher, OTHER_ORG)
    service, _ = make_service([own, external, foreign], cipher)

    assert await service.get_visible(STAFF, own.id) is own
    assert await service.get_visible(STAFF, external.id) is external
    with pytest.raises(McpServerNotFoundError):
        await service.get_visible(STAFF, foreign.id)
    assert await service.get_visible(SUPERADMIN, foreign.id) is foreign
    with pytest.raises(McpServerNotFoundError):
        await service.get_visible(OTHER_ADMIN, own.id)


async def test_external_is_managed_only_by_superadmin() -> None:
    cipher = make_cipher()
    external = make_server(cipher, None)
    service, _ = make_service([external], cipher)

    for principal in (STAFF, ADMIN):
        with pytest.raises(McpServerAccessDeniedError):
            await service.deactivate_server(principal, external.id)
        with pytest.raises(McpServerAccessDeniedError):
            await service.update_server(
                principal, external.id, McpServerUpdateSchema(name="x")
            )


async def test_unknown_id_is_not_found() -> None:
    service, _ = make_service([], make_cipher())
    with pytest.raises(McpServerNotFoundError):
        await service.get_visible(SUPERADMIN, uuid.uuid4())


async def test_success_builds_headers_url_and_lists_tools() -> None:
    cipher = make_cipher()
    server = make_server(cipher)
    factory = Factory()
    service, session = make_service([server], cipher, factory)

    result = await service.test_connection(STAFF, server.id)

    assert result.ok is True
    assert [t.name for t in result.tools] == ["search"]
    (client,) = factory.clients
    assert client.headers == {
        "Authorization": f"Bearer {SECRET}",
        "X-Trace": "1",
        "X-Tenant": TENANT,
    }
    assert client.url == "https://mcp.example.com/mcp?x=1&region=eu"
    assert client.closed is True
    assert session.rollbacks == 1
    # The result never carries a credential.
    assert SECRET not in result.model_dump_json()
    assert TENANT not in result.model_dump_json()


async def test_timeout_argument_is_used() -> None:
    cipher = make_cipher()
    server = make_server(
        cipher, additional_args={"timeout_seconds": 3}, auth_type="none"
    )
    factory = Factory()
    service, _ = make_service([server], cipher, factory)

    await service.test_connection(STAFF, server.id)

    assert factory.clients[0].timeout == 3.0


@pytest.mark.parametrize(
    ("error", "kind"),
    [
        (McpAuthError("HTTP 401 for https://x/?key=LEAK"), "auth"),
        (McpTimeoutError("LEAK"), "timeout"),
    ],
)
async def test_failures_are_normalized_and_not_leaked(
    error: Exception, kind: str
) -> None:
    cipher = make_cipher()
    server = make_server(cipher)
    service, _ = make_service([server], cipher, Factory(fail=error))

    result = await service.test_connection(STAFF, server.id)

    assert result.ok is False
    assert result.error_kind == McpTestFailureKind(kind)
    assert "LEAK" not in result.model_dump_json()


async def test_blocked_url_makes_no_connection() -> None:
    cipher = make_cipher()
    server = make_server(cipher)
    factory = Factory()
    service, _ = make_service(
        [server], cipher, factory, resolver=private_resolver
    )

    result = await service.test_connection(STAFF, server.id)

    assert result.error_kind is McpTestFailureKind.URL_REJECTED
    assert factory.clients == []


async def test_unreadable_credentials_are_reported() -> None:
    cipher = make_cipher()
    server = make_server(cipher)
    other_key = make_cipher()
    service, _ = make_service([server], other_key, Factory())

    result = await service.test_connection(STAFF, server.id)

    assert result.error_kind is McpTestFailureKind.CREDENTIALS_UNAVAILABLE


async def test_invisible_server_cannot_be_tested() -> None:
    cipher = make_cipher()
    server = make_server(cipher, OTHER_ORG)
    factory = Factory()
    service, _ = make_service([server], cipher, factory)

    with pytest.raises(McpServerNotFoundError):
        await service.test_connection(STAFF, server.id)
    assert factory.clients == []
