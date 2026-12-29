"""O adaptador acha a pessoa certa, envia uma vez e só diz que enviou quando vê o balão.

Tudo aqui roda na página falsa de `fixtures/whatsapp.html`. O roteiro com uma conta de verdade está em
`docs/whatsapp-teste-real.md`.
"""

import importlib
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_targets import drive, service  # noqa: E402

whatsapp = importlib.import_module("whatsapp")
TEXT = "Oi Maria! Seu *pedido* chegou 😀\nTotal: R$ 10.00\n- retirar hoje"


@pytest.fixture(autouse=True)
def fast(monkeypatch):
    monkeypatch.setattr(whatsapp, "CONFIRM", 3.0)
    monkeypatch.setattr(whatsapp, "READY", 2.0)


def play(*steps, setup="", agent=None):
    """Roda os passos numa página nova e devolve as respostas, o que foi enviado e quem está aberto."""
    async def scenario(page, session):
        session.agent = agent
        if setup:
            await page.evaluate("() => {" + setup + "}")
        answers = [await whatsapp.run(session, step) for step in steps]
        search = await page.evaluate("document.getElementById('search')?.innerText || ''")
        return answers, await page.evaluate("sent"), await page.evaluate("opened"), search.strip()

    return drive(scenario)


def send(to="Maria Silva", text=TEXT):
    return {"do": "send_chat", "to": to, "text": text}


def test_sends_once_to_the_right_person_and_confirms_the_bubble():
    (first,), sent, _, search = play(send())
    assert first["ok"] and first["status"] == "sent" and first["state"] == "confirmado"
    assert sent == [{"to": "Maria Silva", "text": TEXT}]
    # A busca fica limpa para a pessoa.
    assert search == ""


def test_finds_someone_far_down_the_list_by_searching():
    (answer,), sent, opened, _ = play({"do": "open_chat", "to": "padaria aurora"})
    assert (answer["chat"], answer["exact"], opened, sent) == ("Padaria Aurora", True, "Padaria Aurora", [])


def test_similar_names_stop_and_list_who_could_be():
    (answer,), sent, opened, search = play(send("Maria"))
    assert not answer["ok"] and answer["status"] == "ambiguous"
    assert answer["names"] == ["Maria Silva", "Maria Souza"]
    assert (sent, opened, search) == ([], None, "")


def test_two_people_with_the_same_name_are_never_guessed():
    (answer,), sent, opened, _ = play(send(), setup="chats[9].name = 'Maria Silva'")
    assert answer["status"] == "ambiguous" and answer["names"] == ["Maria Silva"] * 2
    assert (sent, opened) == ([], None)


def test_nobody_found_and_a_name_only_inside_messages():
    (nobody, quoted), sent, opened, _ = play(
        send("Zuleica"), send("Beatriz"), setup="chats[5].last = 'fala com a Beatriz'")
    assert nobody["status"] == quoted["status"] == "not_found"
    assert (sent, opened) == ([], None)


def test_a_mention_in_other_messages_does_not_make_the_person_ambiguous():
    (answer,), _, opened, _ = play({"do": "open_chat", "to": "Maria Silva"},
                                   setup="chats[2].last = 'aqui é a Maria Silva'")
    assert answer["ok"] and opened == "Maria Silva"


def test_partial_name_opens_but_says_it_is_not_exact_and_never_sends():
    (opened, sending), sent, _, _ = play({"do": "open_chat", "to": "Aurora"}, send("Aurora"))
    assert opened["chat"] == "Padaria Aurora" and opened["exact"] is False
    assert sending["status"] == "changed" and sent == []


def test_names_that_differ_only_by_emoji_are_different_people():
    setup = "chats[2].name = 'Maria Silva 🔴'; chats[3].name = 'Maria Silva 🟢'"
    # A outra Maria está aberta quando o envio aprovado volta.
    (green, red), sent, opened, _ = play({"do": "open_chat", "to": "Maria Silva 🟢"}, send("Maria Silva 🔴"), setup=setup)
    assert green["chat"] == "Maria Silva 🟢" and red["ok"] and opened == "Maria Silva 🔴"
    assert [item["to"] for item in sent] == ["Maria Silva 🔴"]
    (plain, swapped), sent, _, _ = play(send(), send("Maria Silva 🔴"), setup=setup + "; mode.wrong = 'Maria Silva 🟢'")
    assert plain["status"] == "ambiguous" and swapped["status"] == "changed" and sent == []


def test_header_of_someone_else_blocks_the_message():
    (answer,), sent, _, _ = play(send(), setup="mode.wrong = 'Maria Souza'")
    assert answer["status"] == "changed" and sent == []


def test_chat_swapped_while_writing_blocks_the_message():
    (answer,), sent, _, _ = play(send(), setup="mode.swap = 'Maria Souza'")
    assert not answer["ok"] and answer["status"] in {"changed", "unwritten"} and sent == []


@pytest.mark.parametrize("failure", ["lost", "dead", "error"])
def test_without_a_confirmed_bubble_the_result_is_uncertain(failure):
    (answer,), sent, _, _ = play(send(), setup=f"mode.send = '{failure}'")
    assert not answer["ok"] and answer["status"] == "uncertain" and answer["screenshot"]
    assert len(sent) == (1 if failure == "error" else 0)


def test_an_old_bubble_with_the_same_text_does_not_confirm():
    (answer,), _, _, _ = play(send(text="Oi"), setup="mode.send = 'lost'")
    assert answer["status"] == "uncertain"


def test_bubble_with_the_clock_is_reported_as_not_delivered():
    (answer,), sent, _, _ = play(send(), setup="mode.send = 'pending'")
    assert answer["status"] == "pending" and len(sent) == 1


@pytest.mark.parametrize(("setup", "status"), [
    ("logout()", "login"),
    ("dialog('O WhatsApp está aberto em outra janela. Usar nesta janela')", "other_window"),
    ("dialog('Atualize o WhatsApp')", "dialog"),
    ("document.getElementById('app').innerHTML = 'Carregando'", "loading"),
    ("document.getElementById('search').remove()", "broken"),
    ("mode.noBox = true", "closed"),
])
def test_each_state_has_a_name_and_nothing_is_sent(setup, status):
    (answer,), sent, _, _ = play(send(), setup=setup)
    assert not answer["ok"] and answer["status"] == status and sent == []
    assert ("screenshot" in answer) == (status in {"broken", "dialog"})


def test_dialog_that_closes_with_escape_does_not_stop_the_bot():
    (answer,), sent, _, _ = play(send(), setup="dialog('Novidades', true)")
    assert answer["ok"] and len(sent) == 1


@pytest.mark.parametrize("state", ["paused", "stopped"])
def test_person_taking_over_stops_before_sending(state):
    (answer,), sent, _, _ = play(send(), agent={state: True})
    assert answer == {"ok": False, state: True} and sent == []


def test_open_chat_answers_who_is_open():
    (nobody, _, someone), _, _, _ = play(
        {"do": "open_chat", "to": ""}, {"do": "open_chat", "to": "Maria Souza"}, {"do": "open_chat", "to": ""})
    assert nobody["status"] == "no_chat" and someone["chat"] == "Maria Souza"


def test_another_site_is_refused():
    async def scenario(page, session):
        return await whatsapp.run(session, send())

    assert drive(scenario, html="<p>loja</p>")["status"] == "elsewhere"


def test_scroll_moves_the_chat_list_when_no_chat_is_open():
    async def scenario(page, session):
        before = await service.snapshot(session)
        assert before["scroll_max_y"] > 0
        assert await service.act(session, {"do": "scroll", "direction": "down"}) is None
        assert (await service.snapshot(session))["scroll_y"] > 0

    drive(scenario)


def test_bubble_text_ignores_only_what_whatsapp_changes():
    assert whatsapp.same_text("pedido pronto", "*pedido* _pronto_")
    assert whatsapp.same_text("a" * 300 + "… Ler mais", "a" * 900)
    assert whatsapp.same_text("Oi10:30", "Oi")
    assert not whatsapp.same_text("Oi Maria", "Oi")
    assert not whatsapp.same_text("Total 10", "Total 100")
    assert whatsapp.key("Maria  ❤️") == whatsapp.key("maria ❤") != whatsapp.key("Maria")


def test_the_service_sends_these_steps_to_the_adapter(monkeypatch):
    async def scenario(page, session):
        async def publish():
            return None

        session.agent, session.publish = {}, publish
        monkeypatch.setattr(service, "running_agent", lambda bot_id, token: session)
        return await service.agent_act(None, {**send(), "label": "Enviando para Maria Silva"})

    assert drive(scenario)["status"] == "sent"


def peek(setup="", then=""):
    async def scenario(page, session):
        if setup:
            await page.evaluate("() => {" + setup + "}")
        first = await whatsapp.run(session, {"do": "open_chat", "to": "Maria Silva", "peek": True})
        if not then:
            return first, None
        await page.evaluate("() => {" + then + "}")
        return first, await whatsapp.run(session, {"do": "open_chat", "to": "", "peek": True})

    return drive(scenario)


def test_peek_tells_whether_the_customer_answered():
    add = "const m = document.getElementById('msgs'); bubble(m, 'Já paguei', false)"
    first, after = peek(then=add)
    assert first["seen"]["inbound"].startswith("false_") and first["seen"]["waiting"] == [] and not first["seen"]["empty"]
    assert after["seen"]["waiting"] == ["Já paguei"] and after["seen"]["inbound"] != first["seen"]["inbound"]
    # A loja respondeu depois: não há nada esperando, mas a mensagem do cliente continua diferente.
    _, later = peek(then=add + "; bubble(m, 'Obrigado', true)")
    assert later["seen"]["waiting"] == [] and later["seen"]["inbound"] != first["seen"]["inbound"]


def test_peek_is_unsure_when_it_cannot_tell_who_wrote():
    _, blind = peek(then="for (const el of document.querySelectorAll('[data-id]')) { el.dataset.id = 'x'; el.dataset.testid = 'conv-msg-x' }")
    assert blind["status"] == "open" and blind["seen"] is None


def test_peek_sees_a_chat_without_any_message():
    _, empty = peek(then="document.getElementById('msgs').innerHTML = ''")
    assert empty["seen"] == {"empty": True, "inbound": "", "waiting": []}
