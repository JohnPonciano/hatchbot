"""Pedir acesso no chat: um toque libera, e a tarefa continua de onde parou."""

from uuid import UUID, uuid4

import pytest

from app import access, google_plugins, jobs
from app.providers import Click, Element, Finish, MockProvider, PageSnapshot, Reply, TypeText, UseTool
from tests.test_agent import FakeBrowser, new_bot
from tests.test_flow import client, database, login  # noqa: F401
from tests.test_flow import pytestmark  # noqa: F401

ASK = "Resuma meus e-mails de hoje"


def cards(browser, bot_id, action):
    return [m for m in browser.get("/api/chat", params={"bot_id": bot_id}).json()
            if (m["payload"] or {}).get("action") == action]


def decide(browser, card, decision="approve", scope="once"):
    return browser.post(f"/api/approvals/{card['approval_id']}/decide", json={"decision": decision, "scope": scope})


def drain(database):  # noqa: F811
    with database() as conn:
        while jobs.process_one(conn):
            pass


def owner_of(browser):
    me = browser.get("/api/me").json()
    return UUID(me["company_id"]), UUID(me["id"])


def connect_google(conn, company, user):
    conn.execute(
        """INSERT INTO google_connections (company_id, user_id, email, access_token, refresh_token,
               expires_at, scopes) VALUES (%s, %s, 'pessoa@example.test', 'a', 'r',
               clock_timestamp() + interval '1 hour', %s)""",
        (company, user, " ".join(google_plugins.SCOPES)),
    )


@pytest.fixture
def google(monkeypatch):
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "client")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "secret")
    monkeypatch.setenv("GOOGLE_REDIRECT_URI", "https://example.org/api/plugins/google/callback")


@pytest.fixture
def asks_gmail(monkeypatch, google):
    """Bot que pede o Gmail quando falta e responde quando ele foi liberado."""
    seen = []

    def decide_(self, context):
        if context.bot is None:
            return Reply(text="Oi")
        seen.append(context)
        if any(result.tool == access.TOOL and not result.error for result in context.tool_results):
            return Reply(text=f"Pronto: {context.message}")
        return UseTool(server=access.SERVER, tool=access.TOOL,
                       arguments={"service": "gmail", "why": "Para ler seus e-mails"})

    monkeypatch.setattr(MockProvider, "decide", decide_)
    return seen


def ask(browser, bot_id, content=ASK, **extra):
    sent = browser.post("/api/chat", json={"content": content, "bot_id": bot_id, **extra})
    assert sent.status_code == 204, sent.text


def test_connected_account_is_allowed_with_one_tap_and_the_turn_continues(database, asks_gmail):  # noqa: F811
    ana = login(client())
    bot_id, other = new_bot(ana), new_bot(ana, "Outro")
    company, user = owner_of(ana)
    with database() as conn:
        connect_google(conn, company, user)
    ask(ana, bot_id)
    [card] = cards(ana, bot_id, "access_request")
    assert card["payload"]["service_name"] == "Gmail" and card["payload"]["status"] == "review"
    assert "resume" not in card["payload"]
    offered = next(spec for spec in asks_gmail[0].tools if spec.name == access.TOOL)
    assert "gmail" in offered.input_schema["properties"]["service"]["enum"]

    assert decide(ana, card).json()["status"] == "approved"
    drain(database)
    last = ana.get("/api/chat", params={"bot_id": bot_id}).json()[-1]
    assert last["content"] == f"Pronto: {ASK}" and last["bot_name"] == "Lia"
    with database() as conn:
        granted = google_plugins.status(conn, company, user)["bot_products"]
        assert "gmail" in granted[bot_id] and other not in granted
        assert conn.execute("SELECT external_autonomy FROM bots WHERE id = %s", (bot_id,)
                            ).fetchone()["external_autonomy"] is False
    # Um segundo toque não repete a tarefa.
    assert decide(ana, card).json()["status"] == "approved"
    with database() as conn:
        assert not jobs.process_one(conn)


def test_missing_login_goes_to_google_and_continues_on_return(
    database, asks_gmail, monkeypatch,  # noqa: F811
):
    ana = login(client())
    bot_id = new_bot(ana)
    company, user = owner_of(ana)
    ask(ana, bot_id)
    [card] = cards(ana, bot_id, "access_request")
    assert decide(ana, card).json() == {"id": card["approval_id"], "status": "pending", "connect": "gmail"}
    assert cards(ana, bot_id, "access_request")[0]["payload"]["status"] == "review"
    started = ana.post("/api/plugins/google/connect",
                       json={"product": "gmail", "approval_id": card["approval_id"]})
    assert started.status_code == 200, started.text
    with database() as conn:
        assert str(conn.execute("SELECT approval_id FROM google_oauth_states").fetchone()["approval_id"]
                   ) == card["approval_id"]

    def finish(conn, company_id, user_id, state, code):
        connect_google(conn, company_id, user_id)
        conn.commit()
        return UUID(card["approval_id"])

    monkeypatch.setattr(google_plugins, "finish", finish)
    back = ana.get("/api/plugins/google/callback", params={"state": "s", "code": "c"}, follow_redirects=False)
    assert back.headers["location"] == f"/?bot={bot_id}"
    drain(database)
    assert ana.get("/api/chat", params={"bot_id": bot_id}).json()[-1]["content"] == f"Pronto: {ASK}"


def test_another_person_cannot_use_the_card(database, asks_gmail):  # noqa: F811
    ana = login(client())
    bot_id = new_bot(ana)
    ask(ana, bot_id)
    [card] = cards(ana, bot_id, "access_request")
    bruno = login(client(), "bruno@demo.local")
    assert decide(bruno, card).status_code == 404
    # O login de outra pessoa não fica preso ao cartão, nem o continua.
    assert bruno.post("/api/plugins/google/connect", json={"approval_id": card["approval_id"]}).status_code == 200
    from app.integrations import IntegrationOwner
    with database() as conn:
        assert conn.execute("SELECT approval_id FROM google_oauth_states").fetchone()["approval_id"] is None
        company, user = owner_of(bruno)
        connect_google(conn, company, user)
        assert access.connected(conn, IntegrationOwner(company, user), UUID(card["approval_id"])) is None
    assert cards(ana, bot_id, "access_request")[0]["payload"]["status"] == "review"


def test_refusal_and_clearing_do_not_continue_or_keep_the_turn(database, asks_gmail):  # noqa: F811
    ana = login(client())
    bot_id = new_bot(ana)
    ask(ana, bot_id)
    assert decide(ana, cards(ana, bot_id, "access_request")[0], "reject").json()["status"] == "rejected"
    assert "sem o Gmail" in ana.get("/api/chat", params={"bot_id": bot_id}).json()[-1]["content"]
    ask(ana, bot_id, "De novo")
    assert ana.post("/api/chat/clear", json={"bot_id": bot_id}).status_code == 200
    with database() as conn:
        assert not conn.execute("SELECT 1 FROM agent_jobs WHERE state <> 'finished'").fetchone()
        rows = conn.execute("SELECT status, payload FROM approvals").fetchall()
    assert [row["status"] for row in rows] == ["rejected", "rejected"]
    assert not any("resume" in row["payload"] for row in rows)


def test_mcp_server_is_linked_to_this_bot_only(database, monkeypatch):  # noqa: F811
    from app.integrations import IntegrationOwner

    ana = login(client())
    bot_id, other = new_bot(ana), new_bot(ana, "Outro")
    company, user = owner_of(ana)
    owner = IntegrationOwner(company, user)

    def servers(conn, bot):
        return {key: name for key, name in access.missing(conn, owner, UUID(bot)).items()
                if not key.startswith("app:")}

    with database() as conn:
        # Sem nada conectado, o bot já pode oferecer o catálogo; o que exige cadastro prévio fica de fora.
        offered = access.missing(conn, owner, UUID(bot_id))
        assert offered["app:notion"] == "Notion" and "app:slack" not in offered and "app:github" not in offered
        server = conn.execute(
            """INSERT INTO mcp_servers (company_id, user_id, name, url, tools)
               VALUES (%s, %s, 'Loja', 'https://loja.example/mcp', '[]') RETURNING id""", (company, user),
        ).fetchone()["id"]
        assert servers(conn, bot_id) == {f"mcp:{server}": "Loja"}
        with conn.transaction():
            access._link(conn, owner, UUID(bot_id), f"mcp:{server}")
        assert servers(conn, bot_id) == {}
        assert servers(conn, other) == {f"mcp:{server}": "Loja"}
        with pytest.raises(access.AccessError):
            access._link(conn, IntegrationOwner(uuid4(), uuid4()), UUID(bot_id), f"mcp:{server}")


class Shop(FakeBrowser):
    """Loja com um campo de recado; o botão de pagar aparece depois dele."""

    def snapshot(self, bot_id):
        elements = [{"index": 1, "tag": "textarea", "kind": "textbox", "label": "Recado"}]
        if any("Escrevendo" in act for act in self.acts):
            elements.append({"index": 2, "tag": "button", "kind": "button", "label": "Pagar agora"})
        return {"url": self.url, "title": "Loja", "text": "Carrinho", "elements": elements}


@pytest.fixture
def shop(monkeypatch):
    fake = Shop()
    fake.install(monkeypatch)
    fake.url = "https://loja.example/"

    def step(self, context):
        done = " ".join(context.done_steps)
        if "Escrevendo" not in done:
            return TypeText(do="type", index=1, text="Deixe na portaria", submit=True)
        if "Pagar" not in done:
            return Click(do="click", index=2)
        return Finish(do="done", summary="Pedido feito.")

    monkeypatch.setattr(MockProvider, "browse_step", step)
    return fake


def last_card(browser, bot_id):
    return cards(browser, bot_id, "browse_permission")[-1]


def test_browser_waits_in_chat_resumes_and_confirms_payment(database, shop):  # noqa: F811
    ana = login(client())
    bot_id = new_bot(ana)
    ask(ana, bot_id, "Veja as conversas novas", plugins=["whatsapp"], agent=True)
    drain(database)
    card = last_card(ana, bot_id)
    assert card["payload"]["need"] == "permission" and card["payload"]["draft"] == "Deixe na portaria"
    before = list(shop.acts)
    assert decide(ana, card).json()["status"] == "approved"
    drain(database)
    # Fez o que esperava, sem recarregar a página, e parou no pagamento.
    assert len(shop.acts) == len(before) + 1 and "Abrindo" not in shop.acts[-1]
    card = last_card(ana, bot_id)
    assert card["payload"]["need"] == "confirm" and "Pagar agora" in card["payload"]["step"]
    # Pedir "sempre" numa ação sem volta não liga a autonomia.
    assert decide(ana, card, scope="bot").json()["status"] == "approved"
    drain(database)
    assert "Pagar" in shop.acts[-1]
    messages = ana.get("/api/chat", params={"bot_id": bot_id}).json()
    assert "Pedido feito" in messages[-1]["content"]
    with database() as conn:
        assert conn.execute("SELECT count(*) AS n FROM workspace_audit WHERE action = 'bot.action_allowed'"
                            ).fetchone()["n"] == 2
        assert conn.execute("SELECT external_autonomy FROM bots WHERE id = %s", (bot_id,)
                            ).fetchone()["external_autonomy"] is False


def test_always_turns_on_autonomy_and_is_audited(database, shop):  # noqa: F811
    ana = login(client())
    bot_id = new_bot(ana)
    ask(ana, bot_id, "Veja as conversas novas", plugins=["whatsapp"], agent=True)
    drain(database)
    assert decide(ana, last_card(ana, bot_id), scope="bot").json()["status"] == "approved"
    with database() as conn:
        assert conn.execute("SELECT external_autonomy FROM bots WHERE id = %s", (bot_id,)
                            ).fetchone()["external_autonomy"] is True
        assert conn.execute("SELECT 1 FROM workspace_audit WHERE action = 'bot.autonomy_enabled'").fetchone()


def test_refusing_the_browser_stops_there(database, shop):  # noqa: F811
    ana = login(client())
    bot_id = new_bot(ana)
    ask(ana, bot_id, "Veja as conversas novas", plugins=["whatsapp"], agent=True)
    drain(database)
    before = list(shop.acts)
    assert decide(ana, last_card(ana, bot_id), "reject").json()["status"] == "rejected"
    drain(database)
    assert shop.acts == before


def test_login_card_resumes_and_reopens_the_page_if_the_browser_slept(
    database, monkeypatch,  # noqa: F811
):
    fake = FakeBrowser()
    fake.install(monkeypatch)
    logged = {"in": False}

    def snapshot(bot_id):
        return {"url": fake.url, "title": "WhatsApp", "text": "x", "elements": [
            Element(index=1, tag="a", kind="link", label="Conversa").model_dump()],
            **({} if logged["in"] else {"app_state": "login_required"})}

    monkeypatch.setattr("app.browser.agent_snapshot", snapshot)
    monkeypatch.setattr(MockProvider, "browse_step", lambda self, context: (
        Finish(do="done", summary="Li as conversas.") if logged["in"] else Click(do="click", index=1)))
    assert PageSnapshot.model_validate(snapshot(None)).app_state == "login_required"
    ana = login(client())
    bot_id = new_bot(ana)
    ask(ana, bot_id, "Veja as conversas novas", plugins=["whatsapp"], agent=True)
    drain(database)
    card = last_card(ana, bot_id)
    assert card["payload"]["need"] == "login"
    logged["in"], fake.url = True, "about:blank"
    decide(ana, card)
    drain(database)
    assert fake.acts[-1] == "Voltando para web.whatsapp.com"
    assert "Li as conversas" in ana.get("/api/chat", params={"bot_id": bot_id}).json()[-1]["content"]
    with database() as conn:
        assert conn.execute("SELECT external_autonomy FROM bots WHERE id = %s", (bot_id,)
                            ).fetchone()["external_autonomy"] is False
