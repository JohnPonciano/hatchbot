"""HTTPS egress for Chromium, with each connection pinned to a public IP."""

import asyncio
import ipaddress
import os
import socket
from contextlib import suppress
from urllib.parse import urlsplit

HEADER_LIMIT = 16 * 1024
IDLE_TIMEOUT = 120


def public_ip(value: str) -> bool:
    address = ipaddress.ip_address(value)
    if isinstance(address, ipaddress.IPv6Address):
        # Only native global unicast. Exclude tunnels and address translation prefixes.
        return (
            address in ipaddress.ip_network("2000::/3")
            and address.is_global and not address.is_multicast and address.sixtofour is None
        )
    return address.is_global and not address.is_multicast and not address.is_reserved


async def connect_public(target: str) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
    authority = urlsplit("//" + target)
    host = authority.hostname
    if (not host or authority.username is not None or authority.port != 443
            or authority.path or authority.query or authority.fragment):
        raise ValueError("Invalid HTTPS authority")
    loop = asyncio.get_running_loop()
    addresses = await loop.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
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


async def tunnel(client: asyncio.StreamReader, reply: asyncio.StreamWriter) -> None:
    remote = None
    relays = []
    try:
        headers = await asyncio.wait_for(client.readuntil(b"\r\n\r\n"), 10)
        method, target, version = headers.split(b"\r\n", 1)[0].decode("ascii").split()
        if method != "CONNECT" or version not in {"HTTP/1.0", "HTTP/1.1"}:
            raise ValueError("Only HTTPS is supported")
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
    async with await start(os.getenv("EGRESS_HOST", "0.0.0.0"), 9001) as server:
        await server.serve_forever()


if __name__ == "__main__":
    asyncio.run(main())
