"""``rotate-credentials`` output and exit codes, with the database call
replaced; the rotation itself is tested in ``test_service.py``."""

import uuid
from collections.abc import Callable, Coroutine
from typing import Any

import pytest
from sqlalchemy.exc import OperationalError
from typer.testing import CliRunner, Result

import cli
from components.mcp_servers.exceptions import (
    CredentialEncryptionNotConfiguredError,
)
from components.mcp_servers.schemas import CredentialRotationSchema

runner = CliRunner()


def _returning(
    outcome: CredentialRotationSchema | Exception,
) -> Callable[[], Coroutine[Any, Any, CredentialRotationSchema]]:
    async def fake() -> CredentialRotationSchema:
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    return fake


def _run(
    monkeypatch: pytest.MonkeyPatch,
    outcome: CredentialRotationSchema | Exception,
) -> Result:
    monkeypatch.setattr(cli, "_rotate_credentials", _returning(outcome))
    return runner.invoke(cli.app, ["rotate-credentials"])


def test_success_prints_counts(monkeypatch: pytest.MonkeyPatch) -> None:
    result = _run(monkeypatch, CredentialRotationSchema(rotated=3, skipped=1))

    assert result.exit_code == 0, result.output
    assert result.stdout.strip() == "rotated: 3, skipped: 1"


def test_unreadable_rows_fail_and_are_listed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    lost = [uuid.uuid4(), uuid.uuid4()]

    result = _run(
        monkeypatch, CredentialRotationSchema(rotated=1, unreadable=lost)
    )

    # Exit 1 tells the operator the old key must not be removed yet.
    assert result.exit_code == 1
    assert "rotated: 1" in result.stdout
    assert (
        "2 MCP server(s) or compressor(s) cannot be decrypted" in result.stderr
    )
    assert all(str(server_id) in result.stderr for server_id in lost)


def test_missing_keys_fail(monkeypatch: pytest.MonkeyPatch) -> None:
    result = _run(monkeypatch, CredentialEncryptionNotConfiguredError())

    assert result.exit_code == 1
    assert "CREDENTIALS_ENCRYPTION_KEYS" in result.stderr


def test_database_error_hides_its_message(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    error = OperationalError(
        "postgresql://user:hunter2@db/arena", None, Exception("boom")
    )

    result = _run(monkeypatch, error)

    assert result.exit_code == 1
    assert result.stderr.strip() == "Error: database unavailable"
    assert "hunter2" not in result.output + result.stderr
