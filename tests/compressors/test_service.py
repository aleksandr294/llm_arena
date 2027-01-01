"""Access rules, opening and testing of compressors, without a database."""

import pytest

from components.compressors.enums import CompressorTestFailureKind as Kind
from components.compressors.exceptions import (
    CompressorAccessDeniedError,
    CompressorInputError,
    CompressorNotFoundError,
)
from components.compressors.schemas import CompressorUpdateSchema
from components.mcp_servers.exceptions import (
    CredentialEncryptionNotConfiguredError,
)
from components.third_party.compression.builtin import HeadroomCompressor
from components.third_party.compression.enums import CompressionReason
from components.third_party.compression.exceptions import CompressionError
from components.third_party.compression.remote import (
    HttpCompressor,
    McpCompressor,
)
from components.third_party.mcp.exceptions import McpUrlRejectedError
from tests.compressors.helpers import (
    ADMIN,
    ORG,
    OTHER_ADMIN,
    OTHER_ORG,
    SECRET,
    STAFF,
    SUPERADMIN,
    TENANT,
    Factory,
    HttpFactory,
    StubCompressor,
    make_cipher,
    make_compressor,
    make_service,
    private_resolver,
)


async def test_visibility_and_management() -> None:
    cipher = make_cipher()
    own = make_compressor(cipher, ORG)
    external = make_compressor(cipher, None)
    foreign = make_compressor(cipher, OTHER_ORG)
    service, _ = make_service([own, external, foreign], cipher)

    assert await service.get_visible(STAFF, external.id) is external
    with pytest.raises(CompressorNotFoundError):
        await service.get_visible(STAFF, foreign.id)
    assert await service.get_visible(SUPERADMIN, foreign.id) is foreign
    with pytest.raises(CompressorAccessDeniedError):
        await service.deactivate_compressor(ADMIN, external.id)
    with pytest.raises(CompressorNotFoundError):
        await service.update_compressor(
            OTHER_ADMIN, own.id, CompressorUpdateSchema(name="x")
        )


async def test_open_http_passes_headers_query_and_pinned_url() -> None:
    cipher = make_cipher()
    http = HttpFactory()
    service, _ = make_service(
        [item := make_compressor(cipher)], cipher, http_factory=http
    )

    compressor = await service.open_compressor(item)

    assert isinstance(compressor, HttpCompressor)
    url, host, headers, timeout = http.calls[0]
    assert host == "c.example.com"
    assert url.startswith("https://c.example.com/compress?x=1")
    assert headers["Authorization"] == f"Bearer {SECRET}"
    assert headers["X-Tenant"] == TENANT
    assert timeout == 30.0
    await compressor.aclose()


async def test_open_mcp_and_builtin() -> None:
    cipher = make_cipher()
    factory = Factory()
    mcp = make_compressor(
        cipher,
        protocol="mcp",
        transport="sse",
        auth_type="none",
        encrypted_credentials=None,
        has_secret=False,
        secret_args_keys=[],
    )
    service, _ = make_service([mcp], cipher, mcp_factory=factory)
    assert isinstance(await service.open_compressor(mcp), McpCompressor)
    assert factory.clients[0].transport.value == "sse"

    builtin = make_compressor(
        cipher,
        kind="builtin",
        builtin_name="headroom",
        protocol=None,
        url=None,
        auth_type="none",
        encrypted_credentials=None,
        has_secret=False,
        secret_args_keys=[],
        additional_args={"model": "m"},
    )
    service, _ = make_service([builtin], cipher)
    assert isinstance(
        await service.open_compressor(builtin), HeadroomCompressor
    )


async def test_open_rejects_private_address_before_connecting() -> None:
    cipher = make_cipher()
    http = HttpFactory()
    item = make_compressor(cipher)
    service, _ = make_service(
        [item], cipher, http_factory=http, resolver=private_resolver
    )

    with pytest.raises(McpUrlRejectedError):
        await service.open_compressor(item)
    assert http.calls == []


async def test_open_without_cipher_fails_for_stored_secret() -> None:
    item = make_compressor(make_cipher())
    service, _ = make_service([item], None, http_factory=HttpFactory())
    with pytest.raises(CredentialEncryptionNotConfiguredError):
        await service.open_compressor(item)


async def test_test_success_releases_transaction_first() -> None:
    cipher = make_cipher()
    item = make_compressor(cipher)
    service, session = make_service([item], cipher, http_factory=HttpFactory())

    result = await service.test_compressor(STAFF, item.id)

    assert result.ok is True
    assert result.stats is not None
    assert result.stats.chars_after < result.stats.chars_before
    assert session.rollbacks == 1
    assert SECRET not in result.model_dump_json()


@pytest.mark.parametrize(
    ("status", "kind"),
    [(401, Kind.AUTH), (500, Kind.CONNECTION)],
)
async def test_test_failures_have_fixed_messages(
    status: int, kind: Kind
) -> None:
    import httpx

    cipher = make_cipher()
    item = make_compressor(cipher)
    service, _ = make_service(
        [item],
        cipher,
        http_factory=HttpFactory(
            lambda r: httpx.Response(status, text=f"leak {SECRET}")
        ),
    )

    result = await service.test_compressor(STAFF, item.id)

    assert result.ok is False
    assert result.error_kind is kind
    assert SECRET not in result.model_dump_json()


async def test_test_reports_unavailable_library_and_url_rejection() -> None:
    cipher = make_cipher()
    builtin = make_compressor(
        cipher,
        kind="builtin",
        builtin_name="headroom",
        protocol=None,
        url=None,
        auth_type="none",
        encrypted_credentials=None,
        has_secret=False,
        secret_args_keys=[],
    )
    stub = StubCompressor(CompressionError(CompressionReason.UNAVAILABLE))
    service, _ = make_service(
        [builtin], cipher, builtin_factory=lambda n, o, t: stub
    )
    result = await service.test_compressor(STAFF, builtin.id)
    assert result.error_kind is Kind.UNAVAILABLE
    assert stub.closed

    remote = make_compressor(cipher)
    service, _ = make_service(
        [remote], cipher, http_factory=HttpFactory(), resolver=private_resolver
    )
    assert (
        await service.test_compressor(STAFF, remote.id)
    ).error_kind is Kind.URL_REJECTED


async def test_test_unreadable_credentials() -> None:
    item = make_compressor(make_cipher())
    service, _ = make_service([item], make_cipher(), http_factory=HttpFactory())
    result = await service.test_compressor(STAFF, item.id)
    assert result.error_kind is Kind.CREDENTIALS_UNAVAILABLE


async def test_builtin_update_rules() -> None:
    cipher = make_cipher()
    builtin = make_compressor(
        cipher,
        kind="builtin",
        builtin_name="headroom",
        protocol=None,
        url=None,
        auth_type="none",
        encrypted_credentials=None,
        has_secret=False,
        secret_args_keys=[],
    )
    service, _ = make_service([builtin], cipher)
    with pytest.raises(CompressorInputError):
        await service.update(
            builtin.id, CompressorUpdateSchema(url="https://a.example.com")
        )
    http = make_compressor(cipher)
    service, _ = make_service([http], cipher)
    with pytest.raises(CompressorInputError):
        await service.update(http.id, CompressorUpdateSchema(transport="sse"))
