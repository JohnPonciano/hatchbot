"""Proxy de saída encadeado: o túnel passa pelo upstream (residencial) quando configurado."""

import asyncio
import base64
import importlib
import os
import signal
import socket
import subprocess
import sys
import time

import egress


def _reload(monkeypatch, upstream: str):
    monkeypatch.setenv("BROWSER_UPSTREAM_PROXY", upstream)
    module = importlib.reload(egress)
    monkeypatch.setattr(module, "public_ip", lambda _value: True)
    return module


def test_upstream_parsing(monkeypatch):
    module = _reload(monkeypatch, "http://user:p%40ss@proxy.example.com:3128")
    expected = b"Proxy-Authorization: Basic " + base64.b64encode(b"user:p@ss") + b"\r\n"
    assert module.UPSTREAM == ("proxy.example.com", 3128, expected)
    assert _reload(monkeypatch, "https://proxy.example.com:8080").UPSTREAM is None
    assert _reload(monkeypatch, "").UPSTREAM is None


async def _echo(reader, writer):
    try:
        while (data := await reader.read(65536)):
            writer.write(data)
            await writer.drain()
    except (OSError, asyncio.IncompleteReadError):
        pass
    finally:
        writer.close()


async def _upstream(reader, writer):
    headers = await reader.readuntil(b"\r\n\r\n")
    assert headers.startswith(b"CONNECT destino.example.com:443"), headers
    assert b"Proxy-Authorization: Basic " in headers
    writer.write(b"HTTP/1.1 200 Connection Established\r\n\r\n")
    await writer.drain()
    echo_reader, echo_writer = await asyncio.open_connection("127.0.0.1", _echo.port)
    relays = [
        asyncio.create_task(egress.pipe(reader, echo_writer)),
        asyncio.create_task(egress.pipe(echo_reader, writer)),
    ]
    await asyncio.wait(relays, return_when=asyncio.FIRST_COMPLETED)
    for relay in relays:
        relay.cancel()
    echo_writer.close()
    writer.close()


_echo.port = 0


def test_tunnel_chains_through_upstream(monkeypatch):
    def free_port() -> int:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            return int(sock.getsockname()[1])

    async def scenario():
        _echo.port = free_port()
        echo_server = await asyncio.start_server(_echo, "127.0.0.1", _echo.port)
        upstream_port = free_port()
        upstream_server = await asyncio.start_server(_upstream, "127.0.0.1", upstream_port)

        module = _reload(monkeypatch, f"http://user:pass@127.0.0.1:{upstream_port}")
        port = free_port()
        server = await module.start("127.0.0.1", port)
        try:
            reader, writer = await asyncio.open_connection("127.0.0.1", port)
            writer.write(b"CONNECT destino.example.com:443 HTTP/1.1\r\nHost: destino.example.com:443\r\n\r\n")
            await writer.drain()
            headers = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 5)
            assert b"200" in headers.split(b"\r\n", 1)[0]
            writer.write(b"ping-pelo-tunel")
            await writer.drain()
            data = await asyncio.wait_for(reader.readexactly(15), 5)
            assert data == b"ping-pelo-tunel"
            writer.close()
        finally:
            server.close()
            upstream_server.close()
            echo_server.close()

    if os.name == "nt":  # Proactor quebra start_server; seletor funciona nos dois.
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(scenario())


def test_sigterm_stops_the_proxy_with_a_client_connected():
    # No deploy o Docker manda SIGTERM; o código 0 prova que o tratador rodou.
    proc = subprocess.Popen(
        [sys.executable, egress.__file__], env={**os.environ, "EGRESS_HOST": "127.0.0.1"})
    client = None
    try:
        limit = time.monotonic() + 15
        while client is None and proc.poll() is None and time.monotonic() < limit:
            try:
                client = socket.create_connection(("127.0.0.1", 9001), 1)
            except OSError:
                time.sleep(0.1)
        assert client is not None, "O proxy não abriu a porta."
        proc.send_signal(signal.SIGTERM)
        assert proc.wait(timeout=5) == 0
    finally:
        if client is not None:
            client.close()
        proc.kill()
        proc.wait()
