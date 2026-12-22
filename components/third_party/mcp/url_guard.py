"""SSRF guard for user-supplied MCP server URLs.

Run ``validate_mcp_url`` when a URL is saved and again before every
connection: DNS answers can change between the two (rebinding). Connect to
the returned ``addresses`` instead of resolving the host a second time.
"""

import asyncio
import ipaddress
import socket
from collections.abc import Awaitable, Callable, Collection
from dataclasses import dataclass
from urllib.parse import urlsplit

from components.third_party.mcp.enums import UrlRejectionReason
from components.third_party.mcp.exceptions import McpUrlRejectedError

IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address
Resolver = Callable[[str, int], Awaitable[list[str]]]

MAX_URL_LENGTH = 2048
# Resolve to internal addresses anyway; named so they fail without DNS too.
BLOCKED_HOSTNAMES = frozenset(
    {"localhost", "metadata", "metadata.google.internal"}
)
BLOCKED_HOST_SUFFIXES = (".localhost", ".internal", ".local")
NAT64_PREFIX = ipaddress.ip_network("64:ff9b::/96")
SIXTO4_PREFIX = ipaddress.ip_network("2002::/16")


@dataclass(frozen=True)
class ValidatedMcpUrl:
    url: str
    scheme: str
    host: str
    port: int
    addresses: tuple[str, ...]


async def default_resolver(host: str, port: int) -> list[str]:
    loop = asyncio.get_running_loop()
    infos = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return [str(info[4][0]) for info in infos]


def parse_dev_http_hosts(raw: str) -> frozenset[str]:
    """Parse the comma-separated ``MCP_DEV_HTTP_HOSTS`` setting."""
    return frozenset(
        part.strip().lower().rstrip(".")
        for part in raw.split(",")
        if part.strip()
    )


def _embedded_ipv4(ip: IPAddress) -> ipaddress.IPv4Address | None:
    if isinstance(ip, ipaddress.IPv4Address):
        return None
    if ip.ipv4_mapped is not None:
        return ip.ipv4_mapped
    if ip in NAT64_PREFIX:
        return ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
    if ip in SIXTO4_PREFIX:
        return ipaddress.IPv4Address((int(ip) >> 80) & 0xFFFFFFFF)
    return None


def _is_blocked(ip: IPAddress, *, dev_host: bool) -> bool:
    embedded = _embedded_ipv4(ip)
    if embedded is not None:
        return _is_blocked(embedded, dev_host=dev_host)
    if (
        ip.is_link_local  # includes 169.254.169.254 metadata
        or ip.is_unspecified
        or ip.is_multicast
    ):
        return True
    if dev_host:
        # The dev allowlist may reach loopback/private services only.
        return False
    return not ip.is_global


def _reject(reason: UrlRejectionReason) -> McpUrlRejectedError:
    return McpUrlRejectedError(reason)


async def validate_mcp_url(
    url: str,
    *,
    dev_http_hosts: Collection[str] = (),
    resolver: Resolver | None = None,
) -> ValidatedMcpUrl:
    """Return the vetted URL or raise ``McpUrlRejectedError``."""
    if resolver is None:
        resolver = default_resolver
    if (
        not url
        or len(url) > MAX_URL_LENGTH
        or not url.isascii()
        or any(ch.isspace() or ord(ch) < 32 or ch == "\\" for ch in url)
    ):
        raise _reject(UrlRejectionReason.MALFORMED)
    try:
        parts = urlsplit(url)
        port = parts.port
        hostname = parts.hostname
    except ValueError:
        raise _reject(UrlRejectionReason.MALFORMED) from None
    if (
        parts.username is not None
        or parts.password is not None
        or "@" in (parts.netloc)
    ):
        raise _reject(UrlRejectionReason.USERINFO)
    if not hostname:
        raise _reject(UrlRejectionReason.MALFORMED)

    host = hostname.lower().rstrip(".")
    allowed_dev = {h.lower().rstrip(".") for h in dev_http_hosts}
    dev_host = host in allowed_dev
    scheme = parts.scheme.lower()
    if scheme == "http":
        if not dev_host:
            raise _reject(UrlRejectionReason.SCHEME)
    elif scheme != "https":
        raise _reject(UrlRejectionReason.SCHEME)
    if port == 0:
        raise _reject(UrlRejectionReason.MALFORMED)
    effective_port = (
        port if port is not None else (80 if scheme == "http" else 443)
    )

    if not dev_host and (
        host in BLOCKED_HOSTNAMES or host.endswith(BLOCKED_HOST_SUFFIXES)
    ):
        raise _reject(UrlRejectionReason.BLOCKED_HOST)

    try:
        raw_addresses = await resolver(host, effective_port)
        addresses = [
            ipaddress.ip_address(a.split("%")[0]) for a in raw_addresses
        ]
    except (OSError, ValueError):
        raise _reject(UrlRejectionReason.UNRESOLVED) from None
    if not addresses:
        raise _reject(UrlRejectionReason.UNRESOLVED)
    # One bad answer rejects the host: mixed answers are a rebinding trick.
    if any(_is_blocked(ip, dev_host=dev_host) for ip in addresses):
        raise _reject(UrlRejectionReason.BLOCKED_ADDRESS)

    return ValidatedMcpUrl(
        url=url,
        scheme=scheme,
        host=host,
        port=effective_port,
        addresses=tuple(dict.fromkeys(str(ip) for ip in addresses)),
    )
