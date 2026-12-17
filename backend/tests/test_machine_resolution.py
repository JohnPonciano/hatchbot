"""Resolução da máquina do bot: supervisor sob demanda ou serviço único legado."""

from uuid import uuid4

import httpx

from app import browser

BOT = uuid4()


def test_machine_token_is_stable_and_per_bot(monkeypatch):
    monkeypatch.setenv("BROWSER_TOKEN", "mestre")
    assert browser.machine_token(BOT) == browser.machine_token(BOT)
    assert browser.machine_token(BOT) != browser.machine_token(uuid4())
    monster = browser.machine_token(BOT)
    monkeypatch.setenv("BROWSER_TOKEN", "outro-mestre")
    assert browser.machine_token(BOT) != monster


def test_resolve_falls_back_to_single_service_without_supervisor(monkeypatch):
    monkeypatch.delenv("BROWSER_SUPERVISOR_URL", raising=False)
    monkeypatch.setenv("BROWSER_TOKEN", "tok")
    monkeypatch.setenv("BROWSER_URL", "http://browser:9000")
    url, headers = browser._resolve(BOT)
    assert url == "http://browser:9000"
    assert headers == {"X-Browser-Token": "tok"}


def test_resolve_asks_supervisor_once_and_caches(monkeypatch):
    monkeypatch.setenv("BROWSER_SUPERVISOR_URL", "http://supervisor:9100")
    monkeypatch.setenv("BROWSER_TOKEN", "mestre")
    browser._machine_cache.clear()
    calls = []

    def handler(request):
        calls.append((str(request.url), request.headers.get("x-supervisor-token")))
        return httpx.Response(200, json={"url": "http://ai-abc:9000", "running": True})

    real_client = httpx.Client
    monkeypatch.setattr(
        browser.httpx, "Client",
        lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs))
    url, headers = browser._resolve(BOT)
    assert url == "http://ai-abc:9000"
    assert headers == {"X-Browser-Token": browser.machine_token(BOT)}
    assert calls == [(f"http://supervisor:9100/machines/{BOT}/ensure", "mestre")]

    again_url, _ = browser._resolve(BOT)
    assert again_url == url
    assert len(calls) == 1  # cache de 10s: não pergunta de novo a cada passo


def test_resolve_falls_back_to_single_service_when_supervisor_is_down(monkeypatch):
    monkeypatch.setenv("BROWSER_SUPERVISOR_URL", "http://supervisor:9100")
    monkeypatch.setenv("BROWSER_TOKEN", "mestre")
    monkeypatch.setenv("BROWSER_URL", "http://browser:9000")
    browser._machine_cache.clear()
    browser._supervisor_down_until = 0.0
    calls = []

    def handler(request):
        calls.append(str(request.url))
        return httpx.Response(503, json={})

    real_client = httpx.Client
    monkeypatch.setattr(
        browser.httpx, "Client",
        lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs))
    url, headers = browser._resolve(BOT)
    assert url == "http://browser:9000"
    assert headers == {"X-Browser-Token": "mestre"}
    # Janela de 30s sem martelar o supervisor que caiu.
    again_url, _ = browser._resolve(BOT)
    assert again_url == url
    assert len(calls) == 1
