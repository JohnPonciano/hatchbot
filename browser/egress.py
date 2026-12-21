"""HTTPS egress for Chromium, with each connection pinned to a public IP."""

import asyncio
import base64
import ipaddress
import os
import signal
import socket
from contextlib import suppress
from urllib.parse import unquote, urlsplit

HEADER_LIMIT = 16 * 1024
IDLE_TIMEOUT = 120


def _upstream() -> tuple[str, int, bytes] | None:
    """Proxy de saída opcional (residencial, ex.: BR): (host, porta, Proxy-Authorization).

    Sites com bot manager (Akamai etc.) negam IP de datacenter; com este proxy o
    túnel sai pelo endereço dele. Sem a variável, o comportamento é o direto.
    """
    raw = os.getenv("BROWSER_UPSTREAM_PROXY", "").strip()
    if not raw:
        return None
    parts = urlsplit(raw)
    host = (parts.hostname or "").lower()
    if parts.scheme != "http" or not host:
        return None
    auth = b""
    if parts.username:
        creds = f"{unquote(parts.username)}:{unquote(parts.password or '')}"
        auth = b"Proxy-Authorization: Basic " + base64.b64encode(creds.encode()) + b"\r\n"
    return host, parts.port or 8080, auth


UPSTREAM = _upstream()


def public_ip(value: str) -> bool:
    address = ipaddress.ip_address(value)
    if isinstance(address, ipaddress.IPv6Address):
        # Only native global unicast. Exclude tunnels and address translation prefixes.
        return (
            address in ipaddress.ip_network("2000::/3")
            and address.is_global and not address.is_multicast and address.sixtofour is None
        )
    return address.is_global and not address.is_multicast and not address.is_reserved


async def connect_public(target: str, port: int = 443) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
    authority = urlsplit("//" + target)
    host = authority.hostname
    if (not host or authority.username is not None or authority.port != port
            or authority.path or authority.query or authority.fragment):
        raise ValueError("Invalid HTTPS authority")
    loop = asyncio.get_running_loop()
    addresses = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    # Reject mixed private/public DNS answers. Never resolve the hostname again to connect.
    if not addresses or any(not public_ip(info[4][0]) for info in addresses):
        raise ValueError("Destination must resolve to public addresses")
    for family, kind, protocol, _, address in addresses:
        transport = socket.socket(family, kind, protocol)
        transport.setblocking(False)
        try:
            await asyncio.wait_for(loop.sock_connect(transport, address), 4)
            return await asyncio.open_connection(sock=transport)
        except (OSError, TimeoutError):
            transport.close()
        except BaseException:
            transport.close()
            raise
    raise OSError("No public address reachable")


async def pipe(source: asyncio.StreamReader, destination: asyncio.StreamWriter) -> None:
    while data := await asyncio.wait_for(source.read(65_536), IDLE_TIMEOUT):
        destination.write(data)
        await asyncio.wait_for(destination.drain(), IDLE_TIMEOUT)


async def _connect_upstream(target: str) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
    """Túnel via proxy de saída: CONNECT no upstream (com auth) e CONNECT do destino nele."""
    assert UPSTREAM is not None
    host, port, auth = UPSTREAM
    reader, remote = await asyncio.wait_for(connect_public(f"{host}:{port}", port), 12)
    try:
        remote.write(
            f"CONNECT {target} HTTP/1.1\r\nHost: {target}\r\n".encode() + auth
            + b"Connection: close\r\n\r\n")
        await remote.drain()
        headers = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 12)
        if b" 200" not in headers.split(b"\r\n", 1)[0]:
            raise OSError("upstream recusou o túnel")
    except BaseException:
        remote.close()
        raise
    return reader, remote


async def tunnel(client: asyncio.StreamReader, reply: asyncio.StreamWriter) -> None:
    remote = None
    relays = []
    try:
        headers = await asyncio.wait_for(client.readuntil(b"\r\n\r\n"), 10)
        method, target, version = headers.split(b"\r\n", 1)[0].decode("ascii").split()
        if method != "CONNECT" or version not in {"HTTP/1.0", "HTTP/1.1"}:
            raise ValueError("Only HTTPS is supported")
        if UPSTREAM is not None:
            incoming, remote = await _connect_upstream(target)
        else:
            incoming, remote = await asyncio.wait_for(connect_public(target), 12)
        reply.write(b"HTTP/1.1 200 Connection Established\r\n\r\n")
        await reply.drain()
        relays = [
            asyncio.create_task(pipe(client, remote)),
            asyncio.create_task(pipe(incoming, reply)),
        ]
        await asyncio.wait(relays, return_when=asyncio.FIRST_COMPLETED)
    except (OSError, ValueError, TimeoutError, asyncio.IncompleteReadError, asyncio.LimitOverrunError):
        if remote is None:
            with suppress(OSError):
                reply.write(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
                await reply.drain()
    finally:
        for relay in relays:
            relay.cancel()
        if relays:
            await asyncio.gather(*relays, return_exceptions=True)
        if remote:
            remote.close()
        reply.close()
        with suppress(OSError):
            await reply.wait_closed()


async def start(host: str, port: int) -> asyncio.AbstractServer:
    return await asyncio.start_server(tunnel, host, port, limit=HEADER_LIMIT)


async def main() -> None:
    # PID 1 no container: sem tratador, o Linux ignora o SIGTERM e o deploy espera o Docker matar.
    # Sai na hora: o proxy não guarda estado, e fechar o servidor esperaria cada túnel terminar.
    asyncio.get_running_loop().add_signal_handler(signal.SIGTERM, os._exit, 0)
    async with await start(os.getenv("EGRESS_HOST", "0.0.0.0"), 9001) as server:
        await server.serve_forever()


if __name__ == "__main__":
    asyncio.run(main())
