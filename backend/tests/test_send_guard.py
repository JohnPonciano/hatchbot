"""Num app de mensagem, uma aprovação vale para o texto que a pessoa viu, uma vez."""

import pytest

from app.providers import Click, Finish, MockProvider, PageSnapshot, Press, TypeText
from app.send_guard import Guard, messaging, searching

from tests.test_access import ask, decide, drain, last_card
from tests.test_agent import FakeBrowser, needs_database, new_bot
from tests.test_flow import client, database, login  # noqa: F401

# No WhatsApp da nuvem quem envia é o adaptador (`test_whatsapp_send.py`). Aqui é o caminho dos outros apps.
DIRECT = "https://www.instagram.com/direct/t/1/"
FIELD = "Digite uma mensagem para Maria"


def page(url=DIRECT, field=FIELD):
    return {"url": url, "title": "WhatsApp", "text": "x", "app_state": "logged_in", "elements": [
        {"index": 1, "tag": "div", "kind": "textbox", "label": "Pesquisar ou começar uma nova conversa"},
        {"index": 2, "tag": "div", "kind": "listitem", "label": "Maria: pode enviar?"},
        {"index": 3, "tag": "div", "kind": "textbox", "label": field},
        {"index": 4, "tag": "button", "kind": None, "label": "Enviar"},
    ]}


def write(text, submit=False, index=3):
    return TypeText(do="type", index=index, text=text, submit=submit)


@pytest.fixture
def whatsapp(monkeypatch):
    fake = FakeBrowser()
    fake.install(monkeypatch)
    fake.sent = []
    fake.site = DIRECT
    act = fake.act
    monkeypatch.setattr("app.browser.agent_snapshot", lambda bot_id: page(fake.site))
    monkeypatch.setattr("app.browser.agent_act", lambda bot_id, step, label: (
        fake.sent.append(step), act(bot_id, step, label))[1])

    def script(*steps):
        todo = list(steps)
        # Um passo só sai da fila quando foi executado: o que esperou a pessoa volta igual.
        monkeypatch.setattr(MockProvider, "browse_step", lambda self, context: next(
            (step for number, step in enumerate(todo) if number >= len(
                [item for item in fake.sent if item["do"] != "navigate"])), Finish(do="done", summary="Pronto.")))

    fake.script = script
    return fake


def start(database):  # noqa: F811
    ana = login(client())
    bot = new_bot(ana)
    ask(ana, bot, "Veja as conversas novas", plugins=["whatsapp"], agent=True)
    drain(database)
    return ana, bot


def typed(fake):
    return [(step["text"], step["submit"]) for step in fake.sent if step["do"] == "type"]


@needs_database
def test_another_text_needs_another_approval(database, whatsapp):  # noqa: F811
    whatsapp.script(write("Maria", index=1), write("Oi Maria!", True), write("Texto que ninguém viu", True))
    ana, bot = start(database)
    # Procurar a conversa é leitura; a mensagem espera a pessoa.
    assert typed(whatsapp) == [("Maria", False)]
    card = last_card(ana, bot)["payload"]
    assert card["draft"] == "Oi Maria!" and card["single"] is True
    [item] = ana.get("/api/approvals/inbox").json()["items"]
    assert item["single"] is True and item["body"] == "Oi Maria!"
    decide(ana, last_card(ana, bot))
    drain(database)
    assert typed(whatsapp)[1:] == [("Oi Maria!", True)]
    assert all(step["replace"] for step in whatsapp.sent if step["do"] == "type")
    card = last_card(ana, bot)["payload"]
    assert card["status"] == "review" and card["draft"] == "Texto que ninguém viu"
    decide(ana, last_card(ana, bot), "reject")
    drain(database)
    assert len(typed(whatsapp)) == 2


@needs_database
def test_one_approval_types_and_sends_once(database, whatsapp):  # noqa: F811
    whatsapp.script(write("Oi Maria!"), Click(do="click", index=4), Press(do="key", key="Enter"))
    ana, bot = start(database)
    decide(ana, last_card(ana, bot))
    drain(database)
    assert [step["do"] for step in whatsapp.sent] == ["navigate", "type", "click"]
    card = last_card(ana, bot)["payload"]
    assert card["status"] == "review" and card["step"] == "Apertando Enter"


@needs_database
def test_confirming_a_risky_screen_does_not_release_another_text(database, whatsapp, monkeypatch):  # noqa: F811
    risky = page()
    risky["elements"].append({"index": 5, "tag": "button", "kind": None, "label": "Apagar conversa"})
    monkeypatch.setattr("app.browser.agent_snapshot", lambda bot_id: risky)
    whatsapp.script(write("Oi Maria!", True))
    ana, bot = start(database)
    decide(ana, last_card(ana, bot))
    drain(database)
    # Enter com um botão de apagar na tela: a mesma mensagem passa pela confirmação, uma vez só.
    assert last_card(ana, bot)["payload"]["need"] == "confirm" and typed(whatsapp) == []
    # A confirmação não solta um texto novo em outra conversa que se abriu enquanto a pessoa decidia.
    risky["elements"][2]["label"] = "Digite uma mensagem para João"
    whatsapp.script(write("Texto que ninguém viu", True))
    decide(ana, last_card(ana, bot))
    drain(database)
    assert typed(whatsapp) == [] and last_card(ana, bot)["payload"]["draft"] == "Texto que ninguém viu"


@needs_database
def test_the_ai_cannot_swap_the_approved_text(database, whatsapp):  # noqa: F811
    whatsapp.script(write("Oi Maria!", True))
    ana, bot = start(database)
    whatsapp.script(write("Texto que ninguém viu", True))
    decide(ana, last_card(ana, bot))
    drain(database)
    assert typed(whatsapp) == [("Oi Maria!", True)]


@needs_database
def test_other_sites_keep_the_permission_for_the_task(database, whatsapp):  # noqa: F811
    whatsapp.site = "https://loja.example/"
    whatsapp.script(write("Ana"), write("Rua A, 10"))
    ana, bot = start(database)
    assert last_card(ana, bot)["payload"]["single"] is False
    decide(ana, last_card(ana, bot))
    drain(database)
    assert typed(whatsapp) == [("Ana", False), ("Rua A, 10", False)]
    assert not any("replace" in step for step in whatsapp.sent)


def test_the_send_is_lost_when_something_happens_in_between():
    chat = PageSnapshot.model_validate(page())
    enter, other = Press(do="key", key="Enter"), Click(do="click", index=2)
    for step, worked, still in ((None, True, True), (other, True, False), (None, False, False)):
        guard = Guard({"text": "Oi", "field": FIELD}, "Escrevendo “Oi”")
        assert guard.allows(write("Oi"), chat, "Escrevendo “Oi”")
        assert not guard.allows(write("Oi, tudo bem?"), chat, "Escrevendo “Oi”")
        assert not guard.allows(enter, chat, "Apertando Enter")
        guard.done(write("Oi"), True, worked)
        if step is not None:
            guard.done(step, False, True)
        assert guard.allows(enter, chat, "Apertando Enter") is still
        assert not guard.allows(write("Oi"), chat, "Escrevendo “Oi”")
    # Outra conversa aberta tem outro campo: o texto aprovado para a Maria não vale nela.
    other_chat = PageSnapshot.model_validate(page(field="Digite uma mensagem para João"))
    assert not Guard({"text": "Oi", "field": FIELD}, None).allows(write("Oi"), other_chat, "")


def test_search_is_reading_but_a_contact_called_search_is_not():
    assert messaging("https://mail.google.com/mail") and not messaging("https://notwhatsapp.com/")
    assert searching(write("Maria", True, index=1), PageSnapshot.model_validate(page()))
    named = PageSnapshot.model_validate(page(field="Digite uma mensagem para Busca Imóveis"))
    assert not searching(write("Maria"), named)
    assert not searching(write("Maria", index=1), PageSnapshot.model_validate(page("https://loja.example/")))
