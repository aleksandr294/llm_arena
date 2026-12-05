"""Migration test against a scratch database: needs PostgreSQL
(``DATABASE_URL``) and permission to create databases."""

import uuid

import pytest
from alembic import command
from sqlalchemy.exc import IntegrityError

from tests.migrations.helpers import alembic_config, run_sql, seed_legacy_rows


def _has_table(url: str) -> bool:
    rows = run_sql(
        url, "SELECT count(*) FROM pg_tables WHERE tablename = 'mcp_servers'"
    )
    return rows == [(1,)]


def _insert(url: str, org: uuid.UUID | None, name: str) -> None:
    run_sql(
        url,
        "INSERT INTO mcp_servers (id, organization_id, name, name_lower, url, "
        "transport, auth_type) VALUES (:id, :org, :name, :lower, "
        "'https://mcp.example.com', 'streamable_http', 'none')",
        id=uuid.uuid4(),
        org=org,
        name=name,
        lower=name.lower(),
    )


def test_upgrade_creates_table_and_downgrade_drops_it(scratch_url: str) -> None:
    command.upgrade(alembic_config(), "0005")
    seed_legacy_rows(scratch_url)
    command.upgrade(alembic_config(), "0009")
    assert not _has_table(scratch_url)

    command.upgrade(alembic_config(), "0011")

    assert _has_table(scratch_url)
    (org,) = run_sql(scratch_url, "SELECT id FROM organizations LIMIT 1")[0]
    _insert(scratch_url, org, "Search")
    _insert(scratch_url, None, "Search")
    with pytest.raises(IntegrityError):
        _insert(scratch_url, None, "search")
    with pytest.raises(IntegrityError):
        _insert(scratch_url, org, "SEARCH")
    assert run_sql(scratch_url, "SELECT count(*) FROM experiments") == [(1,)]

    command.downgrade(alembic_config(), "0009")

    assert not _has_table(scratch_url)
    assert run_sql(scratch_url, "SELECT count(*) FROM experiments") == [(1,)]
