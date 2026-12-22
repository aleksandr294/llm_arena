"""HTTP transport that connects only to addresses vetted by the URL guard.

``validate_mcp_url`` returns the IPs it checked. Handing the original URL to
an HTTP client would resolve the host again, and a rebinding DNS server could
answer differently the second time. This transport dials the vetted IPs
directly, while the request keeps the real hostname, so TLS SNI, certificate
hostname verification and the ``Host`` header are unchanged.
"""

import ssl
from collections.abc import Iterable

import httpcore
import httpx
from httpcore import AsyncNetworkBackend, AsyncNetworkStream
from httpcore._backends.auto import AutoBackend

from components.third_party.mcp.enums import UrlRejectionReason
from components.third_party.mcp.exceptions import McpUrlRejectedError
from components.third_party.mcp.url_guard import ValidatedMcpUrl


class PinnedNetworkBackend(AsyncNetworkBackend):
    def __init__(
        self,
        host: str,
        port: int,
        addresses: Iterable[str],
        backend: AsyncNetworkBackend | None = None,
    ) -> None:
        self._host = host
        self._port = port
        self._addresses = tuple(addresses)
        self._backend = backend if backend is not None else AutoBackend()

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,  # noqa: ASYNC109 - httpcore API
        local_address: str | None = None,
        socket_options: Iterable[httpcore.SOCKET_OPTION] | None = None,
    ) -> AsyncNetworkStream:
        # Any other target (a redirect, a second host) was never validated.
        if host.lower().rstrip(".") != self._host or port != self._port:
            raise McpUrlRejectedError(UrlRejectionReason.BLOCKED_HOST)
        last_error: Exception | None = None
        for address in self._addresses:
            try:
                return await self._backend.connect_tcp(
                    address,
                    port,
                    timeout=timeout,
                    local_address=local_address,
                    socket_options=socket_options,
                )
            except httpcore.ConnectError as exc:
                last_error = exc
        raise last_error or httpcore.ConnectError("no addresses")

    async def connect_unix_socket(
        self,
        path: str,
        timeout: float | None = None,  # noqa: ASYNC109 - httpcore API
        socket_options: Iterable[httpcore.SOCKET_OPTION] | None = None,
    ) -> AsyncNetworkStream:
        raise McpUrlRejectedError(UrlRejectionReason.SCHEME)

    async def sleep(self, seconds: float) -> None:
        await self._backend.sleep(seconds)


def build_pinned_client(
    validated: ValidatedMcpUrl,
    *,
    verify: ssl.SSLContext | bool = True,
    timeout: float = 30.0,
    headers: dict[str, str] | None = None,
) -> httpx.AsyncClient:
    """Client bound to ``validated.addresses``; redirects are not followed
    because the target of a redirect has not been checked."""
    backend = PinnedNetworkBackend(
        validated.host, validated.port, validated.addresses
    )
    transport = httpx.AsyncHTTPTransport(verify=verify)
    transport._pool = httpcore.AsyncConnectionPool(
        ssl_context=httpx.create_ssl_context(verify=verify),
        network_backend=backend,
    )
    return httpx.AsyncClient(
        transport=transport,
        timeout=timeout,
        headers=headers,
        follow_redirects=False,
    )
