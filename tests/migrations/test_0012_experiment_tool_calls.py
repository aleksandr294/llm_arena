"""Migration test against a scratch database: needs PostgreSQL
(``DATABASE_URL``) and permission to create databases."""

import uuid

import pytest
from alembic import command
from sqlalchemy.exc import IntegrityError

from tests.migrations.helpers import alembic_config, run_sql, seed_legacy_rows


def _has_table(url: str) -> bool:
    rows = run_sql(
        url,
        "SELECT count(*) FROM pg_tables "
        "WHERE tablename = 'experiment_tool_calls'",
    )
    return rows == [(1,)]


def _insert(url: str, result_id: uuid.UUID, position: int) -> None:
    run_sql(
        url,
        "INSERT INTO experiment_tool_calls (id, result_id, round, position, "
        "tool, arguments, output, is_error, latency_ms) VALUES (:id, :r, 1, "
        ":p, 'read', '{}'::jsonb, 'ok', false, 1.5)",
        id=uuid.uuid4(),
        r=result_id,
        p=position,
    )


def test_upgrade_creates_table_and_downgrade_drops_it(scratch_url: str) -> None:
    command.upgrade(alembic_config(), "0005")
    seed_legacy_rows(scratch_url)
    command.upgrade(alembic_config(), "0011")
    assert not _has_table(scratch_url)

    command.upgrade(alembic_config(), "0012")

    assert _has_table(scratch_url)
    (result_id,) = run_sql(
        scratch_url, "SELECT id FROM experiment_results LIMIT 1"
    )[0]
    _insert(scratch_url, result_id, 0)
    _insert(scratch_url, result_id, 1)
    with pytest.raises(IntegrityError):
        _insert(scratch_url, result_id, 1)
    flags = run_sql(
        scratch_url,
        "SELECT arguments_truncated, output_truncated "
        "FROM experiment_tool_calls LIMIT 1",
    )
    assert flags == [(False, False)]
    # Deleting a result removes its trace.
    run_sql(
        scratch_url,
        "DELETE FROM experiment_results WHERE id = :r",
        r=result_id,
    )
    assert run_sql(
        scratch_url, "SELECT count(*) FROM experiment_tool_calls"
    ) == [(0,)]

    command.downgrade(alembic_config(), "0011")

    assert not _has_table(scratch_url)
    assert run_sql(scratch_url, "SELECT count(*) FROM experiments") == [(1,)]
