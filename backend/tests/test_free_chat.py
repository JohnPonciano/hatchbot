"""Conversa livre: texto sem teto, ferramentas com confirmação e streaming."""

import json

from app.free_chat import TextDelta, ToolUse
from app.providers import ProviderError
from tests.test_flow import (
    CHECK,
    client,
    create_team_bot,
    login,
    pytestmark,  # noqa: F401
    send,
)


class FakeModel:
    label = "fake"

    def __init__(self, rounds):
        self.rounds = list(rounds)
        self.received = []

    def stream(self, messages, tools):
        self.received.append({"messages": messages, "tools": tools})
        if not self.rounds:
            raise AssertionError("O modelo foi chamado mais vezes do que o esperado.")
        yield from self.rounds.pop(0)


def use_model(monkeypatch, model):
    monkeypatch.setattr("app.api.configured_chat_model", lambda: model)
    return model


def test_free_text_is_persisted_without_cap(database, monkeypatch):
    long_text = "palavra " * 500  # bem acima do teto antigo de 1200 caracteres
    model = use_model(monkeypatch, FakeModel([[TextDelta("Olá! "), TextDelta(long_text)]]))
    with client() as browser:
        login(browser)
        message = send(browser, "oi")
        assert message["content"] == "Olá! " + long_text
        assert message["kind"] == "text"
        assert message["bot_name"] == "Zaizai"
    system = model.received[0]["messages"][0]
    assert system["role"] == "system" and "Zaizai" in system["content"]
    assert model.received[0]["messages"][-1] == {"role": "user", "content": "oi"}
    assert any(tool["function"]["name"] == "suggest_bot" for tool in model.received[0]["tools"])


def test_check_tool_posts_card_and_feeds_model(database, monkeypatch):
    model = use_model(
        monkeypatch,
        FakeModel(
            [
                [ToolUse("c1", "check_missing_leads", "{}")],
                [TextDelta("Achei 2 leads fora do CRM. Quer acompanhar?")],
            ]
        ),
    )
    with client() as browser:
        login(browser)
        response = browser.post("/api/chat", json={"content": CHECK})
        assert response.status_code == 204, response.text
        messages = browser.get("/api/chat").json()
        card = next(m for m in messages if m["kind"] == "result")
        assert "FORM-102" in card["content"]
        assert card["payload"]["action"] == "check_missing_leads"
        assert messages[-1]["content"] == "Achei 2 leads fora do CRM. Quer acompanhar?"
    with database() as conn:
        assert conn.execute("SELECT count(*) AS n FROM tool_results").fetchone()["n"] == 1
    second_call = model.received[1]["messages"]
    assert second_call[-2]["role"] == "assistant" and second_call[-2]["tool_calls"]
    assert second_call[-1]["role"] == "tool" and "FORM-102" in second_call[-1]["content"]


def test_proposal_requires_confirmation(database, monkeypatch):
    use_model(
        monkeypatch,
        FakeModel(
            [
                [ToolUse("c1", "propose_recheck", '{"delay_minutes":2}')],
                [TextDelta("Proposta pronta. Confirme pelo botão para salvar a tarefa.")],
            ]
        ),
    )
    with client() as browser:
        login(browser)
        response = browser.post(
            "/api/chat", json={"content": "Me avisa em dois minutos se ainda tem lead faltando."}
        )
        assert response.status_code == 204, response.text
        messages = browser.get("/api/chat").json()
        proposal = next(m for m in messages if m["proposal_id"])
        assert proposal["task_id"] is None
        assert browser.get("/api/tasks").json() == []
        confirmed = browser.post(f"/api/proposals/{proposal['proposal_id']}/confirm")
        assert confirmed.status_code == 200, confirmed.text
        assert browser.get("/api/tasks").json()[0]["status"] == "pending"


def test_invalid_delay_is_reported_to_model(database, monkeypatch):
    model = use_model(
        monkeypatch,
        FakeModel(
            [
                [ToolUse("c1", "propose_recheck", '{"delay_minutes":99999}')],
                [TextDelta("Me diga um prazo entre 1 e 1440 minutos.")],
            ]
        ),
    )
    with client() as browser:
        login(browser)
        send(browser, "Me avisa em dois minutos se ainda tem lead faltando.")
        assert browser.get("/api/tasks").json() == []
    assert "Erro" in model.received[1]["messages"][-1]["content"]


def test_team_order_and_shared_context(database, monkeypatch):
    model = use_model(
        monkeypatch,
        FakeModel(
            [
                [TextDelta("Achei 2 pendências nos formulários.")],
                [TextDelta("Complementando: as origens são campanha e demonstração.")],
            ]
        ),
    )
    with client() as browser:
        login(browser)
        researcher = create_team_bot(browser, "Radar")
        analyst = create_team_bot(browser, "Lupa", "analysis")
        response = browser.post(
            "/api/chat",
            json={"content": CHECK, "bot_ids": [researcher["id"], analyst["id"]]},
        )
        assert response.status_code == 204, response.text
        messages = browser.get("/api/chat").json()
        assert [m["bot_name"] for m in messages] == [None, "Radar", "Lupa"]
    second_call = model.received[1]["messages"]
    assert any(
        m["role"] == "assistant" and m["content"].startswith("[Radar]:") for m in second_call
    )
    assert "Lupa" in second_call[0]["content"]


def test_suggest_bot_only_for_primary(database, monkeypatch):
    suggestion = {
        "name": "Radar de CRM",
        "instructions": "Compare os formulários com o CRM.",
        "reason": "As checagens recorrentes podem ficar com um especialista.",
        "focus": "research",
    }
    use_model(
        monkeypatch,
        FakeModel(
            [
                [ToolUse("c1", "suggest_bot", json.dumps(suggestion))],
                [TextDelta("Sugeri um especialista para você revisar.")],
            ]
        ),
    )
    with client() as browser:
        login(browser)
        send(browser, "Preciso de um bot para acompanhar os leads do CRM.")
        messages = browser.get("/api/chat").json()
        card = next(m for m in messages if m["kind"] == "bot_suggestion")
        assert card["payload"]["name"] == "Radar de CRM"


def test_deltas_are_notified(database, monkeypatch):
    use_model(monkeypatch, FakeModel([[TextDelta("Olá! "), TextDelta("Tudo bem?")]]))
    with client() as browser:
        login(browser)
        with database() as listener:
            listener.autocommit = True
            listener.execute("LISTEN dot_events")
            assert browser.post("/api/chat", json={"content": "oi"}).status_code == 204
            events = [
                json.loads(note.payload) for note in listener.notifies(timeout=2, stop_after=8)
            ]
    deltas = [event["text"] for event in events if event["type"] == "delta"]
    assert deltas == ["Olá! ", "Tudo bem?"]
    assert all(event["bot_id"] is None for event in events if event["type"] == "delta")
    assert [event["busy"] for event in events if event["type"] == "busy"] == [True, False]


def test_provider_error_is_visible(database, monkeypatch):
    class Broken:
        label = "fake"

        def stream(self, messages, tools):
            raise ProviderError("O provedor de IA retornou HTTP 401. Confira a chave da API.")
            yield  # pragma: no cover

    use_model(monkeypatch, Broken())
    with client() as browser:
        login(browser)
        response = browser.post("/api/chat", json={"content": "oi"})
        assert response.status_code == 502
        assert "HTTP 401" in browser.get("/api/chat").json()[-1]["content"]


def test_mock_mode_keeps_legacy_contract(database):
    with client() as browser:
        login(browser)
        message = send(browser, CHECK)
        assert "FORM-102" in message["content"]
        assert message["kind"] == "result"


def test_web_search_and_read_page_feed_the_model(database, monkeypatch):
    monkeypatch.setattr(
        "app.web_tools.web_search",
        lambda query: [{"title": "Notícia do dia", "url": "https://example.com/noticia", "snippet": "Resumo"}],
    )
    monkeypatch.setattr(
        "app.web_tools.read_page",
        lambda url: {"title": "Notícia do dia", "url": url, "text": "Conteúdo completo da notícia."},
    )
    model = use_model(
        monkeypatch,
        FakeModel(
            [
                [ToolUse("c1", "web_search", '{"query":"notícias brasil hoje"}')],
                [ToolUse("c2", "read_page", '{"url":"https://example.com/noticia"}')],
                [TextDelta("Aqui está o resumo das notícias de hoje.")],
            ]
        ),
    )
    with client() as browser:
        login(browser)
        message = send(browser, "Faça um resumo das notícias de hoje.")
        assert message["content"] == "Aqui está o resumo das notícias de hoje."
    assert "Notícia do dia" in model.received[1]["messages"][-1]["content"]
    assert "Conteúdo completo da notícia." in model.received[2]["messages"][-1]["content"]


def test_browser_tools_try_whatsapp_and_deliver_in_chat(database, monkeypatch):
    calls = []

    def fake_navigate(key, url):
        calls.append((key, url))
        return {"url": url, "title": "WhatsApp"}

    monkeypatch.setattr("app.browser.navigate", fake_navigate)
    monkeypatch.setattr(
        "app.browser.read_page",
        lambda key: {
            "url": "https://web.whatsapp.com/",
            "title": "WhatsApp",
            "text": "Mantenha seu celular conectado. Escaneie o QR code para entrar.",
        },
    )
    use_model(
        monkeypatch,
        FakeModel(
            [
                [ToolUse("c1", "open_browser", '{"url":"https://web.whatsapp.com/"}')],
                [ToolUse("c2", "read_browser", "{}")],
                [TextDelta("Não consegui logar no WhatsApp, então segue o resumo aqui no chat.")],
            ]
        ),
    )
    with client() as browser:
        login(browser)
        me = browser.get("/api/me").json()
        message = send(browser, "Resume as notícias e manda no meu grupo do WhatsApp.")
        assert message["content"] == "Não consegui logar no WhatsApp, então segue o resumo aqui no chat."
        messages = browser.get("/api/chat").json()
        assert any(m["kind"] == "status" and "web.whatsapp.com" in m["content"] for m in messages)
    assert calls == [("user-" + me["id"], "https://web.whatsapp.com/")]


def test_bot_chat_uses_the_bot_browser(database, monkeypatch):
    calls = []

    def fake_navigate(key, url):
        calls.append(key)
        return {"url": url, "title": ""}

    monkeypatch.setattr("app.browser.navigate", fake_navigate)
    monkeypatch.setattr(
        "app.browser.read_page",
        lambda key: {"url": "https://example.com/", "title": "", "text": "Página"},
    )
    use_model(
        monkeypatch,
        FakeModel(
            [
                [ToolUse("c1", "open_browser", '{"url":"https://example.com/"}')],
                [ToolUse("c2", "read_browser", "{}")],
                [TextDelta("Pronto, conferi a página.")],
            ]
        ),
    )
    with client() as browser:
        login(browser)
        bot = create_team_bot(browser, "Radar")
        response = browser.post(
            "/api/chat", json={"content": "Abre o site pra mim.", "bot_id": bot["id"]}
        )
        assert response.status_code == 204, response.text
    assert calls == [bot["id"]]
