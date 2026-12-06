import pytest

from components.core.config import SettingsSchema
from components.mcp.exceptions import UnsafeMCPUrlError
from components.mcp.url_guard import (
    Resolver,
    is_blocked_address,
    validate_mcp_url,
)

PUBLIC = "93.184.216.34"


def fixed(*addresses: str) -> Resolver:
    async def resolver(host: str, port: int) -> list[str]:
        return list(addresses)

    return resolver


async def failing(host: str, port: int) -> list[str]:
    raise OSError("secret-internal-dns.corp: NXDOMAIN")


async def test_public_https_is_accepted() -> None:
    result = await validate_mcp_url(
        "https://mcp.example.com/sse", resolver=fixed(PUBLIC)
    )
    assert result.addresses == (PUBLIC,)
    assert result.port == 443


@pytest.mark.parametrize(
    "url",
    [
        "http://mcp.example.com/",
        "ftp://mcp.example.com/",
        "file:///etc/passwd",
        "gopher://mcp.example.com/",
        "javascript:alert(1)",
        "//mcp.example.com/",
        "mcp.example.com",
        "",
        "https://",
        "https://user:pw@mcp.example.com/",
        "https://mcp.example.com:99999/",
        "https://mcp.example.com\\@127.0.0.1/",
        "https://mcp.example.com/ x",
        "https://mcp.example.com/\n",
    ],
)
async def test_malformed_or_non_https_rejected(url: str) -> None:
    with pytest.raises(UnsafeMCPUrlError):
        await validate_mcp_url(url, resolver=fixed(PUBLIC))


@pytest.mark.parametrize(
    "url",
    [
        "https://169.254.169.254/latest/meta-data/",
        "https://127.0.0.1/",
        "https://127.1/",
        "https://2130706433/",
        "https://0x7f000001/",
        "https://0.0.0.0/",
        "https://10.0.0.5/",
        "https://172.16.0.1/",
        "https://192.168.1.1/",
        "https://100.100.100.200/",
        "https://100.64.0.1/",
        "https://[::1]/",
        "https://[::]/",
        "https://[fe80::1]/",
        "https://[fc00::1]/",
        "https://[fd00:ec2::254]/",
        "https://[::ffff:127.0.0.1]/",
        "https://[::ffff:169.254.169.254]/",
        "https://[64:ff9b::7f00:1]/",
        "https://[2002:7f00:1::]/",
        "https://224.0.0.1/",
    ],
)
async def test_internal_literals_rejected(url: str) -> None:
    # Resolver would return a public address; literals must not be trusted
    # to it.
    with pytest.raises(UnsafeMCPUrlError):
        await validate_mcp_url(url, resolver=fixed(PUBLIC))


@pytest.mark.parametrize(
    "resolved",
    [
        ["169.254.169.254"],
        ["127.0.0.1"],
        ["::1"],
        ["fe80::1%eth0"],
        ["::ffff:10.0.0.1"],
        [PUBLIC, "10.0.0.1"],
        ["2606:4700::1111", "::1"],
        ["not-an-ip"],
    ],
)
async def test_hostnames_resolving_internal_rejected(
    resolved: list[str],
) -> None:
    with pytest.raises(UnsafeMCPUrlError):
        await validate_mcp_url(
            "https://evil.example.com/", resolver=fixed(*resolved)
        )


async def test_dns_rebinding_caught_on_second_validation() -> None:
    url = "https://rebind.example.com/"
    await validate_mcp_url(url, resolver=fixed(PUBLIC))
    with pytest.raises(UnsafeMCPUrlError):
        await validate_mcp_url(url, resolver=fixed("169.254.169.254"))


async def test_trailing_dot_and_case_do_not_bypass() -> None:
    with pytest.raises(UnsafeMCPUrlError):
        await validate_mcp_url(
            "https://LOCALHOST./", resolver=fixed("127.0.0.1")
        )


async def test_http_only_for_dev_allowlist() -> None:
    result = await validate_mcp_url(
        "http://localhost:8080/mcp",
        allow_http_hosts=["localhost"],
        resolver=fixed("127.0.0.1"),
    )
    assert result.port == 8080
    with pytest.raises(UnsafeMCPUrlError):
        await validate_mcp_url(
            "http://other.example.com/",
            allow_http_hosts=["localhost"],
            resolver=fixed(PUBLIC),
        )


async def test_errors_do_not_leak_internal_details() -> None:
    for resolver in (fixed("10.1.2.3"), failing):
        with pytest.raises(UnsafeMCPUrlError) as info:
            await validate_mcp_url("https://x.example.com/", resolver=resolver)
        text = str(info.value)
        assert text == UnsafeMCPUrlError.PUBLIC_MESSAGE
        assert "10.1.2.3" not in text
        assert "NXDOMAIN" not in text
        assert info.value.__cause__ is None


async def test_empty_resolution_rejected() -> None:
    with pytest.raises(UnsafeMCPUrlError):
        await validate_mcp_url("https://x.example.com/", resolver=fixed())


def test_is_blocked_address_public_ok() -> None:
    assert not is_blocked_address(PUBLIC)
    assert not is_blocked_address("2606:4700:4700::1111")


def test_settings_parse_http_hosts(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MCP_ALLOW_HTTP_HOSTS", " LocalHost, dev.local ,")
    settings = SettingsSchema(
        _env_file=None,
        database_url="postgresql+asyncpg://u:p@h/db",
        rabbitmq_url="amqp://u:p@h/",
        jwt_secret_key="abcdefghijklmnopqrstuvwxyz0123456789",
    )
    assert settings.mcp_allow_http_hosts == ["localhost", "dev.local"]
