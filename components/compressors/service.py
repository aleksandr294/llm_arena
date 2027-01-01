"""Use cases of compressor definitions.

Uses the caller's session and never commits. Credentials are handled like
those of MCP servers: encrypted on the row, never logged. A test or
compression opens the compressor (URL guard, decrypted credentials) and the
caller ends its transaction before the slow remote call.
"""

import uuid
from collections.abc import Callable, Collection, Sequence
from typing import Any

import httpx
from pydantic import Secret, SecretStr
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from components.compressors.constants import (
    DEFAULT_TIMEOUT,
    FAILURE_MESSAGES,
    TEST_MESSAGES,
    UNIQUE_VIOLATION,
)
from components.compressors.enums import (
    CompressorKind,
    CompressorProtocol,
    CompressorTestFailureKind,
)
from components.compressors.exceptions import (
    CompressorAccessDeniedError,
    CompressorInputError,
    CompressorNameConflictError,
    CompressorNotFoundError,
)
from components.compressors.models import Compressor
from components.compressors.repository import CompressorRepository
from components.compressors.schemas import (
    CompressorCreateSchema,
    CompressorTestSchema,
    CompressorUpdateSchema,
)
from components.core.crypto import CredentialCipher
from components.core.enums import Role
from components.core.exceptions import CredentialDecryptionError
from components.core.schemas import Principal
from components.mcp_servers.constants import CLIENT_AUTH
from components.mcp_servers.enums import McpAuthType, McpTransport
from components.mcp_servers.exceptions import (
    CredentialEncryptionNotConfiguredError,
)
from components.mcp_servers.schemas import (
    CredentialRotationSchema,
    McpServerCredentialsSchema,
    auth_header,
    auth_params,
    auth_secret,
)
from components.mcp_servers.utils import (
    name_key,
    validate_server_args,
    with_query,
)
from components.third_party.compression.base import BaseContextCompressor
from components.third_party.compression.builtin import build_builtin
from components.third_party.compression.enums import BuiltinCompressor
from components.third_party.compression.exceptions import CompressionError
from components.third_party.compression.remote import (
    HttpCompressor,
    McpCompressor,
)
from components.third_party.compression.schemas import CompressionMessageSchema
from components.third_party.mcp.auth import build_headers
from components.third_party.mcp.enums import McpErrorKind
from components.third_party.mcp.enums import McpTransport as ClientTransport
from components.third_party.mcp.exceptions import McpError, McpUrlRejectedError
from components.third_party.mcp.service import McpService
from components.third_party.mcp.url_guard import (
    Resolver,
    ValidatedMcpUrl,
    validate_mcp_url,
)

McpConnectionFactory = Callable[
    [str, ClientTransport, dict[str, str], float], McpService
]
# (vetted URL, headers, timeout) -> DNS-pinned client that does not redirect.
HttpClientFactory = Callable[
    [ValidatedMcpUrl, dict[str, str], float], httpx.AsyncClient
]
BuiltinFactory = Callable[
    [BuiltinCompressor, dict[str, Any], float], BaseContextCompressor
]


_MCP_FAILURES = {
    McpErrorKind.AUTH: CompressorTestFailureKind.AUTH,
    McpErrorKind.TIMEOUT: CompressorTestFailureKind.TIMEOUT,
    McpErrorKind.MALFORMED_RESPONSE: (
        CompressorTestFailureKind.MALFORMED_RESPONSE
    ),
}


def _failure(kind: CompressorTestFailureKind) -> CompressorTestSchema:
    return CompressorTestSchema(
        ok=False, error_kind=kind, message=FAILURE_MESSAGES[kind]
    )


def _is_unique_violation(exc: IntegrityError) -> bool:
    return getattr(exc.orig, "sqlstate", None) == UNIQUE_VIOLATION


def _can_see(principal: Principal, item: Compressor) -> bool:
    return (
        item.organization_id is None
        or principal.role is Role.SUPERADMIN
        or item.organization_id == principal.organization_id
    )


def _can_manage(principal: Principal, item: Compressor) -> bool:
    if principal.role is Role.SUPERADMIN:
        return True
    return (
        item.organization_id is not None
        and item.organization_id == principal.organization_id
    )


class CompressorService:
    def __init__(
        self,
        session: AsyncSession,
        cipher: CredentialCipher | None,
        *,
        mcp_factory: McpConnectionFactory | None = None,
        http_factory: HttpClientFactory | None = None,
        builtin_factory: BuiltinFactory | None = None,
        dev_http_hosts: Collection[str] = (),
        resolver: Resolver | None = None,
    ) -> None:
        self.session = session
        self.cipher = cipher
        self.compressors = CompressorRepository(session)
        self._mcp_factory = mcp_factory
        self._http_factory = http_factory
        self._builtin_factory = (
            build_builtin if builtin_factory is None else builtin_factory
        )
        self._dev_http_hosts = dev_http_hosts
        self._resolver = resolver

    # -- Principal-aware use cases ---------------------------------------

    async def create_compressor(
        self, principal: Principal, data: CompressorCreateSchema
    ) -> Compressor:
        """Raises ``McpUrlRejectedError`` as well as the errors of
        ``create``."""
        if data.url is not None:
            await self._check_url(data.url)
        return await self.create(
            principal.organization_id, principal.user_id, data
        )

    async def list_visible(
        self, principal: Principal, include_inactive: bool = False
    ) -> Sequence[Compressor]:
        return await self.compressors.list_visible(
            principal.organization_id,
            all_scopes=principal.role is Role.SUPERADMIN,
            include_inactive=include_inactive,
        )

    async def get_visible(
        self, principal: Principal, compressor_id: uuid.UUID
    ) -> Compressor:
        """Compressors the caller cannot see are reported as not found."""
        item = await self.get(compressor_id)
        if not _can_see(principal, item):
            raise CompressorNotFoundError(compressor_id)
        return item

    async def update_compressor(
        self,
        principal: Principal,
        compressor_id: uuid.UUID,
        data: CompressorUpdateSchema,
    ) -> Compressor:
        await self._get_managed(principal, compressor_id)
        if data.url is not None:
            await self._check_url(data.url)
        return await self.update(compressor_id, data)

    async def deactivate_compressor(
        self, principal: Principal, compressor_id: uuid.UUID
    ) -> Compressor:
        await self._get_managed(principal, compressor_id)
        return await self.deactivate(compressor_id)

    async def test_compressor(
        self, principal: Principal, compressor_id: uuid.UUID
    ) -> CompressorTestSchema:
        """Compress a fixed sample; failures are returned, not raised."""
        item = await self.get_visible(principal, compressor_id)
        try:
            compressor = await self.open_compressor(item)
        except (
            CredentialDecryptionError,
            CredentialEncryptionNotConfiguredError,
        ):
            return _failure(CompressorTestFailureKind.CREDENTIALS_UNAVAILABLE)
        except McpUrlRejectedError:
            return _failure(CompressorTestFailureKind.URL_REJECTED)
        except McpError as exc:
            return _failure(
                _MCP_FAILURES.get(
                    exc.kind, CompressorTestFailureKind.CONNECTION
                )
            )
        # Release the database connection before the remote call.
        await self.session.rollback()
        try:
            result = await compressor.compress(
                [CompressionMessageSchema(**m) for m in TEST_MESSAGES]
            )
        except CompressionError as exc:
            return _failure(CompressorTestFailureKind(exc.reason.value))
        finally:
            await compressor.aclose()
        return CompressorTestSchema(ok=True, stats=result.stats)

    async def open_compressor(self, item: Compressor) -> BaseContextCompressor:
        """Build the (not yet called) compressor of ``item``; the caller
        must ``aclose`` it and end its transaction before calling it.
        Raises the credential errors, ``McpUrlRejectedError`` or
        ``McpError``."""
        credentials = self.decrypt_credentials(item)
        additional = dict(item.additional_args)
        secret_args: dict[str, Any] = credentials.secret_args.get_secret_value()
        timeout = float(
            secret_args.get(
                "timeout_seconds",
                additional.get("timeout_seconds", DEFAULT_TIMEOUT),
            )
        )
        if item.kind == CompressorKind.BUILTIN.value:
            return self._builtin_factory(
                BuiltinCompressor(item.builtin_name or ""), additional, timeout
            )
        validated = await validate_mcp_url(
            item.url or "",
            dev_http_hosts=self._dev_http_hosts,
            resolver=self._resolver,
        )
        headers = build_headers(
            CLIENT_AUTH[McpAuthType(item.auth_type)],
            dict(item.auth_params),
            credentials.secret,
        )
        for source in (additional, secret_args):
            headers.update(source.get("headers") or {})
        query = {
            **(additional.get("query_params") or {}),
            **(secret_args.get("query_params") or {}),
        }
        url = with_query(validated.url, query)
        if item.protocol == CompressorProtocol.HTTP.value:
            if self._http_factory is None:
                raise McpError("no client configured")
            return HttpCompressor(
                url, self._http_factory(validated, headers, timeout)
            )
        if self._mcp_factory is None:
            raise McpError("no client configured")
        return McpCompressor(
            self._mcp_factory(
                url,
                ClientTransport(
                    item.transport or ClientTransport.STREAMABLE_HTTP.value
                ),
                headers,
                timeout,
            )
        )

    async def _get_managed(
        self, principal: Principal, compressor_id: uuid.UUID
    ) -> Compressor:
        item = await self.get_visible(principal, compressor_id)
        if not _can_manage(principal, item):
            raise CompressorAccessDeniedError
        return item

    async def _check_url(self, url: str) -> None:
        await validate_mcp_url(
            url, dev_http_hosts=self._dev_http_hosts, resolver=self._resolver
        )

    # -- Scope-trusting operations ---------------------------------------

    async def create(
        self,
        organization_id: uuid.UUID | None,
        owner_id: uuid.UUID | None,
        data: CompressorCreateSchema,
    ) -> Compressor:
        """Raises ``CompressorNameConflictError`` or
        ``CredentialEncryptionNotConfiguredError``."""
        transport = data.transport
        if data.protocol is CompressorProtocol.MCP and transport is None:
            transport = McpTransport.STREAMABLE_HTTP
        item = Compressor(
            organization_id=organization_id,
            owner_id=owner_id,
            name=data.name,
            name_lower=name_key(data.name),
            kind=data.kind.value,
            builtin_name=data.builtin_name.value if data.builtin_name else None,
            protocol=data.protocol.value if data.protocol else None,
            transport=transport.value if transport else None,
            url=data.url,
            auth_type=data.auth.type.value,
            auth_params=auth_params(data.auth),
            additional_args=data.additional_args,
        )
        self._set_credentials(
            item,
            self._credential_columns(
                auth_secret(data.auth), data.secret_args.get_secret_value()
            ),
        )
        await self._apply_checking_name(lambda: self.session.add(item))
        await self.session.refresh(item)
        return item

    async def get(self, compressor_id: uuid.UUID) -> Compressor:
        item = await self.compressors.get(compressor_id)
        if item is None:
            raise CompressorNotFoundError(compressor_id)
        return item

    async def update(
        self, compressor_id: uuid.UUID, data: CompressorUpdateSchema
    ) -> Compressor:
        """Partial update. Raises ``CompressorNotFoundError``,
        ``CompressorNameConflictError``, ``CompressorInputError``,
        ``CredentialEncryptionNotConfiguredError`` or
        ``CredentialDecryptionError``."""
        item = await self.get(compressor_id)
        fields = data.model_fields_set
        if item.kind == CompressorKind.BUILTIN.value and fields & {
            "url",
            "transport",
            "auth",
            "secret_args",
        }:
            raise CompressorInputError(
                "a builtin compressor has only a name and options"
            )
        if data.transport is not None and (
            item.protocol != CompressorProtocol.MCP.value
        ):
            raise CompressorInputError("transport applies to protocol mcp only")
        touches_args = bool(fields & {"auth", "additional_args", "secret_args"})
        replaces_all = data.auth is not None and data.secret_args is not None
        current = (
            self.decrypt_credentials(item)
            if touches_args and not replaces_all
            else McpServerCredentialsSchema()
        )
        if data.auth is not None:
            auth_type = data.auth.type
            params = auth_params(data.auth)
            secret = auth_secret(data.auth)
        else:
            auth_type = McpAuthType(item.auth_type)
            params = item.auth_params
            secret = (
                current.secret.get_secret_value() if current.secret else None
            )
        additional = (
            data.additional_args
            if data.additional_args is not None
            else item.additional_args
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
                raise CompressorInputError(str(exc)) from None
        columns = (
            self._credential_columns(secret, secret_args)
            if data.auth is not None or data.secret_args is not None
            else None
        )

        def apply() -> None:
            if data.name is not None:
                item.name = data.name
                item.name_lower = name_key(data.name)
            if data.url is not None:
                item.url = data.url
            if data.transport is not None:
                item.transport = data.transport.value
            if data.additional_args is not None:
                item.additional_args = data.additional_args
            if columns is not None:
                item.auth_type = auth_type.value
                item.auth_params = params
                self._set_credentials(item, columns)

        try:
            await self._apply_checking_name(apply)
        except CompressorNameConflictError:
            await self.session.refresh(item)
            raise
        await self.session.refresh(item)
        return item

    async def deactivate(self, compressor_id: uuid.UUID) -> Compressor:
        """Definitions are never deleted, so later references stay valid."""
        item = await self.get(compressor_id)
        item.is_active = False
        await self.session.flush()
        await self.session.refresh(item)
        return item

    async def rotate_credentials(self) -> CredentialRotationSchema:
        """Re-encrypt every stored credential under the first key; rows no
        key decrypts are reported, never raised."""
        cipher = self._require_cipher()
        rotated = skipped = 0
        unreadable: list[uuid.UUID] = []
        for item_id, token in await self.compressors.list_encrypted():
            try:
                new_token = cipher.rotate(token)
            except CredentialDecryptionError:
                unreadable.append(item_id)
                continue
            if await self.compressors.replace_token(item_id, token, new_token):
                rotated += 1
            else:
                skipped += 1
        return CredentialRotationSchema(
            rotated=rotated, skipped=skipped, unreadable=unreadable
        )

    def decrypt_credentials(
        self, item: Compressor
    ) -> McpServerCredentialsSchema:
        if item.encrypted_credentials is None:
            return McpServerCredentialsSchema()
        payload = self._require_cipher().decrypt(item.encrypted_credentials)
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
        item: Compressor, columns: tuple[str | None, bool, list[str]]
    ) -> None:
        (
            item.encrypted_credentials,
            item.has_secret,
            item.secret_args_keys,
        ) = columns

    async def _apply_checking_name(self, apply: Callable[[], None]) -> None:
        """Make the changes and flush inside a SAVEPOINT, so a name
        conflict leaves the caller's transaction usable."""
        try:
            async with self.session.begin_nested():
                apply()
                await self.session.flush()
        except IntegrityError as exc:
            if _is_unique_violation(exc):
                raise CompressorNameConflictError from None
            raise
