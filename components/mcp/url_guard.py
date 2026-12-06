"""SSRF protection for user-supplied MCP server URLs.

Call ``validate_mcp_url`` when a URL is saved and again before every
connection, and connect to the returned ``addresses`` (not the host name) so
a second DNS lookup cannot rebind the host to an internal address.
"""

import asyncio
import ipaddress
import logging
import socket
from collections.abc import Awaitable, Callable, Collection
from dataclasses import dataclass
from urllib.parse import urlsplit

from components.mcp.exceptions import UnsafeMCPUrlError

logger = logging.getLogger(__name__)

IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address
Resolver = Callable[[str, int], Awaitable[list[str]]]

MAX_URL_LENGTH = 2048
# Cloud metadata endpoints that some stacks place outside link-local ranges.
_METADATA_NETWORKS = (
    ipaddress.ip_network("169.254.0.0/16"),
    ipaddress.ip_network("100.100.100.200/32"),
    ipaddress.ip_network("fd00:ec2::/32"),
)
_EXTRA_BLOCKED = (
    ipaddress.ip_network("100.64.0.0/10"),  # carrier-grade NAT
    ipaddress.ip_network("64:ff9b::/96"),  # NAT64
    ipaddress.ip_network("2002::/16"),  # 6to4
)


@dataclass(frozen=True)
class ResolvedMCPUrl:
    url: str
    host: str
    port: int
    addresses: tuple[str, ...]


async def default_resolver(host: str, port: int) -> list[str]:
    loop = asyncio.get_running_loop()
    infos = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return [str(info[4][0]) for info in infos]


def _normalize(address: str) -> IPAddress:
    ip = ipaddress.ip_address(address.split("%", 1)[0])
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped is not None:
            return ip.ipv4_mapped
        if ip.sixtofour is not None:
            return ip.sixtofour
    return ip


def is_blocked_address(address: str) -> bool:
    """True for any address that is not a normal public unicast address."""
    try:
        ip = _normalize(address)
    except ValueError:
        return True
    if not ip.is_global or ip.is_multicast:
        return True
    return any(
        ip.version == net.version and ip in net
        for net in (*_METADATA_NETWORKS, *_EXTRA_BLOCKED)
    )


def _looks_numeric(host: str) -> bool:
    labels = host.split(".")
    return all(
        label.isdigit() or label.startswith("0x") for label in labels if label
    ) and bool(labels[-1])


def _reject(reason: str, url: str) -> UnsafeMCPUrlError:
    # The URL is the user's own input; resolved addresses are never logged
    # next to anything returned to the user.
    logger.warning("MCP URL rejected: %s", reason)
    return UnsafeMCPUrlError(reason)


async def validate_mcp_url(
    url: str,
    *,
    allow_http_hosts: Collection[str] = (),
    resolver: Resolver = default_resolver,
) -> ResolvedMCPUrl:
    if not isinstance(url, str) or not url or len(url) > MAX_URL_LENGTH:
        raise _reject("bad_url", url)
    if any(c.isspace() or ord(c) < 32 or c == "\\" for c in url):
        raise _reject("bad_url", url)
    try:
        parts = urlsplit(url)
        host = parts.hostname
        port = parts.port
    except ValueError:
        raise _reject("bad_url", url) from None
    scheme = parts.scheme.lower()
    if scheme not in ("https", "http") or not host:
        raise _reject("bad_scheme_or_host", url)
    if parts.username is not None or parts.password is not None:
        raise _reject("userinfo", url)

    host = host.lower().rstrip(".")
    dev_hosts = {h.lower() for h in allow_http_hosts}
    dev_allowed = host in dev_hosts
    if scheme == "http" and not dev_allowed:
        raise _reject("http_not_allowed", url)
    port = port or (443 if scheme == "https" else 80)

    try:
        literal = _normalize(host)
    except ValueError:
        literal = None
        # Shorthand IPs (127.1, 2130706433, 0x7f000001) are not valid
        # literals here but resolvers may expand them; refuse them.
        if _looks_numeric(host):
            raise _reject("numeric_host", url) from None
    try:
        if literal is not None:
            addresses = [str(literal)]
        else:
            addresses = await resolver(host, port)
    except (OSError, UnicodeError):
        raise _reject("resolve_failed", url) from None
    if not addresses:
        raise _reject("resolve_failed", url)

    # Allowlisted dev hosts are explicitly trusted (e.g. localhost).
    if not dev_allowed and any(is_blocked_address(a) for a in addresses):
        raise _reject("blocked_address", url)
    return ResolvedMCPUrl(
        url=url, host=host, port=port, addresses=tuple(dict.fromkeys(addresses))
    )
