"""Mensagem pelo WhatsApp: a pessoa certa, aprovada, uma vez só, e honesto quando não dá para confirmar."""

import base64

import pytest

from app import browser, sends
from app.browse_steps import Message, OpenChat
from app.providers import Finish, MockProvider, TypeText, parse_step

from tests.test_access import ask, cards, decide, drain, last_card
from tests.test_agent import FakeBrowser, needs_database, new_bot
from tests.test_flow import client, database, login  # noqa: F401
from tests.test_send_guard import page

URL = "https://web.whatsapp.com/"
JPEG = base64.b64encode(b"\xff\xd8\xff\xe0" + b"0" * 40).decode()
SENT = {"ok": True, "status": "sent", "error": None}


@pytest.fixture
def phone(monkeypatch):
    """WhatsApp falso: `opens` responde a busca e `sends` responde cada envio."""
    fake = FakeBrowser()
    fake.install(monkeypatch)
    fake.asked, fake.sent, fake.contexts = [], [], []
    fake.opens = {"ok": True, "status": "open", "chat": "Maria Silva", "exact": True}
    fake.sends = []
    monkeypatch.setattr("app.browser.agent_snapshot", lambda bot_id: page(URL))

    def act(bot_id, step, label):
        if step["do"] == "open_chat":
            fake.asked.append(step["to"])
            return fake.opens
        if step["do"] == "send_chat":
            fake.sent.append((step["to"], step["text"]))
            answer = fake.sends.pop(0) if fake.sends else SENT
            if isinstance(answer, Exception):
                raise answer
            return answer
        return {"ok": True, "error": None}

    monkeypatch.setattr("app.browser.agent_act", act)

    def script(*steps):
        todo = list(steps)

        def step(self, context):
            fake.contexts.append(context)
            return todo.pop(0) if todo else Finish(do="done", summary="Pronto.")

        monkeypatch.setattr(MockProvider, "browse_step", step)

    fake.script = script
    return fake


def message(text="Oi Maria!", to="Maria Silva"):
    return Message(do="message", to=to, text=text)


def start(database, *, autonomy=None):  # noqa: F811
    ana = login(client())
    bot = new_bot(ana)
    if autonomy:
        with database() as conn:
            conn.execute("UPDATE bots SET autonomy = %s WHERE id = %s", (autonomy, bot))
    ask(ana, bot, "Avise a Maria", plugins=["whatsapp"], agent=True)
    drain(database)
    return ana, bot


def messages(ana, bot):
    return ana.get("/api/chat", params={"bot_id": bot}).json()


def said(ana, bot):
    return messages(ana, bot)[-1]["content"]


def steps(ana, bot):
    return [m for m in messages(ana, bot) if (m["payload"] or {}).get("steps")][-1]["payload"]["steps"]


@needs_database
def test_approval_shows_the_real_name_and_sends_that_text_without_the_ai(database, phone):  # noqa: F811
    phone.script(message(to="maria silva"))
    ana, bot = start(database)
    card = last_card(ana, bot)["payload"]
    assert phone.sent == [] and card["single"] is True
    assert (card["step"], card["draft"]) == ("Enviar para Maria Silva no WhatsApp", "Oi Maria!")
    phone.script()
    thoughts = len(phone.contexts)
    decide(ana, last_card(ana, bot))
    drain(database)
    assert phone.sent == [("Maria Silva", "Oi Maria!")]
    # O envio aconteceu antes de a IA pensar de novo, e ela vê que já foi.
    assert "Enviado para Maria Silva às " in phone.contexts[thoughts].done_steps[-1]
    assert said(ana, bot).endswith("Pronto.")


@needs_database
def test_rejecting_sends_nothing(database, phone):  # noqa: F811
    phone.script(message())
    ana, bot = start(database)
    decide(ana, last_card(ana, bot), "reject")
    drain(database)
    assert phone.sent == []


@needs_database
def test_second_message_needs_its_own_approval_and_repeating_is_refused(database, phone):  # noqa: F811
    phone.script(message())
    ana, bot = start(database)
    phone.script(message(), message("Outro texto"))
    decide(ana, last_card(ana, bot))
    drain(database)
    assert phone.sent == [("Maria Silva", "Oi Maria!")]
    card = last_card(ana, bot)["payload"]
    assert card["status"] == "review" and card["draft"] == "Outro texto"
    # O que já saiu continua lembrado depois da segunda aprovação.
    phone.script(message(), message("Outro texto"))
    decide(ana, last_card(ana, bot))
    drain(database)
    assert phone.sent == [("Maria Silva", "Oi Maria!"), ("Maria Silva", "Outro texto")]
    assert sum("Não vai de novo" in step for step in steps(ana, bot)) == 3


@needs_database
def test_autonomy_sends_without_a_card_but_not_to_a_similar_name(database, phone):  # noqa: F811
    phone.script(message())
    ana, bot = start(database, autonomy="notify")
    assert phone.sent == [("Maria Silva", "Oi Maria!")] and not cards(ana, bot, "browse_permission")
    phone.opens = {**phone.opens, "exact": False}
    phone.script(message("Tudo certo?", to="Maria"))
    ask(ana, bot, "Pergunte se está tudo certo", plugins=["whatsapp"], agent=True)
    drain(database)
    assert len(phone.sent) == 1 and last_card(ana, bot)["payload"]["draft"] == "Tudo certo?"


@needs_database
@pytest.mark.parametrize(("answer", "says"), [
    ({"status": "ambiguous", "names": ["Maria Silva", "Maria Souza"], "error": "Achei 2 conversas."}, "- Maria Souza"),
    ({"status": "ambiguous", "names": ["Maria", "Maria"], "error": "x"}, "2 conversas chamadas “Maria”"),
    ({"status": "not_found", "names": [], "error": "Não achei."}, "Como o nome aparece"),
])
def test_in_doubt_about_the_person_it_asks(database, phone, answer, says):  # noqa: F811
    phone.opens = {"ok": False, **answer}
    phone.script(message(), message())
    ana, bot = start(database, autonomy="full")
    assert says in said(ana, bot) and phone.sent == [] and len(phone.asked) == 1


@needs_database
@pytest.mark.parametrize("answer", [
    {"ok": False, "status": "uncertain", "error": "Não vi o balão.", "screenshot": JPEG},
    browser.BrowserUnavailable("caiu"),
])
def test_uncertain_send_is_never_repeated_and_the_person_is_told(database, phone, answer):  # noqa: F811
    phone.sends = [answer]
    phone.script(message(), message())
    ana, bot = start(database, autonomy="full")
    assert len(phone.sent) == 1
    assert "Não consegui confirmar" in said(ana, bot) and "não reenvio sozinho" in said(ana, bot)
    shots = [item for item in messages(ana, bot) if item["content"] == "Como estava a tela do WhatsApp"]
    assert len(shots) == (0 if isinstance(answer, Exception) else 1)


@needs_database
def test_tries_again_only_when_nothing_left(database, phone):  # noqa: F811
    changed = {"ok": False, "status": "changed", "error": "A conversa mudou. Nada foi enviado."}
    phone.sends = [changed, SENT]
    phone.script(message())
    ana, bot = start(database, autonomy="full")
    assert len(phone.sent) == 2 and said(ana, bot).endswith("Pronto.")
    phone.sends = [changed, changed, SENT]
    phone.script(message("De novo"))
    ask(ana, bot, "Mande de novo", plugins=["whatsapp"], agent=True)
    drain(database)
    assert len(phone.sent) == 4 and said(ana, bot).startswith("Não enviei a mensagem para Maria Silva")


@needs_database
def test_disconnected_account_asks_for_the_login(database, phone):  # noqa: F811
    phone.opens = {"ok": False, "status": "login", "error": "Desconectado"}
    phone.script(message())
    ana, bot = start(database)
    assert last_card(ana, bot)["payload"]["need"] == "login" and phone.sent == []


@needs_database
def test_typing_and_sending_in_the_chat_becomes_a_checked_message(database, phone):  # noqa: F811
    phone.script(TypeText(do="type", index=3, text="Oi Maria!", submit=True))
    ana, bot = start(database)
    assert phone.asked == [""] and last_card(ana, bot)["payload"]["step"] == "Enviar para Maria Silva no WhatsApp"


@needs_database
def test_on_the_persons_computer_the_step_is_not_offered(database, phone, monkeypatch):  # noqa: F811
    phone.script(OpenChat(do="open_chat", to="Maria"), message())
    monkeypatch.setattr("app.browser.on_computer", lambda bot_id: True)
    ana, bot = start(database, autonomy="full")
    assert phone.contexts[0].messenger is False and phone.asked == phone.sent == []
    phone.script()
    monkeypatch.setattr("app.browser.on_computer", lambda bot_id: False)
    ask(ana, bot, "Veja de novo", plugins=["whatsapp"], agent=True)
    drain(database)
    assert phone.contexts[-1].messenger is True


def test_the_ai_answer_is_understood():
    assert parse_step('{"do":"message","to":"Maria","text":"Oi\\nTudo bem?","reason":"x"}') == Message(
        do="message", to="Maria", text="Oi\nTudo bem?")
    assert parse_step('{"action":"send_message","to":"Maria","text":"Oi"}').do == "message"
    assert parse_step('{"do":"open_chat","to":" Maria "}').to == "Maria"


def log(database):  # noqa: F811
    with database() as conn:
        return conn.execute("SELECT * FROM message_sends ORDER BY created_at").fetchall()


@needs_database
def test_log_tells_who_approved_what_to_whom_and_how_it_ended(database, phone):  # noqa: F811
    phone.script(message())
    ana, bot = start(database)
    assert log(database) == []
    decide(ana, last_card(ana, bot))
    [row] = log(database)
    assert (row["status"], row["recipient"], row["body"], row["approver_name"]) == ("queued", "Maria Silva", "Oi Maria!", "Ana")
    phone.script()
    drain(database)
    [item] = ana.get("/api/approvals/inbox/sends").json()["items"]
    assert (item["status"], item["approved_by"], item["reason"], item["bot_name"]) == ("sent", "Ana", None, row["bot_name"])
    # Outra empresa não enxerga.
    assert login(client(), "bruno@demo.local").get("/api/approvals/inbox/sends").json()["items"] == []


@needs_database
def test_edited_text_is_the_one_approved_logged_and_sent(database, phone):  # noqa: F811
    phone.script(message())
    ana, bot = start(database)
    assert ana.post(f"/api/approvals/inbox/{last_card(ana, bot)['approval_id']}/decision",
                    json={"decision": "edit", "edited_body": "Oi, Maria. Tudo bem?"}).status_code == 200
    phone.script()
    drain(database)
    assert phone.sent == [("Maria Silva", "Oi, Maria. Tudo bem?")]
    assert [(row["body"], row["status"]) for row in log(database)] == [("Oi, Maria. Tudo bem?", "sent")]


@needs_database
@pytest.mark.parametrize("change", ["body = 'Outro texto'", "recipient = 'Maria Souza'", "status = 'sent'"])
def test_approval_covers_only_that_text_to_that_person_once(database, phone, change):  # noqa: F811
    phone.script(message())
    ana, bot = start(database)
    decide(ana, last_card(ana, bot))
    with database() as conn, conn.transaction():
        conn.execute(f"UPDATE message_sends SET {change}")
    phone.script()
    drain(database)
    assert phone.sent == [] and "já foi usada ou não vale mais" in said(ana, bot)


@needs_database
def test_session_that_drops_fails_clearly_and_reconnecting_does_not_resend(database, phone):  # noqa: F811
    phone.script(message())
    ana, bot = start(database)
    phone.sends = [{"ok": False, "status": "login", "error": "O WhatsApp está desconectado."}]
    decide(ana, last_card(ana, bot))
    drain(database)
    assert [(row["status"], row["reason"]) for row in log(database)] == [("failed", "O WhatsApp está desconectado.")]
    assert last_card(ana, bot)["payload"]["need"] == "login" and len(phone.sent) == 1
    # Reconectou: a aprovação antiga já foi usada, então o texto volta para a fila de aprovação.
    phone.script(message())
    decide(ana, last_card(ana, bot))
    drain(database)
    assert len(phone.sent) == 1 and last_card(ana, bot)["payload"]["draft"] == "Oi Maria!"


@needs_database
def test_crash_in_the_middle_is_closed_and_never_repeated(database, phone):  # noqa: F811
    phone.script(message())
    ana, bot = start(database)
    decide(ana, last_card(ana, bot))
    with database() as conn, conn.transaction():
        conn.execute("UPDATE message_sends SET updated_at = clock_timestamp() - interval '1 minute'")
    with database() as conn:
        sends.sweep(conn, now=1000.0)
    assert log(database)[0]["status"] == "queued", "a tarefa ainda está na fila"
    for before, after in (("queued", "failed"), ("sending", "uncertain")):
        with database() as conn, conn.transaction():
            conn.execute("UPDATE agent_jobs SET state = 'finished', payload = NULL")
            conn.execute("UPDATE message_sends SET status = %s, updated_at = clock_timestamp() - interval '1 minute'", (before,))
        with database() as conn:
            sends.last_look = 0.0
            sends.sweep(conn)
        assert log(database)[0]["status"] == after
    drain(database)
    assert phone.sent == []


@needs_database
def test_autonomous_and_uncertain_sends_are_logged_too(database, phone):  # noqa: F811
    phone.sends = [{"ok": False, "status": "uncertain", "error": "Não vi o balão."}]
    phone.script(message(), message())
    start(database, autonomy="full")
    [row] = log(database)
    assert (row["status"], row["approved_by"], row["reason"]) == ("uncertain", None, "Não vi o balão.")
