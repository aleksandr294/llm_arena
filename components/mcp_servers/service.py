"""Use cases of MCP server definitions.

Uses the caller's session and never commits: the entry point owns the
transaction. The scope (an organization id, or None for external servers)
is trusted; access rules are the caller's job. Secrets are only ever held
encrypted on the row and are never logged.
"""

import uuid
from collections.abc import Callable, Collection, Sequence
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from pydantic import Secret, SecretStr
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from components.core.crypto import CredentialCipher
from components.core.enums import Role
from components.core.exceptions import CredentialDecryptionError
from components.core.schemas import Principal
from components.mcp_servers.enums import McpAuthType, McpTestFailureKind
from components.mcp_servers.exceptions import (
    CredentialEncryptionNotConfiguredError,
    McpServerAccessDeniedError,
    McpServerInputError,
    McpServerNameConflictError,
    McpServerNotFoundError,
)
from components.mcp_servers.models import McpServer
from components.mcp_servers.repository import McpServerRepository
from components.mcp_servers.schemas import (
    CredentialRotationSchema,
    McpServerCreateSchema,
    McpServerCredentialsSchema,
    McpServerTestSchema,
    McpServerUpdateSchema,
    McpToolInfoSchema,
    auth_header,
    auth_params,
    auth_secret,
)
from components.mcp_servers.utils import name_key, validate_server_args
from components.third_party.mcp.auth import build_headers
from components.third_party.mcp.enums import McpAuthType as ClientAuthType
from components.third_party.mcp.enums import McpTransport as ClientTransport
from components.third_party.mcp.exceptions import McpError, McpUrlRejectedError
from components.third_party.mcp.service import McpService
from components.third_party.mcp.url_guard import Resolver, validate_mcp_url

# Builds the MCP service of one connection test from url, transport, headers
# and the timeout in seconds (``dependencies.build_mcp_connection``).
McpConnectionFactory = Callable[
    [str, ClientTransport, dict[str, str], float], McpService
]

DEFAULT_TEST_TIMEOUT = 15.0
_FAILURE_MESSAGES = {
    McpTestFailureKind.CONNECTION: "The server could not be reached",
    McpTestFailureKind.AUTH: "The server rejected the credentials",
    McpTestFailureKind.TIMEOUT: "The server did not answer in time",
    McpTestFailureKind.TOOL: "The server reported a tool error",
    McpTestFailureKind.MALFORMED_RESPONSE: (
        "The server sent an unusable response"
    ),
    McpTestFailureKind.URL_REJECTED: "MCP server URL is not allowed",
    McpTestFailureKind.CREDENTIALS_UNAVAILABLE: (
        "Stored credentials are unavailable; set the secrets again"
    ),
}


def _failure(kind: McpTestFailureKind) -> McpServerTestSchema:
    return McpServerTestSchema(
        ok=False, error_kind=kind, message=_FAILURE_MESSAGES[kind]
    )


_UNIQUE_VIOLATION = "23505"


def _is_unique_violation(exc: IntegrityError) -> bool:
    # The only unique constraints of the table besides the primary key are
    # the two name indexes.
    return getattr(exc.orig, "sqlstate", None) == _UNIQUE_VIOLATION


_CLIENT_AUTH = {
    McpAuthType.NONE: ClientAuthType.NONE,
    McpAuthType.BEARER: ClientAuthType.BEARER,
    McpAuthType.API_KEY_HEADER: ClientAuthType.HEADER,
    McpAuthType.BASIC: ClientAuthType.BASIC,
}


def _can_see(principal: Principal, server: McpServer) -> bool:
    return (
        server.organization_id is None
        or principal.role is Role.SUPERADMIN
        or server.organization_id == principal.organization_id
    )


def _can_manage(principal: Principal, server: McpServer) -> bool:
    if principal.role is Role.SUPERADMIN:
        return True
    return (
        server.organization_id is not None
        and server.organization_id == principal.organization_id
    )


def _with_query(url: str, params: dict[str, str]) -> str:
    if not params:
        return url
    parts = urlsplit(url)
    query = parse_qsl(parts.query, keep_blank_values=True) + list(
        params.items()
    )
    return urlunsplit(parts._replace(query=urlencode(query)))


class McpServerService:
    def __init__(
        self,
        session: AsyncSession,
        cipher: CredentialCipher | None,
        *,
        connection_factory: McpConnectionFactory | None = None,
        dev_http_hosts: Collection[str] = (),
        resolver: Resolver | None = None,
    ) -> None:
        self.session = session
        self.cipher = cipher
        self.servers = McpServerRepository(session)
        # Only needed by the URL checks and connection tests; a missing
        # factory fails at test time, not at construction.
        self._connection_factory = connection_factory
        self._dev_http_hosts = dev_http_hosts
        self._resolver = resolver

    # -- Principal-aware use cases (the API's entry points) --------------

    async def create_server(
        self, principal: Principal, data: McpServerCreateSchema
    ) -> McpServer:
        """The server belongs to the caller's organization; a superadmin
        has none, so creates an external server. Raises
        ``McpUrlRejectedError`` as well as the errors of ``create``."""
        await self._check_url(data.url)
        return await self.create(
            principal.organization_id, principal.user_id, data
        )

    async def list_visible(
        self, principal: Principal, include_inactive: bool = False
    ) -> Sequence[McpServer]:
        return await self.servers.list_visible(
            principal.organization_id,
            all_scopes=principal.role is Role.SUPERADMIN,
            include_inactive=include_inactive,
        )

    async def get_visible(
        self, principal: Principal, server_id: uuid.UUID
    ) -> McpServer:
        """Servers the caller cannot see are reported as not found."""
        server = await self.get(server_id)
        if not _can_see(principal, server):
            raise McpServerNotFoundError(server_id)
        return server

    async def update_server(
        self,
        principal: Principal,
        server_id: uuid.UUID,
        data: McpServerUpdateSchema,
    ) -> McpServer:
        """Raises ``McpServerAccessDeniedError``, ``McpUrlRejectedError``
        and the errors of ``update``."""
        await self._get_managed(principal, server_id)
        if data.url is not None:
            await self._check_url(data.url)
        return await self.update(server_id, data)

    async def deactivate_server(
        self, principal: Principal, server_id: uuid.UUID
    ) -> McpServer:
        await self._get_managed(principal, server_id)
        return await self.deactivate(server_id)

    async def test_connection(
        self, principal: Principal, server_id: uuid.UUID
    ) -> McpServerTestSchema:
        """Connect, list the tools and report; failures are returned, not
        raised. The database is released before the slow remote call."""
        server = await self.get_visible(principal, server_id)
        try:
            credentials = self.decrypt_credentials(server)
        except (
            CredentialDecryptionError,
            CredentialEncryptionNotConfiguredError,
        ):
            return _failure(McpTestFailureKind.CREDENTIALS_UNAVAILABLE)
        url = server.url
        transport = ClientTransport(server.transport)
        auth_type = server.auth_type
        auth_parameters = dict(server.auth_params)
        additional = dict(server.additional_args)
        secret_args: dict[str, Any] = credentials.secret_args.get_secret_value()
        secret = credentials.secret
        # Read-only operation: end the transaction so no connection is held
        # while the remote server answers.
        await self.session.rollback()

        try:
            validated = await validate_mcp_url(
                url,
                dev_http_hosts=self._dev_http_hosts,
                resolver=self._resolver,
            )
            headers = build_headers(
                _CLIENT_AUTH[McpAuthType(auth_type)], auth_parameters, secret
            )
            for source in (additional, secret_args):
                headers.update(source.get("headers") or {})
            query = {
                **(additional.get("query_params") or {}),
                **(secret_args.get("query_params") or {}),
            }
            timeout = float(
                secret_args.get(
                    "timeout_seconds",
                    additional.get("timeout_seconds", DEFAULT_TEST_TIMEOUT),
                )
            )
            if self._connection_factory is None:
                raise McpError("no client configured")
            mcp = self._connection_factory(
                _with_query(validated.url, query), transport, headers, timeout
            )
        except McpUrlRejectedError:
            return _failure(McpTestFailureKind.URL_REJECTED)
        except McpError as exc:
            return _failure(McpTestFailureKind(exc.kind.value))

        try:
            tools = await mcp.list_tools()
        except McpError as exc:
            return _failure(McpTestFailureKind(exc.kind.value))
        finally:
            await mcp.aclose()
        return McpServerTestSchema(
            ok=True,
            tools=[
                McpToolInfoSchema(
                    name=t.name,
                    description=t.description,
                    input_schema=t.input_schema,
                )
                for t in tools
            ],
        )

    async def _get_managed(
        self, principal: Principal, server_id: uuid.UUID
    ) -> McpServer:
        server = await self.get_visible(principal, server_id)
        if not _can_manage(principal, server):
            raise McpServerAccessDeniedError
        return server

    async def _check_url(self, url: str) -> None:
        await validate_mcp_url(
            url, dev_http_hosts=self._dev_http_hosts, resolver=self._resolver
        )

    # -- Scope-trusting operations ---------------------------------------

    async def create(
        self,
        organization_id: uuid.UUID | None,
        owner_id: uuid.UUID | None,
        data: McpServerCreateSchema,
    ) -> McpServer:
        """Raises ``McpServerNameConflictError`` or
        ``CredentialEncryptionNotConfiguredError``."""
        server = McpServer(
            organization_id=organization_id,
            owner_id=owner_id,
            name=data.name,
            name_lower=name_key(data.name),
            url=data.url,
            transport=data.transport.value,
            auth_type=data.auth.type.value,
            auth_params=auth_params(data.auth),
            additional_args=data.additional_args,
        )
        self._set_credentials(
            server,
            self._credential_columns(
                auth_secret(data.auth), data.secret_args.get_secret_value()
            ),
        )
        await self._apply_checking_name(lambda: self.session.add(server))
        await self.session.refresh(server)
        return server

    async def get(self, server_id: uuid.UUID) -> McpServer:
        server = await self.servers.get(server_id)
        if server is None:
            raise McpServerNotFoundError(server_id)
        return server

    async def list_scope(
        self, organization_id: uuid.UUID | None, include_inactive: bool = False
    ) -> Sequence[McpServer]:
        return await self.servers.list_scope(organization_id, include_inactive)

    async def update(
        self, server_id: uuid.UUID, data: McpServerUpdateSchema
    ) -> McpServer:
        """Partial update. Raises ``McpServerNotFoundError``,
        ``McpServerNameConflictError``, ``McpServerInputError``,
        ``CredentialEncryptionNotConfiguredError`` or
        ``CredentialDecryptionError``."""
        server = await self.get(server_id)
        fields = data.model_fields_set
        touches_args = bool(fields & {"auth", "additional_args", "secret_args"})
        # Replacing both auth and secret_args needs nothing of the stored
        # credentials, so it also works when they are unreadable (lost key).
        replaces_all = data.auth is not None and data.secret_args is not None
        current = (
            self.decrypt_credentials(server)
            if touches_args and not replaces_all
            else McpServerCredentialsSchema()
        )

        if data.auth is not None:
            auth_type = data.auth.type
            params = auth_params(data.auth)
            secret = auth_secret(data.auth)
        else:
            auth_type = McpAuthType(server.auth_type)
            params = server.auth_params
            secret = (
                current.secret.get_secret_value() if current.secret else None
            )
        additional = (
            data.additional_args
            if data.additional_args is not None
            else server.additional_args
        )
        secret_args: dict[str, Any] = (
            data.secret_args.get_secret_value()
            if data.secret_args is not None
            else current.secret_args.get_secret_value()
        )
        if touches_args:
            try:
                validate_server_args(
                    auth_header(auth_type, params), additional, secret_args
                )
            except ValueError as exc:
                raise McpServerInputError(str(exc)) from None

        # Encrypt before the SAVEPOINT: an error inside it would expire the
        # half-modified row.
        columns = (
            self._credential_columns(secret, secret_args)
            if data.auth is not None or data.secret_args is not None
            else None
        )

        def apply() -> None:
            if data.name is not None:
                server.name = data.name
                server.name_lower = name_key(data.name)
            if data.url is not None:
                server.url = data.url
            if data.transport is not None:
                server.transport = data.transport.value
            if data.additional_args is not None:
                server.additional_args = data.additional_args
            if columns is not None:
                server.auth_type = auth_type.value
                server.auth_params = params
                self._set_credentials(server, columns)

        try:
            await self._apply_checking_name(apply)
        except McpServerNameConflictError:
            # The SAVEPOINT rollback expired the row; reload it so the
            # caller's object stays usable (no lazy load in async code).
            await self.session.refresh(server)
            raise
        await self.session.refresh(server)
        return server

    async def deactivate(self, server_id: uuid.UUID) -> McpServer:
        """Definitions are never deleted, so later references stay valid."""
        server = await self.get(server_id)
        server.is_active = False
        await self.session.flush()
        await self.session.refresh(server)
        return server

    async def rotate_credentials(self) -> CredentialRotationSchema:
        """Re-encrypt every stored credential, in every scope and including
        inactive definitions, under the first configured key. Rows no key
        decrypts are left unchanged and reported, never raised, so one lost
        row does not block the others. Idempotent. Raises
        ``CredentialEncryptionNotConfiguredError``."""
        cipher = self._require_cipher()
        rotated = skipped = 0
        unreadable: list[uuid.UUID] = []
        for server_id, token in await self.servers.list_encrypted():
            try:
                new_token = cipher.rotate(token)
            except CredentialDecryptionError:
                unreadable.append(server_id)
                continue
            if await self.servers.replace_token(server_id, token, new_token):
                rotated += 1
            else:
                skipped += 1
        return CredentialRotationSchema(
            rotated=rotated, skipped=skipped, unreadable=unreadable
        )

    def decrypt_credentials(
        self, server: McpServer
    ) -> McpServerCredentialsSchema:
        """Raises ``CredentialEncryptionNotConfiguredError`` or
        ``CredentialDecryptionError``."""
        if server.encrypted_credentials is None:
            return McpServerCredentialsSchema()
        payload = self._require_cipher().decrypt(server.encrypted_credentials)
        secret = payload.get("secret")
        return McpServerCredentialsSchema(
            secret=SecretStr(secret) if isinstance(secret, str) else None,
            secret_args=Secret(payload.get("secret_args") or {}),
        )

    def _require_cipher(self) -> CredentialCipher:
        if self.cipher is None:
            raise CredentialEncryptionNotConfiguredError
        return self.cipher

    def _credential_columns(
        self, secret: str | None, secret_args: dict[str, Any]
    ) -> tuple[str | None, bool, list[str]]:
        """Token, ``has_secret`` and ``secret_args_keys`` for the given
        credentials; raises ``CredentialEncryptionNotConfiguredError``."""
        token = (
            None
            if secret is None and not secret_args
            else self._require_cipher().encrypt(
                {"secret": secret, "secret_args": secret_args}
            )
        )
        return token, secret is not None, sorted(secret_args)

    @staticmethod
    def _set_credentials(
        server: McpServer, columns: tuple[str | None, bool, list[str]]
    ) -> None:
        """Write the three credential columns together."""
        (
            server.encrypted_credentials,
            server.has_secret,
            server.secret_args_keys,
        ) = columns

    async def _apply_checking_name(self, apply: Callable[[], None]) -> None:
        """Make the changes and flush them inside a SAVEPOINT, so a name
        conflict leaves the caller's transaction usable. The changes must
        happen inside: ``begin_nested`` autoflushes pending state first."""
        try:
            async with self.session.begin_nested():
                apply()
                await self.session.flush()
        except IntegrityError as exc:
            if _is_unique_violation(exc):
                raise McpServerNameConflictError from None
            raise
