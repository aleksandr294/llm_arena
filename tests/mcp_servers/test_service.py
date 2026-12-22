"""Integration tests: need PostgreSQL (``DATABASE_URL``)."""

import uuid
from typing import Any

import pytest
from cryptography.fernet import Fernet
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from components.core.crypto import CredentialCipher
from components.core.exceptions import CredentialDecryptionError
from components.mcp_servers.exceptions import (
    CredentialEncryptionNotConfiguredError,
    McpServerInputError,
    McpServerNameConflictError,
    McpServerNotFoundError,
)
from components.mcp_servers.schemas import (
    McpServerCreateSchema,
    McpServerSchema,
    McpServerUpdateSchema,
)
from components.mcp_servers.service import McpServerService
from components.organizations.repository import OrganizationRepository
from tests.security.helpers import SAMPLE_IDS, SAMPLES

SECRET = "s3cr3t-token-VALUE"
TENANT = "TENANT-SECRET-1"


@pytest.fixture
def cipher() -> CredentialCipher:
    return CredentialCipher([Fernet.generate_key().decode()])


@pytest.fixture
def service(
    db_session: AsyncSession, cipher: CredentialCipher
) -> McpServerService:
    return McpServerService(db_session, cipher)


async def _org(session: AsyncSession, name: str = "Acme") -> uuid.UUID:
    return (await OrganizationRepository(session).create(name)).id


def _data(**overrides: Any) -> McpServerCreateSchema:
    data: dict[str, Any] = {
        "name": "Search",
        "url": "https://mcp.example.com/mcp",
        "transport": "streamable_http",
        "auth": {"type": "bearer", "secret": SECRET},
        "additional_args": {"region": "eu", "headers": {"X-Trace": "1"}},
        "secret_args": {"headers": {"X-Tenant": TENANT}},
    }
    data.update(overrides)
    return McpServerCreateSchema.model_validate(data)


async def _row_text(session: AsyncSession, server_id: uuid.UUID) -> str:
    row = (
        await session.execute(
            text("SELECT * FROM mcp_servers WHERE id = :id"), {"id": server_id}
        )
    ).one()
    return repr(tuple(row))


async def test_create_and_read_back(
    service: McpServerService, db_session: AsyncSession
) -> None:
    org = await _org(db_session)

    server = await service.create(org, None, _data())
    read = McpServerSchema.model_validate(await service.get(server.id))

    assert read.name == "Search"
    assert read.url == "https://mcp.example.com/mcp"
    assert read.transport == "streamable_http"
    assert read.organization_id == org
    assert read.owner_id is None
    assert read.auth_type == "bearer"
    assert read.auth_params == {}
    assert read.additional_args == {"region": "eu", "headers": {"X-Trace": "1"}}
    assert read.has_secret is True
    assert read.secret_args_keys == ["headers"]
    assert read.is_active is True
    rendered = read.model_dump_json()
    assert SECRET not in rendered and TENANT not in rendered


async def test_no_plaintext_secret_in_row(
    service: McpServerService, db_session: AsyncSession
) -> None:
    server = await service.create(await _org(db_session), None, _data())

    row = await _row_text(db_session, server.id)

    assert SECRET not in row
    assert TENANT not in row


async def test_decrypt_credentials_round_trip(
    service: McpServerService, db_session: AsyncSession
) -> None:
    server = await service.create(await _org(db_session), None, _data())

    credentials = service.decrypt_credentials(server)

    assert credentials.secret is not None
    assert credentials.secret.get_secret_value() == SECRET
    assert credentials.secret_args.get_secret_value() == {
        "headers": {"X-Tenant": TENANT}
    }
    assert SECRET not in repr(credentials)


async def test_no_credentials_stores_no_token(
    service: McpServerService, db_session: AsyncSession
) -> None:
    server = await service.create(
        None, None, _data(auth={"type": "none"}, secret_args={})
    )

    assert server.encrypted_credentials is None
    assert server.has_secret is False
    assert server.secret_args_keys == []
    assert service.decrypt_credentials(server).secret is None


async def test_api_key_header_params_stored(
    service: McpServerService,
) -> None:
    server = await service.create(
        None,
        None,
        _data(
            auth={
                "type": "api_key_header",
                "header_name": "X-Key",
                "secret": SECRET,
            }
        ),
    )

    assert server.auth_type == "api_key_header"
    assert server.auth_params == {"header_name": "X-Key"}


async def test_duplicate_name_same_organization_ignoring_case(
    service: McpServerService, db_session: AsyncSession
) -> None:
    org = await _org(db_session)
    await service.create(org, None, _data(name="Search"))

    with pytest.raises(McpServerNameConflictError):
        await service.create(org, None, _data(name="search"))

    # The caller's transaction is still usable after the conflict.
    other = await service.create(org, None, _data(name="Other"))
    assert [s.name for s in await service.list_scope(org)] == [
        "Other",
        "Search",
    ]
    assert other.id


async def test_same_name_in_different_scopes(
    service: McpServerService, db_session: AsyncSession
) -> None:
    org_a, org_b = await _org(db_session, "A"), await _org(db_session, "B")

    await service.create(None, None, _data(name="Search"))
    await service.create(org_a, None, _data(name="Search"))
    await service.create(org_b, None, _data(name="SEARCH"))
    with pytest.raises(McpServerNameConflictError):
        await service.create(None, None, _data(name="search"))


async def test_rename_conflict(
    service: McpServerService, db_session: AsyncSession
) -> None:
    org = await _org(db_session)
    await service.create(org, None, _data(name="A"))
    b = await service.create(org, None, _data(name="B"))

    with pytest.raises(McpServerNameConflictError):
        await service.update(b.id, McpServerUpdateSchema(name="a"))

    assert (await service.get(b.id)).name == "B"
    # The caller's transaction is still usable after the conflict.
    renamed = await service.update(b.id, McpServerUpdateSchema(name="C"))
    assert renamed.name == "C"


async def test_names_unique_under_full_case_folding(
    service: McpServerService, db_session: AsyncSession
) -> None:
    org = await _org(db_session)
    await service.create(org, None, _data(name="Straße"))

    with pytest.raises(McpServerNameConflictError):
        await service.create(org, None, _data(name="STRASSE"))


async def test_update_error_leaves_row_usable(db_session: AsyncSession) -> None:
    service = McpServerService(db_session, None)
    server = await service.create(
        None, None, _data(name="Plain", auth={"type": "none"}, secret_args={})
    )

    with pytest.raises(CredentialEncryptionNotConfiguredError):
        await service.update(
            server.id,
            McpServerUpdateSchema.model_validate(
                {"name": "X", "auth": {"type": "bearer", "secret": SECRET}}
            ),
        )

    assert server.name == "Plain"
    assert server.has_secret is False


async def test_update_without_auth_keeps_credentials(
    service: McpServerService, db_session: AsyncSession
) -> None:
    server = await service.create(await _org(db_session), None, _data())
    token = server.encrypted_credentials

    updated = await service.update(
        server.id,
        McpServerUpdateSchema(name="Renamed", additional_args={"region": "us"}),
    )

    assert updated.name == "Renamed"
    assert updated.additional_args == {"region": "us"}
    assert updated.encrypted_credentials == token
    secret = service.decrypt_credentials(updated).secret
    assert secret is not None
    assert secret.get_secret_value() == SECRET


async def test_update_with_auth_replaces_secret_keeps_secret_args(
    service: McpServerService, db_session: AsyncSession
) -> None:
    server = await service.create(await _org(db_session), None, _data())

    updated = await service.update(
        server.id,
        McpServerUpdateSchema.model_validate(
            {"auth": {"type": "basic", "username": "bot", "password": "new-pw"}}
        ),
    )
    credentials = service.decrypt_credentials(updated)

    assert updated.auth_type == "basic"
    assert updated.auth_params == {"username": "bot"}
    assert credentials.secret is not None
    assert credentials.secret.get_secret_value() == "new-pw"
    assert credentials.secret_args.get_secret_value() == {
        "headers": {"X-Tenant": TENANT}
    }


async def test_update_secret_args_only(
    service: McpServerService, db_session: AsyncSession
) -> None:
    server = await service.create(await _org(db_session), None, _data())

    updated = await service.update(
        server.id, McpServerUpdateSchema.model_validate({"secret_args": {}})
    )

    assert updated.secret_args_keys == []
    assert updated.has_secret is True
    assert (
        service.decrypt_credentials(updated).secret_args.get_secret_value()
        == {}
    )


async def test_update_to_none_auth_drops_token(
    service: McpServerService, db_session: AsyncSession
) -> None:
    server = await service.create(await _org(db_session), None, _data())

    updated = await service.update(
        server.id,
        McpServerUpdateSchema.model_validate(
            {"auth": {"type": "none"}, "secret_args": {}}
        ),
    )

    assert updated.encrypted_credentials is None
    assert updated.has_secret is False


@pytest.mark.parametrize(
    "change",
    [
        # Conflicts with the stored bearer auth header.
        {"additional_args": {"headers": {"Authorization": "x"}}},
        # Duplicates the stored secret header.
        {"additional_args": {"headers": {"x-tenant": "public"}}},
        # The new api key header is already a stored secret header.
        {
            "auth": {
                "type": "api_key_header",
                "header_name": "X-Tenant",
                "secret": SECRET,
            }
        },
    ],
)
async def test_update_checks_merged_headers(
    service: McpServerService, db_session: AsyncSession, change: dict[str, Any]
) -> None:
    server = await service.create(await _org(db_session), None, _data())

    with pytest.raises(McpServerInputError) as exc:
        await service.update(
            server.id, McpServerUpdateSchema.model_validate(change)
        )

    assert TENANT not in str(exc.value) and SECRET not in str(exc.value)


async def test_deactivated_hidden_from_list_but_readable(
    service: McpServerService, db_session: AsyncSession
) -> None:
    org = await _org(db_session)
    server = await service.create(org, None, _data())

    await service.deactivate(server.id)

    assert await service.list_scope(org) == []
    assert [
        s.id for s in await service.list_scope(org, include_inactive=True)
    ] == [server.id]
    assert (await service.get(server.id)).is_active is False


async def test_unknown_id(service: McpServerService) -> None:
    with pytest.raises(McpServerNotFoundError):
        await service.get(uuid.uuid4())


async def test_without_cipher_secrets_rejected_plain_allowed(
    db_session: AsyncSession,
) -> None:
    service = McpServerService(db_session, None)

    with pytest.raises(CredentialEncryptionNotConfiguredError):
        await service.create(None, None, _data())
    with pytest.raises(CredentialEncryptionNotConfiguredError):
        await service.create(
            None, None, _data(name="Args", auth={"type": "none"})
        )
    server = await service.create(
        None, None, _data(name="Plain", auth={"type": "none"}, secret_args={})
    )
    assert server.has_secret is False


async def test_rotated_keys_still_decrypt(db_session: AsyncSession) -> None:
    key_a, key_b = (
        Fernet.generate_key().decode(),
        Fernet.generate_key().decode(),
    )
    server = await McpServerService(
        db_session, CredentialCipher([key_a])
    ).create(None, None, _data())

    rotated = McpServerService(db_session, CredentialCipher([key_b, key_a]))
    secret = rotated.decrypt_credentials(server).secret
    assert secret is not None
    assert secret.get_secret_value() == SECRET
    with pytest.raises(CredentialDecryptionError):
        McpServerService(
            db_session, CredentialCipher([key_b])
        ).decrypt_credentials(server)


@pytest.mark.parametrize("sample", SAMPLES, ids=SAMPLE_IDS)
async def test_hostile_values_stored_unchanged(
    service: McpServerService, sample: str
) -> None:
    clean = sample.replace("\r", "").replace("\n", "")
    server = await service.create(
        None,
        None,
        _data(
            name=sample,
            additional_args={"free": clean, "headers": {"X-Sample": clean}},
            secret_args={"value": clean},
        ),
    )

    read = await service.get(server.id)
    assert read.name == sample.strip()
    assert read.additional_args == {
        "free": clean,
        "headers": {"X-Sample": clean},
    }
    assert service.decrypt_credentials(read).secret_args.get_secret_value() == {
        "value": clean
    }


def _two_keys() -> tuple[str, str]:
    return Fernet.generate_key().decode(), Fernet.generate_key().decode()


async def test_rotate_credentials_moves_rows_to_the_first_key(
    db_session: AsyncSession,
) -> None:
    key_a, key_b = _two_keys()
    old = McpServerService(db_session, CredentialCipher([key_a]))
    org = await _org(db_session)
    in_org = await old.create(org, None, _data())
    external = await old.create(None, None, _data(name="External"))
    inactive = await old.create(org, None, _data(name="Old"))
    await old.deactivate(inactive.id)
    plain = await old.create(
        org, None, _data(name="Plain", auth={"type": "none"}, secret_args={})
    )
    before = {s.id: s.updated_at for s in (in_org, external, inactive)}

    result = await McpServerService(
        db_session, CredentialCipher([key_b, key_a])
    ).rotate_credentials()

    assert result.rotated == 3
    assert result.skipped == 0 and result.unreadable == []
    only_b = McpServerService(db_session, CredentialCipher([key_b]))
    for server_id, updated_at in before.items():
        server = await only_b.get(server_id)
        await db_session.refresh(server)
        secret = only_b.decrypt_credentials(server).secret
        assert secret is not None and secret.get_secret_value() == SECRET
        # Re-encryption is not an edit of the definition.
        assert server.updated_at == updated_at
    await db_session.refresh(plain)
    assert plain.encrypted_credentials is None


async def test_rotate_credentials_is_idempotent(
    service: McpServerService,
) -> None:
    server = await service.create(None, None, _data())

    assert (await service.rotate_credentials()).rotated == 1
    assert (await service.rotate_credentials()).rotated == 1
    await service.session.refresh(server)
    secret = service.decrypt_credentials(server).secret
    assert secret is not None and secret.get_secret_value() == SECRET


async def test_rotate_credentials_reports_unreadable_rows(
    db_session: AsyncSession,
) -> None:
    key_a, key_b = _two_keys()
    lost = await McpServerService(db_session, CredentialCipher([key_a])).create(
        None, None, _data(name="Lost")
    )
    kept = await McpServerService(db_session, CredentialCipher([key_b])).create(
        None, None, _data(name="Kept")
    )
    lost_token = lost.encrypted_credentials

    result = await McpServerService(
        db_session, CredentialCipher([key_b])
    ).rotate_credentials()

    assert result.rotated == 1
    assert result.unreadable == [lost.id]
    assert SECRET not in repr(result) and str(key_a) not in repr(result)
    await db_session.refresh(lost)
    await db_session.refresh(kept)
    # Left unchanged, so restoring key A later still recovers it.
    assert lost.encrypted_credentials == lost_token
    assert kept.encrypted_credentials is not None


async def test_rotate_credentials_needs_a_cipher(
    db_session: AsyncSession,
) -> None:
    with pytest.raises(CredentialEncryptionNotConfiguredError):
        await McpServerService(db_session, None).rotate_credentials()


async def test_replace_token_loses_to_a_concurrent_update(
    service: McpServerService,
) -> None:
    server = await service.create(None, None, _data())
    token = server.encrypted_credentials
    assert token is not None
    await service.update(
        server.id,
        McpServerUpdateSchema.model_validate(
            {"auth": {"type": "bearer", "secret": "other-secret"}}
        ),
    )

    assert not await service.servers.replace_token(server.id, token, "x")
    await service.session.refresh(server)
    assert server.encrypted_credentials not in (token, "x")


async def test_lost_credentials_can_be_replaced(
    db_session: AsyncSession,
) -> None:
    key_a, key_b = _two_keys()
    server = await McpServerService(
        db_session, CredentialCipher([key_a])
    ).create(None, None, _data())
    recovered = McpServerService(db_session, CredentialCipher([key_b]))

    # Touching only part of the credentials needs the unreadable rest.
    with pytest.raises(CredentialDecryptionError):
        await recovered.update(
            server.id,
            McpServerUpdateSchema.model_validate(
                {"auth": {"type": "bearer", "secret": "new-secret"}}
            ),
        )
    updated = await recovered.update(
        server.id,
        McpServerUpdateSchema.model_validate(
            {
                "auth": {"type": "bearer", "secret": "new-secret"},
                "secret_args": {"headers": {"X-Tenant": "t-2"}},
            }
        ),
    )

    credentials = recovered.decrypt_credentials(updated)
    assert credentials.secret is not None
    assert credentials.secret.get_secret_value() == "new-secret"
    assert credentials.secret_args.get_secret_value() == {
        "headers": {"X-Tenant": "t-2"}
    }
