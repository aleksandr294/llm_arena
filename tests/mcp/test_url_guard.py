from typing import Any

import pytest

from components.core.config import SettingsSchema
from components.third_party.mcp.enums import UrlRejectionReason
from components.third_party.mcp.exceptions import (
    PUBLIC_REJECTION_MESSAGE,
    McpUrlRejectedError,
)
from components.third_party.mcp.url_guard import (
    Resolver,
    parse_dev_http_hosts,
    validate_mcp_url,
)


def fixed(*addresses: str) -> Resolver:
    async def resolver(host: str, port: int) -> list[str]:
        return list(addresses)

    return resolver


async def failing(host: str, port: int) -> list[str]:
    raise OSError("secret-internal-dns.corp NXDOMAIN")


async def reason(
    url: str, resolver: Resolver | None = None, **kwargs: Any
) -> UrlRejectionReason:
    with pytest.raises(McpUrlRejectedError) as info:
        await validate_mcp_url(
            url, resolver=resolver or fixed("93.184.216.34"), **kwargs
        )
    return info.value.reason


async def test_public_https_is_accepted() -> None:
    result = await validate_mcp_url(
        "https://Mcp.Example.com/sse", resolver=fixed("93.184.216.34")
    )
    assert result.host == "mcp.example.com"
    assert result.port == 443
    assert result.addresses == ("93.184.216.34",)


async def test_public_ipv6_is_accepted() -> None:
    result = await validate_mcp_url(
        "https://[2606:4700::1111]:8443/", resolver=fixed("2606:4700::1111")
    )
    assert result.port == 8443


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1",
        "127.1.2.3",
        "10.0.0.5",
        "172.16.0.1",
        "192.168.1.1",
        "169.254.169.254",
        "169.254.0.1",
        "100.64.0.1",
        "0.0.0.0",
        "224.0.0.1",
        "240.0.0.1",
        "255.255.255.255",
        "192.0.0.1",
        "::1",
        "::",
        "fe80::1",
        "fd00::1",
        "fc00::1",
        "fd00:ec2::254",
        "ff02::1",
        "::ffff:127.0.0.1",
        "::ffff:169.254.169.254",
        "::ffff:10.0.0.1",
        "64:ff9b::7f00:1",
        "64:ff9b::a9fe:a9fe",
        "2002:7f00:1::",
        "2002:a9fe:a9fe::",
    ],
)
async def test_internal_addresses_are_rejected(address: str) -> None:
    assert (
        await reason("https://x.example.com/", fixed(address))
        == UrlRejectionReason.BLOCKED_ADDRESS
    )


async def test_one_bad_address_among_public_ones_rejects() -> None:
    assert (
        await reason(
            "https://x.example.com/", fixed("93.184.216.34", "10.0.0.1")
        )
        == UrlRejectionReason.BLOCKED_ADDRESS
    )


@pytest.mark.parametrize(
    "url",
    [
        "https://127.0.0.1/",
        "https://169.254.169.254/latest/meta-data/",
        "https://[::1]/",
        "https://[::ffff:127.0.0.1]/",
        "https://[fe80::1]/",
        "https://2130706433/",
        "https://0x7f000001/",
        "https://017700000001/",
        "https://127.1/",
    ],
)
async def test_literal_hosts_are_checked_by_resolved_address(url: str) -> None:
    import ipaddress
    import socket

    async def resolver(host: str, port: int) -> list[str]:
        # Mimic getaddrinfo for numeric forms.
        try:
            return [socket.inet_ntoa(socket.inet_aton(host))]
        except OSError:
            return [str(ipaddress.ip_address(host))]

    assert await reason(url, resolver) == UrlRejectionReason.BLOCKED_ADDRESS


@pytest.mark.parametrize(
    "url",
    [
        "http://mcp.example.com/",
        "ftp://mcp.example.com/",
        "file:///etc/passwd",
        "gopher://mcp.example.com/",
        "ws://mcp.example.com/",
        "javascript:alert(1)",
        "//mcp.example.com/",
        "mcp.example.com",
    ],
)
async def test_non_https_schemes_are_rejected(url: str) -> None:
    assert await reason(url) in {
        UrlRejectionReason.SCHEME,
        UrlRejectionReason.MALFORMED,
    }


@pytest.mark.parametrize(
    "url",
    [
        "https://user:pw@mcp.example.com/",
        "https://mcp.example.com@evil.example/",
        "https://evil.example\\@mcp.example.com/",
    ],
)
async def test_userinfo_and_backslash_tricks_are_rejected(url: str) -> None:
    assert await reason(url) in {
        UrlRejectionReason.USERINFO,
        UrlRejectionReason.MALFORMED,
    }


@pytest.mark.parametrize(
    "url",
    [
        "",
        "https://",
        "https:///path",
        "https://mcp.example.com:0/",
        "https://mcp.example.com:99999/",
        "https://mcp.example.com:abc/",
        "https://mcp.example.com/\nHost: evil",
        "https://mcp.example.com/ x",
        "https://mcp.example.com/\x00",
        "https://mcp.exämple.com/",
        "https://[::1/",
        "https://" + "a" * 3000 + ".com/",
    ],
)
async def test_malformed_urls_are_rejected(url: str) -> None:
    assert await reason(url) == UrlRejectionReason.MALFORMED


@pytest.mark.parametrize(
    "host",
    [
        "localhost",
        "LOCALHOST.",
        "app.localhost",
        "metadata.google.internal",
        "metadata",
        "db.internal",
        "printer.local",
    ],
)
async def test_internal_hostnames_are_rejected_before_dns(host: str) -> None:
    async def resolver(h: str, p: int) -> list[str]:
        raise AssertionError("must not resolve")

    assert (
        await reason(f"https://{host}/", resolver)
        == UrlRejectionReason.BLOCKED_HOST
    )


async def test_dns_failure_and_empty_answer_are_rejected() -> None:
    assert await reason("https://a.example.com/", failing) == (
        UrlRejectionReason.UNRESOLVED
    )
    assert await reason("https://a.example.com/", fixed()) == (
        UrlRejectionReason.UNRESOLVED
    )
    assert await reason("https://a.example.com/", fixed("not-an-ip")) == (
        UrlRejectionReason.UNRESOLVED
    )


async def test_dns_rebinding_is_caught_on_revalidation() -> None:
    answers = [["93.184.216.34"], ["169.254.169.254"]]

    async def resolver(host: str, port: int) -> list[str]:
        return answers.pop(0)

    url = "https://rebind.example.com/"
    await validate_mcp_url(url, resolver=resolver)  # at save
    with pytest.raises(McpUrlRejectedError):  # at connect
        await validate_mcp_url(url, resolver=resolver)


async def test_errors_do_not_leak_internals() -> None:
    messages = set()
    for url, resolver in [
        ("https://10.0.0.7:6379/", fixed("10.0.0.7")),
        ("https://secret-internal-dns.corp/", failing),
        ("http://secret-internal-dns.corp/", None),
        ("https://localhost/", None),
    ]:
        with pytest.raises(McpUrlRejectedError) as info:
            await validate_mcp_url(
                url, resolver=resolver or fixed("93.184.216.34")
            )
        text = str(info.value)
        messages.add(text)
        for secret in ("10.0.0.7", "secret-internal", "localhost", "6379"):
            assert secret not in text
            assert secret not in repr(info.value)
    assert messages == {PUBLIC_REJECTION_MESSAGE}


async def test_dev_allowlist_permits_http_and_loopback() -> None:
    result = await validate_mcp_url(
        "http://localhost:8765/mcp",
        dev_http_hosts=parse_dev_http_hosts(" LocalHost , "),
        resolver=fixed("127.0.0.1"),
    )
    assert result.scheme == "http"
    assert result.port == 8765


async def test_dev_allowlist_is_per_host_and_blocks_metadata() -> None:
    allow = {"localhost"}
    assert (
        await reason("http://other.example.com/", dev_http_hosts=allow)
        == UrlRejectionReason.SCHEME
    )
    assert (
        await reason(
            "http://localhost/",
            fixed("169.254.169.254"),
            dev_http_hosts=allow,
        )
        == UrlRejectionReason.BLOCKED_ADDRESS
    )


def test_setting_defaults_to_empty_allowlist() -> None:
    assert SettingsSchema.model_fields["mcp_dev_http_hosts"].default == ""
    assert parse_dev_http_hosts("") == frozenset()
