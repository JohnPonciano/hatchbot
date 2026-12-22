"""Caixa de aprovações: a fila é da pessoa e dos espaços dela, e decidir ali é decidir no chat."""

import pytest

from app import push
from app.providers import MockProvider, TypeText
from tests.test_access import ask, drain, last_card, shop  # noqa: F401
from tests.test_agent import new_bot
from tests.test_company import member
from tests.test_flow import client, database, login, propose  # noqa: F401
from tests.test_flow import pytestmark  # noqa: F401
from tests.test_routines import NEWS
from tests.test_routines import ask as suggest
from tests.test_spaces import enter, new_space, transfer
from tests.test_watch import LEADS


def inbox(browser, **params):
    answer = browser.get("/api/approvals/inbox", params=params)
    assert answer.status_code == 200, answer.text
    return answer.json()


def decide(browser, item, decision="approve", body=None):
    return browser.post(f"/api/approvals/inbox/{item['id']}/decision",
                        json={"decision": decision, **({"edited_body": body} if body else {})})


def delegate(browser, bot_id, task="Separe os pedidos parados"):
    assert browser.post("/api/chat/delegate", json={"target_id": bot_id, "task": task}).status_code == 201


@pytest.fixture
def waiting(database, shop):  # noqa: F811
    """Ana com um bot parado, esperando o OK para enviar uma mensagem."""
    ana = login(client())
    bot = new_bot(ana)
    ask(ana, bot, "Veja as conversas novas", plugins=["whatsapp"], agent=True)
    drain(database)
    return ana, bot, shop


def test_urgent_first_then_who_waits_longest(database, waiting):  # noqa: F811
    ana, bot, _ = waiting
    delegate(ana, bot, "Primeira")
    delegate(ana, bot, "Segunda")
    found = inbox(ana)
    assert found["total"] == 3 and found["next_cursor"] is None
    assert [item["urgency"] for item in found["items"]] == ["high", "normal", "normal"]
    assert [item["body"] for item in found["items"]] == ["Deixe na portaria", "Primeira", "Segunda"]
    first = found["items"][0]
    assert (first["kind"], first["editable"], first["bot"]["id"]) == ("draft_reply", True, bot)
    assert "resume" not in str(found)


def test_approving_here_runs_like_the_card(database, waiting):  # noqa: F811
    ana, bot, fake = waiting
    before = len(fake.acts)
    assert decide(ana, inbox(ana)["items"][0]).json()["status"] == "approved"
    drain(database)
    assert len(fake.acts) == before + 1 and "Deixe na portaria" in fake.acts[-1]
    assert last_card(ana, bot)["payload"]["need"] == "confirm"


def test_edited_text_is_typed_word_for_word_and_kept(database, waiting, monkeypatch):  # noqa: F811
    ana, bot, fake = waiting
    typed = []
    monkeypatch.setattr("app.browser.agent_act", lambda bot_id, action, label: (
        typed.append(action), fake.act(bot_id, action, label))[1])
    # A IA tenta escrever outra coisa na volta: vale o que a pessoa aprovou.
    monkeypatch.setattr(MockProvider, "browse_step", lambda self, context: TypeText(
        do="type", index=1, text="Outro texto da IA", submit=False))
    item = inbox(ana)["items"][0]
    assert decide(ana, item, "edit", "Pode deixar com o vizinho").json()["status"] == "approved"
    drain(database)
    assert [action["text"] for action in typed if action["do"] == "type"][0] == "Pode deixar com o vizinho"
    with database() as conn:
        [saved] = conn.execute("SELECT original, edited, bot_id::text FROM approval_edits").fetchall()
    assert tuple(saved.values()) == ("Deixe na portaria", "Pode deixar com o vizinho", bot)


def test_second_tap_gets_the_current_state(database, waiting):  # noqa: F811
    ana, _, fake = waiting
    item, before = inbox(ana)["items"][0], list(fake.acts)
    assert decide(ana, item, "reject").json()["status"] == "rejected"
    late = decide(ana, item)
    assert late.status_code == 409 and "recusado por Ana" in late.json()["detail"]
    drain(database)
    assert fake.acts == before and inbox(ana)["total"] == 0


def test_only_text_for_the_client_can_be_edited(database):  # noqa: F811
    ana = login(client())
    delegate(ana, new_bot(ana))
    item = inbox(ana)["items"][0]
    assert item["editable"] is False
    assert decide(ana, item, "edit", "Outra").status_code == 422
    assert decide(ana, item, "edit").status_code == 422
    assert inbox(ana)["total"] == 1


def test_space_queue_reaches_members_and_nobody_else(database):  # noqa: F811
    member()
    with client() as ana, client() as colleague, client() as bruno:
        login(ana)
        login(colleague, "colega@demo.local")
        login(bruno, "bruno@demo.local")
        space = new_space(ana, "colega@demo.local")
        bot = transfer(ana, new_bot(ana), space, "move").json()["id"]
        enter(ana, space)
        delegate(ana, bot)
        enter(ana, None)
        # Aparece fora do espaço, para os dois, com o nome dele.
        [item] = inbox(ana)["items"]
        assert item["space"] == "Atendimento" and inbox(colleague)["total"] == 1
        assert inbox(bruno)["total"] == 0
        assert decide(bruno, item).status_code == 404
        assert decide(colleague, item).json()["status"] == "approved"
        assert inbox(ana)["total"] == 0
        assert "por Colega" in decide(ana, item).json()["detail"]
    with database() as conn:
        assert conn.execute("SELECT count(*) AS n FROM agent_jobs WHERE bot_id = %s", (bot,)).fetchone()["n"] == 1


def test_private_queue_never_leaks_to_a_colleague(database):  # noqa: F811
    member()
    with client() as ana, client() as colleague:
        login(ana)
        login(colleague, "colega@demo.local")
        delegate(ana, new_bot(ana))
        [item] = inbox(ana)["items"]
        assert inbox(colleague)["total"] == 0
        assert decide(colleague, item).status_code == 404


def test_queue_comes_in_pages(database, monkeypatch):  # noqa: F811
    monkeypatch.setattr("app.inbox.PAGE", 2)
    ana = login(client())
    bot = new_bot(ana)
    for number in range(3):
        delegate(ana, bot, f"Tarefa {number}")
    first = inbox(ana)
    assert first["total"] == 3 and len(first["items"]) == 2
    rest = inbox(ana, cursor=first["next_cursor"])
    assert [item["body"] for item in rest["items"]] == ["Tarefa 2"] and rest["next_cursor"] is None


def test_watch_alert_is_resolved_from_the_queue(database):  # noqa: F811
    ana = login(client())
    bot = new_bot(ana)
    with database() as conn:
        event = conn.execute(
            """WITH c AS (INSERT INTO conversations (id, company_id, user_id, bot_id)
                   SELECT gen_random_uuid(), company_id, user_id, id FROM bots WHERE id = %s RETURNING id),
               w AS (INSERT INTO watches (conversation_id, source, what) SELECT id, 'inbox', 'Pedidos' FROM c RETURNING id)
               INSERT INTO watch_events (watch_id, external_id, sender, subject, status, draft)
               SELECT id, '1', 'Maria', 'Orçamento', 'urgent', 'Oi, Maria!' FROM w RETURNING id""", (bot,),
        ).fetchone()["id"]
        conn.commit()
    [item] = inbox(ana)["items"]
    assert (item["customer"], item["body"], item["editable"]) == ("Maria", "Oi, Maria!", True)
    assert decide(ana, item, "edit", "Oi, Maria, tudo bem?").json()["status"] == "resolved"
    assert decide(ana, item).status_code == 409
    with database() as conn:
        assert conn.execute("SELECT edited FROM approval_edits WHERE watch_event_id = %s", (event,)
                            ).fetchone()["edited"] == "Oi, Maria, tudo bem?"


def test_routine_and_watch_start_only_after_the_ok(database):  # noqa: F811
    ana = login(client())
    bot = new_bot(ana)
    routine, vigia = suggest(ana, bot, NEWS), suggest(ana, bot, LEADS)
    items = inbox(ana)["items"]
    assert [item["id"] for item in items] == [f"rotina-{routine['id']}", f"vigia-{vigia['id']}"]
    assert items[0]["body"] == NEWS and "todo dia às 08:00" in items[0]["title"]
    assert ana.get("/api/routines").json() == [] and ana.get("/api/watches").json()["watches"] == []
    assert decide(ana, items[0], "edit", "Outra").status_code == 422
    assert decide(ana, items[0]).json()["status"] == "approved"
    assert decide(ana, items[1], "reject").json()["status"] == "rejected"
    assert len(ana.get("/api/routines").json()) == 1 and ana.get("/api/watches").json()["watches"] == []
    assert inbox(ana)["total"] == 0
    # Quem toca depois, na caixa ou no cartão, recebe o estado de agora.
    assert "aprovado" in decide(ana, items[0], "reject").json()["detail"]
    assert "recusado" in decide(ana, items[1]).json()["detail"]
    assert ana.post(f"/api/watch-proposals/{vigia['id']}/confirm").status_code == 409


def test_recheck_can_be_scheduled_or_refused(database):  # noqa: F811
    ana = login(client())
    first = propose(ana)
    [item] = inbox(ana)["items"]
    assert item["id"] == f"checagem-{first}" and item["run_at"]
    assert decide(ana, item, "reject").json()["status"] == "rejected"
    assert inbox(ana)["total"] == 0 and decide(ana, item).status_code == 409
    # O botão do cartão antigo não agenda o que foi recusado.
    assert ana.post(f"/api/proposals/{first}/confirm").status_code == 404
    propose(ana)
    [item] = inbox(ana)["items"]
    assert decide(ana, item).json()["status"] == "approved"
    assert [task["status"] for task in ana.get("/api/tasks").json()] == ["pending"]
    assert decide(ana, item).status_code == 409


def test_proposals_stay_private_and_old_ones_leave_the_queue(database):  # noqa: F811
    member()
    with client() as ana, client() as colleague:
        login(ana)
        login(colleague, "colega@demo.local")
        card = suggest(ana, new_bot(ana), NEWS)
        propose(ana)
        items = inbox(ana)["items"]
        assert len(items) == 2 and inbox(colleague)["total"] == 0
        assert [decide(colleague, item).status_code for item in items] == [404, 404]
        for broken in ("rotina-x", "vigia-99999999999999999999", "checagem-1"):
            assert decide(ana, {"id": broken}).status_code == 404
        with database() as conn:
            conn.execute("UPDATE messages SET created_at = created_at - interval '8 days' WHERE id = %s", (card["id"],))
            conn.commit()
        assert [item["action"] for item in inbox(ana)["items"]] == ["recheck"]


@pytest.fixture
def phone(database, monkeypatch):  # noqa: F811
    sent = []
    monkeypatch.setattr(push, "settings", lambda: push.Settings("k", "k", "k"))
    monkeypatch.setattr(push, "deliver", lambda subscription, payload, _: sent.append(payload) or 201)
    with database() as conn:
        conn.execute("""INSERT INTO push_subscriptions (endpoint, user_id, public_key, p256dh, auth)
            SELECT 'https://push.test/ana', id, 'k', 'p', 'a' FROM users WHERE email = 'ana@demo.local'""")
        conn.commit()

    def deliver():
        with database() as conn:
            while push.process_delivery(conn):
                pass
        return [payload for payload in sent if payload["kind"] == "approval"]
    return deliver


def test_push_opens_the_item_and_groups_what_can_wait(database, phone):  # noqa: F811
    ana = login(client())
    bot = new_bot(ana)
    delegate(ana, bot)
    [first] = phone()
    assert first["item"] == inbox(ana)["items"][0]["id"] and "precisa do seu OK" in first["title"]
    delegate(ana, bot)
    delegate(ana, bot)
    assert len(phone()) == 1
    with database() as conn:
        conn.execute("UPDATE push_subscriptions SET approvals_sent_at = clock_timestamp() - interval '31 minutes'")
        conn.execute("UPDATE push_deliveries SET next_attempt = clock_timestamp()")
        conn.commit()
    sent = phone()
    assert len(sent) == 2 and sent[1]["item"] is None and sent[1]["body"].startswith("2 pedidos")


def test_push_skips_what_was_already_decided(database, phone):  # noqa: F811
    ana = login(client())
    delegate(ana, new_bot(ana))
    decide(ana, inbox(ana)["items"][0], "reject")
    assert phone() == []


def test_blocked_bot_is_never_held_back(database, phone, shop):  # noqa: F811
    ana = login(client())
    bot = new_bot(ana)
    delegate(ana, bot)
    assert len(phone()) == 1
    ask(ana, bot, "Veja as conversas novas", plugins=["whatsapp"], agent=True)
    drain(database)
    assert len(phone()) == 2
