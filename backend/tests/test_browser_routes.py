from uuid import uuid4

import httpx
import pytest

from app import browser


@pytest.fixture(autouse=True)
def memory_routes(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)


def test_cloud_run_stays_in_cloud_after_computer_is_enabled(monkeypatch):
    bot_id = uuid4()
    machine = None
    requests = []
    monkeypatch.setattr(browser, "_desktop_agent_machines", {})
    monkeypatch.setattr(browser, "_desktop_machine", lambda _bot: machine)
    monkeypatch.setattr(browser, "_resolve", lambda _bot: ("http://browser", {}))
    client_class = httpx.Client

    def respond(request):
        requests.append(request.url.path)
        return httpx.Response(200, json={"agent": {"name": "Bot"}})

    monkeypatch.setattr(browser.httpx, "Client", lambda **kw: client_class(
        transport=httpx.MockTransport(respond), **kw))
    monkeypatch.setattr(browser, "_rpc", lambda *_a, **_kw: pytest.fail("Rota mudou para desktop."))
    browser.agent_start(bot_id, "Bot", "Ler")
    machine = "pc"
    browser.agent_state(bot_id)
    browser.agent_snapshot(bot_id)
    browser.agent_act(bot_id, {"action": "click"}, "Clicar")
    browser.agent_finish(bot_id)
    assert len(requests) == 5
    assert browser._desktop_lifecycle_machine(bot_id) is None


def test_new_cloud_start_replaces_old_offline_desktop_route(monkeypatch):
    bot_id = uuid4()
    monkeypatch.setattr(browser, "_desktop_agent_machines", {})
    browser._remember_desktop_agent(bot_id, "old-pc")
    monkeypatch.setattr(browser, "_desktop_machine", lambda _bot: None)
    monkeypatch.setattr(browser, "_resolve", lambda _bot: ("http://browser", {}))
    client_class = httpx.Client
    monkeypatch.setattr(browser.httpx, "Client", lambda **kw: client_class(
        transport=httpx.MockTransport(lambda _r: httpx.Response(204)), **kw))
    browser.agent_start(bot_id, "Bot", "Ler")
    assert browser._desktop_lifecycle_machine(bot_id) == ""
    assert browser._agent_machine(bot_id) == ""


def test_disabling_desktop_blocks_actions_but_keeps_cleanup_on_original_pc(monkeypatch):
    bot_id = uuid4()
    monkeypatch.setattr(browser, "_desktop_agent_machines", {})
    browser._remember_desktop_agent(bot_id, "old-pc")
    monkeypatch.setattr(browser, "_desktop_machine", lambda _bot: None)
    with pytest.raises(browser.BrowserUnavailable):
        browser._agent_machine(bot_id)
    assert browser._agent_machine(bot_id, lifecycle=True) == "old-pc"
    monkeypatch.setattr(browser, "_agent", lambda *_a: (_ for _ in ()).throw(
        browser.BrowserUnavailable("offline")))
    browser.agent_finish(bot_id)
    assert browser._desktop_lifecycle_machine(bot_id) is None
