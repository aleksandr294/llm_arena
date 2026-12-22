import asyncio
import ssl
import subprocess
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest

from components.third_party.mcp.exceptions import McpUrlRejectedError
from components.third_party.mcp.pinned_transport import build_pinned_client
from components.third_party.mcp.url_guard import validate_mcp_url

HOST = "mcp.test"
RESPONSE = (
    b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\nok"
)


def make_cert(directory: Path, name: str) -> tuple[Path, Path]:
    cert, key = directory / f"{name}.pem", directory / f"{name}.key"
    subprocess.run(
        [
            "openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
            "-keyout", str(key), "-out", str(cert), "-days", "1",
            "-subj", f"/CN={name}", "-addext", f"subjectAltName=DNS:{name}",
        ],
        check=True,
        capture_output=True,
    )  # fmt: skip
    return cert, key


class Server:
    def __init__(self) -> None:
        self.requests: list[bytes] = []
        self.port = 0


async def start(
    tls: ssl.SSLContext | None,
) -> tuple[asyncio.Server, Server]:
    state = Server()

    async def handle(
        reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        state.requests.append(await reader.readuntil(b"\r\n\r\n"))
        writer.write(RESPONSE)
        await writer.drain()
        writer.close()

    server = await asyncio.start_server(handle, "127.0.0.1", 0, ssl=tls)
    state.port = server.sockets[0].getsockname()[1]
    return server, state


@pytest.fixture
async def plain() -> AsyncIterator[Server]:
    server, state = await start(None)
    yield state
    server.close()
    await server.wait_closed()


async def test_connects_to_validated_ip_after_dns_flips(plain: Server) -> None:
    answers = [["127.0.0.1"]]

    async def resolver(host: str, port: int) -> list[str]:
        return answers[-1]

    url = f"http://{HOST}:{plain.port}/mcp"
    validated = await validate_mcp_url(
        url, dev_http_hosts=[HOST], resolver=resolver
    )
    # DNS now points at the metadata service; the client must not notice.
    answers.append(["169.254.169.254"])
    async with build_pinned_client(validated) as client:
        response = await client.get(url)
    assert response.text == "ok"
    assert plain.requests[0].lower().count(f"host: {HOST}".encode()) == 1


async def test_redirect_and_other_hosts_are_not_followed(
    plain: Server,
) -> None:
    async def resolver(host: str, port: int) -> list[str]:
        return ["127.0.0.1"]

    url = f"http://{HOST}:{plain.port}/"
    validated = await validate_mcp_url(
        url, dev_http_hosts=[HOST], resolver=resolver
    )
    async with build_pinned_client(validated) as client:
        with pytest.raises(McpUrlRejectedError):
            await client.get(f"http://other.test:{plain.port}/")
        with pytest.raises(McpUrlRejectedError):
            await client.get(f"http://{HOST}:{plain.port + 1}/")
    assert plain.requests == []


async def test_tls_is_verified_against_hostname_not_ip(
    tmp_path: Path,
) -> None:
    good_cert, good_key = make_cert(tmp_path, HOST)
    bad_cert, bad_key = make_cert(tmp_path, "evil.test")

    async def resolver(host: str, port: int) -> list[str]:
        return ["127.0.0.1"]

    for cert, key, ok in [
        (good_cert, good_key, True),
        (bad_cert, bad_key, False),
    ]:
        server_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        server_ctx.load_cert_chain(cert, key)
        server, state = await start(server_ctx)
        try:
            url = f"https://{HOST}:{state.port}/"
            validated = await validate_mcp_url(
                url, dev_http_hosts=[HOST], resolver=resolver
            )
            client_ctx = ssl.create_default_context(cafile=str(cert))
            async with build_pinned_client(
                validated, verify=client_ctx
            ) as client:
                if ok:
                    assert (await client.get(url)).text == "ok"
                else:
                    with pytest.raises(httpx.ConnectError):
                        await client.get(url)
        finally:
            server.close()
            await server.wait_closed()
