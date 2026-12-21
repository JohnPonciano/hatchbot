"""Perfis dos bots: não somem por trava velha e nunca saem do volume."""

import asyncio
import importlib
import sys
import time
from pathlib import Path
from uuid import uuid4

import pytest
from playwright.async_api import Error as PlaywrightError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


@pytest.fixture
def service(tmp_path, monkeypatch):
    monkeypatch.setenv("PROFILE_DIR", str(tmp_path))
    module = importlib.import_module("service")
    monkeypatch.setattr(module, "PROFILE_DIR", tmp_path)
    return module


def test_stale_locks_are_cleared_but_logins_stay(service):
    profile = service.profile_path(str(uuid4()))
    (profile / "Default").mkdir(parents=True)
    (profile / "Default" / "Cookies").write_text("login")
    (profile / "SingletonLock").symlink_to("outro-host-12345")
    (profile / "SingletonCookie").write_text("x")
    service.clear_stale_locks(profile)
    assert not (profile / "SingletonLock").is_symlink()
    assert not (profile / "SingletonCookie").exists()
    assert (profile / "Default" / "Cookies").read_text() == "login"


def test_profile_key_must_be_uuid(service):
    for bad in ("../outro", ".retired", ".trash", "a/b", ""):
        with pytest.raises(ValueError):
            service.profile_path(bad)


def test_discard_removes_only_that_bot(service, tmp_path):
    mine, other = str(uuid4()), str(uuid4())
    for key in (mine, other):
        (service.profile_path(key) / "Default").mkdir(parents=True)
    service.discard_profile(mine)
    assert not service.profile_path(mine).exists()
    assert service.profile_path(other).is_dir()
    assert not any((tmp_path / ".trash").iterdir())


def test_leftover_trash_is_never_reopened(service, tmp_path):
    (tmp_path / ".trash" / "meio-apagado").mkdir(parents=True)
    service.empty_trash()
    assert not any((tmp_path / ".trash").iterdir())


def test_only_web_addresses_open(service):
    for url in ("file:///profiles/x/Default/Cookies", "chrome://settings", "view-source:https://a.com",
                "http://localhost:8000", "https://api/x",
                # CF-01: esquema local sem "//" é rejeitado, nunca vira busca externa.
                "data:text/plain,QA-BOTS", "about:blank", "javascript:alert(1)",
                "blob:https://example.com/1", "mailto:a@b.com"):
        assert service.normalize_url(url) is None
    # Texto comum sem esquema vira busca; esquema javascript: é rejeitado acima.
    assert service.normalize_url("receita de bolo").startswith("https://www.google.com/search?q=")
    assert service.normalize_url("exemplo.com.br") == "https://exemplo.com.br"
    # "host:porta" não é esquema: porta permitida continua abrindo.
    assert service.normalize_url("example.com:443/x") == "https://example.com:443/x"


class FakePage:
    def __init__(self, *, dead=False, closed=False):
        self.url = "about:blank"
        self.dead = dead
        self.closed = closed

    def is_closed(self):
        return self.closed

    def on(self, *_args):
        return None

    async def bring_to_front(self):
        return None

    async def title(self):
        if self.dead:
            raise PlaywrightError("Target page, context or browser has been closed")
        return "ok"


class FakeCDP:
    def on(self, *_args):
        return None

    async def send(self, *_args):
        return {}

    async def detach(self):
        return None


class FakeContext:
    def __init__(self, page=None, *, fail_cdp=False):
        self.pages = [page or FakePage()]
        self.fail_cdp = fail_cdp
        self.closed = False

    def on(self, *_args):
        return None

    async def route(self, *_args):
        return None

    async def new_cdp_session(self, _page):
        if self.fail_cdp:
            raise PlaywrightError("browser has been closed")
        return FakeCDP()

    async def new_page(self):
        page = FakePage()
        self.pages.append(page)
        return page

    async def close(self):
        self.closed = True


def fake_playwright(service, *, context=None, fail_first=False):
    calls = {"n": 0}

    class FakeChromium:
        async def launch_persistent_context(self, *_args, **_kwargs):
            calls["n"] += 1
            if fail_first and calls["n"] == 1:
                raise service.PlaywrightError("profile em uso")
            return context or FakeContext()

    class FakePlaywright:
        chromium = FakeChromium()

    return FakePlaywright(), calls


def _prepare(service, monkeypatch, playwright):
    monkeypatch.setattr(service, "playwright", playwright)
    monkeypatch.setattr(service, "sessions", {})
    monkeypatch.setattr(service, "opening", asyncio.Lock())


def test_session_alive_probe(service):
    alive = service.Session("x", FakeContext(FakePage()))
    alive.page = alive.context.pages[0]
    dead = service.Session("x", FakeContext(FakePage(dead=True)))
    dead.page = dead.context.pages[0]
    closed = service.Session("x", FakeContext(FakePage(closed=True)))
    closed.page = closed.context.pages[0]
    no_page = service.Session("x", FakeContext())
    assert asyncio.run(service.session_alive(alive)) is True
    assert asyncio.run(service.session_alive(dead)) is False
    assert asyncio.run(service.session_alive(closed)) is False
    assert asyncio.run(service.session_alive(no_page)) is False


def test_dead_cached_session_is_replaced(service, monkeypatch):
    key = str(uuid4())
    dead_context = FakeContext(FakePage(dead=True))
    dead = service.Session(key, dead_context)
    dead.page = dead_context.pages[0]
    playwright, calls = fake_playwright(service)
    _prepare(service, monkeypatch, playwright)
    service.sessions[key] = dead
    session = asyncio.run(service.get_session(key))
    assert session is not dead
    assert dead_context.closed
    assert calls["n"] == 1
    assert service.sessions[key] is session


def test_launch_retries_once_after_failure(service, monkeypatch):
    key = str(uuid4())
    playwright, calls = fake_playwright(service, fail_first=True)
    _prepare(service, monkeypatch, playwright)
    session = asyncio.run(service.get_session(key))
    assert calls["n"] == 2
    assert service.sessions[key] is session


def _agent_session(service, *, paused=False, stale=True, watching=False):
    session = service.Session(str(uuid4()), FakeContext(FakePage()))
    session.page = session.context.pages[0]
    session.agent = {"name": "Bot", "goal": "x", "paused": paused, "stopped": False}
    session.last_used = time.monotonic() - (9999 if stale else 0)
    if watching:
        session.viewers.add(object())
    return session


def test_stale_agent_expires_but_paused_or_watched_does_not(service, monkeypatch):
    monkeypatch.setattr(service, "AGENT_STALE_SECONDS", 600)
    abandoned = _agent_session(service)
    assert asyncio.run(service.expire_stale_agent(abandoned)) is True
    assert abandoned.agent is None

    paused = _agent_session(service, paused=True)
    assert asyncio.run(service.expire_stale_agent(paused)) is False
    assert paused.agent is not None

    fresh = _agent_session(service, stale=False)
    assert asyncio.run(service.expire_stale_agent(fresh)) is False
    assert fresh.agent is not None

    watched = _agent_session(service, watching=True)
    assert asyncio.run(service.expire_stale_agent(watched)) is False
    assert watched.agent is not None


def test_failed_setup_closes_context_and_keeps_no_session(service, monkeypatch):
    key = str(uuid4())
    context = FakeContext(fail_cdp=True)
    playwright, _calls = fake_playwright(service, context=context)
    _prepare(service, monkeypatch, playwright)
    with pytest.raises(Exception):  # noqa: B017 - attach falhou no meio
        asyncio.run(service.get_session(key))
    assert context.closed
    assert key not in service.sessions
