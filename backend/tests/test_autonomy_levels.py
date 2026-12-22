"""Os três níveis de autonomia: o que cada um faz sozinho, avisa e sempre pergunta."""

import pytest

from app import autonomy, browser, google_plugins, jobs, site_blocks
from app.providers import Click, Element, Finish, MockProvider, PageSnapshot, Reply, ToolResult, TypeText, UseTool
from app.agent import irreversible
from tests.test_access import cards, decide, drain, ask, last_card, shop  # noqa: F401
from tests.test_agent import new_bot
from tests.test_flow import client, database, login  # noqa: F401
from tests.test_flow import pytestmark as needs_database


def choose(person, bot_id, level):
    saved = person.post(f"/api/bots/{bot_id}/autonomy", json={"level": level})
    assert saved.status_code == 200, saved.text
    assert saved.json()["autonomy"] == level


def said(person, bot_id):
    return [item["content"] for item in person.get("/api/chat", params={"bot_id": bot_id}).json()
            if item["role"] == "assistant" and item["kind"] == "text"]


@needs_database
@pytest.mark.parametrize("level", ["notify", "full"])
def test_browser_acts_alone_but_paying_always_asks(database, shop, level):  # noqa: F811
    ana = login(client())
    bot_id = new_bot(ana)
    choose(ana, bot_id, level)
    ask(ana, bot_id, "Veja as conversas novas", plugins=["whatsapp"], agent=True)
    drain(database)
    assert any("Escrevendo" in act for act in shop.acts) and not any("Pagar" in act for act in shop.acts)
    card = last_card(ana, bot_id)
    assert card["payload"]["need"] == "confirm"
    assert decide(ana, card).json()["status"] == "approved"
    drain(database)
    assert "Pagar" in shop.acts[-1]
    # O aviso cobre a tarefa toda, inclusive o que veio antes da confirmação, e só neste nível.
    told = [text for text in said(ana, bot_id) if text.startswith("Fiz sem perguntar")]
    assert len(told) == (1 if level == "notify" else 0)
    if told:
        assert "Deixe na portaria" in told[0] and "web.whatsapp.com" in told[0]
        # Pagar foi confirmado no cartão: não é algo feito sem perguntar.
        assert "Pagar" not in told[0]


@needs_database
@pytest.mark.parametrize("level,free", [("ask", False), ("notify", True), ("full", True)])
def test_google_writes_follow_the_level(database, monkeypatch, level, free):  # noqa: F811
    ran = []
    spec = jobs.ToolSpec(server=google_plugins.SERVER, name="agenda_criar", input_schema={"type": "object"})
    monkeypatch.setattr(google_plugins, "specs", lambda *args: [spec])

    def run(conn, company, user, bot, tool, arguments):
        ran.append(tool)
        return ToolResult(server=google_plugins.SERVER, tool=tool, arguments=arguments, result="Criado.")

    def decide_(self, context):
        if context.bot is None or context.tool_results:
            return Reply(text="Pronto.")
        return UseTool(server=google_plugins.SERVER, tool="agenda_criar", arguments={"summary": "Dentista"})

    monkeypatch.setattr(google_plugins, "run", run)
    monkeypatch.setattr(MockProvider, "decide", decide_)
    ana = login(client())
    bot_id = new_bot(ana)
    choose(ana, bot_id, level)
    ask(ana, bot_id, "Marca dentista amanhã")
    drain(database)
    assert bool(ran) is free
    [card] = cards(ana, bot_id, "google_call")
    assert bool(card["approval_id"]) is not free and card["payload"].get("allowed_by") == (level if free else None)


@needs_database
def test_level_belongs_to_the_owner_and_rejects_unknown(database):  # noqa: F811
    ana, bruno = login(client()), login(client(), "bruno@demo.local")
    bot_id = new_bot(ana)
    assert bruno.post(f"/api/bots/{bot_id}/autonomy", json={"level": "full"}).status_code == 404
    assert ana.post(f"/api/bots/{bot_id}/autonomy", json={"level": "tudo"}).status_code == 422
    assert next(bot for bot in ana.get("/api/bots").json() if bot["id"] == bot_id)["autonomy"] == "ask"


@pytest.mark.parametrize("tool,arguments,final", [
    ("notion-delete-page", {}, True), ("deletePage", {}, True), ("create_refund", {}, True),
    ("manage_event", {"action": "delete"}, True), ("tasks", {"operation": "remove"}, True),
    ("notion-update-page", {"text": "Lembrar de pagar o boleto e apagar a lista"}, False),
    ("email_organizar", {"message_id": "a", "action": "marcador", "label": " trash "}, True),
    ("gmail_modify", {"addLabelIds": ["STARRED", "TRASH"]}, True), ("gmail_modify", {"add_labels": ["SPAM"]}, True),
    ("email_organizar", {"message_id": "a", "action": "marcador", "label": "Clientes"}, False),
    ("email_organizar", {"message_id": "a", "action": "arquivar"}, False),
    ("agenda_criar", {"summary": "Pagar aluguel"}, False), ("create_payload", {}, False),
])
def test_final_calls_are_told_by_the_action_not_by_the_content(tool, arguments, final):
    assert autonomy.final_call(tool, arguments) is final


def page(title="WhatsApp", text="", *elements):
    return PageSnapshot(url="https://web.whatsapp.com/", title=title, text=text, elements=list(elements))


def test_a_conversation_about_money_is_not_a_payment():
    chat = page("WhatsApp", "", Element(index=1, tag="div", kind="listitem", label="Maria: posso pagar amanhã?"),
                Element(index=2, tag="textarea", kind="textbox", label="Mensagem"))
    assert irreversible(Click(do="click", index=1), chat) is None
    assert irreversible(TypeText(do="type", index=2, text="Pode sim", submit=True), chat) is None
    menu = page("WhatsApp", "", Element(index=1, tag="div", kind="listitem", label="Apagar conversa"))
    assert irreversible(Click(do="click", index=1), menu)


AKAMAI = ('Access Denied\nYou don\'t have permission to access "http://fornecedor.example/" on this server.\n'
          "Reference #18.ec\nhttps://errors.edgesuite.net/18.ec")


def test_refused_page_is_recognized_without_false_alarms():
    assert site_blocks.refused(page("Access Denied", AKAMAI))
    assert site_blocks.refused(page("Attention Required! | Cloudflare", "Sorry, you have been blocked"))
    assert not site_blocks.refused(page("Access Denied: o filme", "Resenha do filme"))
    assert not site_blocks.refused(page("Loja", "Você não tem permissão"))


@needs_database
def test_blocked_site_stops_and_points_to_the_computer(database, shop, monkeypatch):  # noqa: F811
    monkeypatch.setattr(shop, "snapshot", lambda bot_id: {
        "url": "https://web.whatsapp.com/", "title": "Access Denied", "text": AKAMAI, "elements": []})
    monkeypatch.setattr(browser, "agent_snapshot", shop.snapshot)
    monkeypatch.setattr(MockProvider, "browse_step", lambda self, context: Finish(do="done", summary="Não devia chegar aqui"))
    ana = login(client())
    bot_id = new_bot(ana)
    ask(ana, bot_id, "Veja as conversas novas", plugins=["whatsapp"], agent=True)
    drain(database)
    last = said(ana, bot_id)[-1]
    assert "web.whatsapp.com bloqueia navegadores" in last and "app ZaiZai no PC" in last
