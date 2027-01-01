"""Operator commands: ``python cli.py create-superadmin --email <email>``
and ``python cli.py rotate-credentials``.

The password is read from a hidden prompt or ``SUPERADMIN_PASSWORD``, never
from an argument, and is never printed.
"""

import asyncio
import logging
import os
from typing import Annotated

import typer
from sqlalchemy.exc import SQLAlchemyError

from components.auth.dependencies import build_auth_service
from components.auth.exceptions import PasswordPolicyError
from components.compressors.dependencies import build_compressor_service
from components.core.config import get_settings
from components.core.database import dispose_engine, session_scope
from components.mcp_servers.dependencies import build_mcp_server_service
from components.mcp_servers.exceptions import (
    CredentialEncryptionNotConfiguredError,
)
from components.mcp_servers.schemas import CredentialRotationSchema
from components.users.dependencies import build_user_service
from components.users.exceptions import DuplicateEmailError, InvalidEmailError

logger = logging.getLogger(__name__)

app = typer.Typer(add_completion=False, no_args_is_help=True)

PASSWORD_ENV = "SUPERADMIN_PASSWORD"  # noqa: S105 - name of an env variable, not a password


@app.callback()
def main() -> None:
    """Operator commands for LLM Arena."""


async def _create_superadmin(email: str, password: str) -> str:
    try:
        async with session_scope() as session:
            service = build_user_service(
                session, build_auth_service(session, get_settings())
            )
            user = await service.create_superadmin(email, password)
            return str(user.id)
    finally:
        # asyncio.run closes the loop next; release the pool first.
        await dispose_engine()


@app.command("create-superadmin")
def create_superadmin(
    email: Annotated[str, typer.Option(help="Email of the new superadmin.")],
) -> None:
    """Create a superadmin and print its id."""
    password = os.environ.get(PASSWORD_ENV)
    if not password:
        password = typer.prompt(
            "Password", hide_input=True, confirmation_prompt=True
        )
    try:
        user_id = asyncio.run(_create_superadmin(email, password))
    except (InvalidEmailError, PasswordPolicyError, DuplicateEmailError) as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(1) from None
    except (SQLAlchemyError, OSError) as exc:
        # The message may carry the connection URL; say nothing but the
        # class, and only at debug level.
        logger.debug("database error: %s", type(exc).__name__)
        typer.echo("Error: database unavailable", err=True)
        raise typer.Exit(1) from None
    typer.echo(user_id)


async def _rotate_credentials() -> CredentialRotationSchema:
    try:
        async with session_scope() as session:
            settings = get_settings()
            servers = await build_mcp_server_service(
                session, settings
            ).rotate_credentials()
            compressors = await build_compressor_service(
                session, settings
            ).rotate_credentials()
            return CredentialRotationSchema(
                rotated=servers.rotated + compressors.rotated,
                skipped=servers.skipped + compressors.skipped,
                unreadable=[*servers.unreadable, *compressors.unreadable],
            )
    finally:
        await dispose_engine()


@app.command("rotate-credentials")
def rotate_credentials() -> None:
    """Re-encrypt stored credentials under the first configured key.

    Run after prepending a key to CREDENTIALS_ENCRYPTION_KEYS. Exits with 1
    if any definition is unreadable with the configured keys; the old key
    may be removed only after a run that exits with 0.
    """
    try:
        result = asyncio.run(_rotate_credentials())
    except CredentialEncryptionNotConfiguredError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(1) from None
    except (SQLAlchemyError, OSError) as exc:
        logger.debug("database error: %s", type(exc).__name__)
        typer.echo("Error: database unavailable", err=True)
        raise typer.Exit(1) from None
    # Counts and ids only: never a token or a key.
    typer.echo(f"rotated: {result.rotated}, skipped: {result.skipped}")
    if result.unreadable:
        typer.echo(
            f"Error: {len(result.unreadable)} MCP server(s) or compressor(s) "
            "cannot be decrypted with the configured keys; supply their "
            "secrets "
            'again (docs/mcp-servers.md, "Lost keys"):',
            err=True,
        )
        for server_id in result.unreadable:
            typer.echo(str(server_id), err=True)
        raise typer.Exit(1)


if __name__ == "__main__":
    app()
