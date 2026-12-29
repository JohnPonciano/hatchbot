"""Acompanhamento com freio e memória por cliente: limites, paradas, aprovação e apagar de verdade."""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from app import customers, followups, manifest, sends
from app.customer_tools import specs
from tests.test_access import decide, drain, last_card
from tests.test_agent import needs_database, new_bot
from tests.test_flow import client, database, login  # noqa: F401
from tests.test_whatsapp_send import messages, phone, said  # noqa: F401

pytestmark = needs_database
SP = ZoneInfo("America/Sao_Paulo")
FIRST, SECOND = "Oi Maria, tudo bem? Sua mensalidade venceu. Quer a segunda via?", "Oi Maria, conseguiu ver a mensalidade?"


def workday(plus=0):
    """Um meio-dia útil a partir de hoje: os testes não dependem da hora em que rodam."""
    day = datetime.now(SP).replace(hour=12, minute=0, second=0, microsecond=0) + timedelta(days=1 + plus)
    return day + timedelta(days=1) if day.weekday() == 6 else day


CLOCK = {}


def chat_of(inbound="false_1", waiting=(), empty=False, **extra):
    return {"ok": True, "status": "open", "chat": "Maria Silva", "exact": True,
            "seen": {"empty": empty, "inbound": inbound, "waiting": list(waiting)}, **extra}


def follow(ana, bot, **changes):
    return ana.post("/api/followups", json={"customer": "Maria Silva", "kind": "payment", "texts": [FIRST, SECOND],
                                            "bot_id": bot, **changes})


def tick(database, now=None):  # noqa: F811
    CLOCK["now"] = now or workday()
    with database() as conn:
        fired = followups.run_due(conn, True, now or workday())
    drain(database)
    return fired


def rewind(database):  # noqa: F811
    """Como se os dias tivessem passado: os prazos vencem e os envios ficam velhos."""
    with database() as conn, conn.transaction():
        conn.execute("UPDATE followups SET next_at = next_at - interval '8 days', fired_at = fired_at - interval '8 days',"
                     " sent_at = sent_at - interval '8 days'")
        conn.execute("UPDATE message_sends SET created_at = created_at - interval '8 days'")


def state(ana, name="Maria Silva"):
    return next(item for item in ana.get("/api/customers").json()["items"] if item["name"] == name)["followups"][0]


@pytest.fixture
def ready(database, phone, monkeypatch):  # noqa: F811
    CLOCK["now"] = workday()
    monkeypatch.setattr(followups, "clock", lambda: CLOCK["now"])
    phone.opens = chat_of()
    ana = login(client())
    return ana, new_bot(ana, "Cora")


def test_asks_first_sends_once_and_waits_the_interval(database, phone, ready):  # noqa: F811
    ana, bot = ready
    assert follow(ana, bot).status_code == 204
    assert tick(database) and phone.sent == [] and phone.contexts == []
    card = last_card(ana, bot)["payload"]
    assert (card["draft"], card["step"]) == (FIRST, "Enviar para Maria Silva no WhatsApp")
    # Com o cartão aberto, não aparece outro.
    assert not tick(database, workday(2)) and state(ana)["waiting"] is True
    decide(ana, last_card(ana, bot))
    drain(database)
    assert phone.sent == [("Maria Silva", FIRST)] and phone.contexts == []
    assert state(ana)["attempts"] == 1 and "(1 de 2)" in said(ana, bot)
    # O dia seguinte ainda é cedo. Depois do intervalo vai o segundo texto, e acaba.
    assert not tick(database, workday(1)) and len(phone.sent) == 1
    rewind(database)
    assert tick(database)
    decide(ana, last_card(ana, bot))
    drain(database)
    assert phone.sent[1:] == [("Maria Silva", SECOND)] and state(ana)["status"] == "done"
    rewind(database)
    assert not tick(database) and len(phone.sent) == 2


@pytest.mark.parametrize(("seen", "reason"), [
    (chat_of("false_2", ["oi, vou ver"]), "Respondeu"),
    # Respondeu e a loja já escreveu depois: a última não é dele, mas houve resposta.
    (chat_of("false_2"), "Respondeu"),
    (chat_of("false_2", ["Já paguei ontem"]), "Disse que já pagou"),
    (chat_of("false_2", ["Não me mande mais mensagem"]), "Pediu para não receber mais"),
])
def test_stops_when_the_customer_answers(database, phone, ready, seen, reason):  # noqa: F811
    ana, bot = ready
    follow(ana, bot)
    tick(database)
    # A resposta chega entre o cartão e o OK: a conferência antes de enviar pega.
    phone.opens = seen
    decide(ana, last_card(ana, bot))
    drain(database)
    assert phone.sent == [] and (state(ana)["status"], state(ana)["stop_reason"]) == ("stopped", reason)
    assert ana.get("/api/approvals/inbox/sends").json()["items"][0]["status"] == "failed"
    rewind(database)
    assert not tick(database)
    again = follow(ana, bot, texts=["Oi Maria, tudo certo por aí?"])
    assert again.status_code == (409 if "não receber" in reason else 204)


@pytest.mark.parametrize(("kind", "seen", "reason"), [
    ("payment", chat_of("", empty=True), "Não há conversa anterior"),
    ("back", chat_of("false_1", ["Quanto custa?"]), "Está esperando resposta"),
])
def test_first_look_can_stop_too(database, phone, ready, kind, seen, reason):  # noqa: F811
    ana, bot = ready
    phone.opens = seen
    follow(ana, bot, kind=kind)
    tick(database)
    assert state(ana)["stop_reason"] == reason and phone.sent == []


def test_unread_chat_state_never_sends_and_gives_up(database, phone, ready):  # noqa: F811
    ana, bot = ready
    phone.opens = chat_of(seen=None)
    with database() as conn, conn.transaction():
        conn.execute("UPDATE bots SET autonomy = 'notify' WHERE id = %s", (bot,))
    follow(ana, bot)
    for _ in range(3):
        assert tick(database)
        rewind(database)
    assert not tick(database) and phone.sent == []
    assert state(ana)["stop_reason"] == "Não consegui abrir a conversa"


def test_autonomy_sends_alone_but_keeps_every_brake(database, phone, ready):  # noqa: F811
    ana, bot = ready
    with database() as conn, conn.transaction():
        conn.execute("UPDATE bots SET autonomy = 'notify' WHERE id = %s", (bot,))
    follow(ana, bot)
    follow(ana, bot, kind="review", texts=["Maria, que bom que gostou do corte!"])
    assert tick(database) and phone.sent == [("Maria Silva", FIRST)]
    # Outro motivo, mesma pessoa: espera o intervalo dela.
    assert not tick(database, datetime.now(SP).replace(hour=12) + timedelta(hours=1)) and len(phone.sent) == 1


def test_hours_spacing_and_daily_limit(database, phone, ready):  # noqa: F811
    ana, bot = ready
    noon = workday()
    names = ["Ana Lima", "Bia Reis", "Caio Melo"]
    for index, name in enumerate(names):
        assert follow(ana, bot, customer=name, texts=[f"Oi {name}, assunto {['do corte', 'da pintura', 'da barba'][index]}"]).status_code == 204
    assert ana.put("/api/customers/settings", json={"keep_days": 90, "daily": 2}).status_code == 204
    night = noon.replace(hour=20)
    sunday = noon + timedelta(days=(6 - noon.weekday()) % 7)
    assert not tick(database, night) and not tick(database, sunday)
    assert tick(database, noon)
    # Rajada não: o próximo cliente espera, e o terceiro passa do limite do dia.
    assert not tick(database, noon + timedelta(minutes=5))
    assert tick(database, noon + timedelta(minutes=11))
    assert not tick(database, noon + timedelta(minutes=30))
    assert phone.sent == []


def test_daily_limit_holds_after_the_approval(database, phone, ready):  # noqa: F811
    ana, bot = ready
    follow(ana, bot)
    tick(database)
    with database() as conn, conn.transaction():
        for _ in range(10):
            manifest.take(conn, conn.execute("SELECT company_id FROM bots WHERE id = %s", (bot,)).fetchone()["company_id"], followups.TOOL)
    decide(ana, last_card(ana, bot))
    drain(database)
    assert phone.sent == [] and "limite de acompanhamentos" in said(ana, bot) and state(ana)["attempts"] == 0


def approve_late(database, ana, bot, now):  # noqa: F811
    CLOCK["now"] = now
    decide(ana, last_card(ana, bot))
    drain(database)


def sweep(database):  # noqa: F811
    with database() as conn, conn.transaction():
        conn.execute("UPDATE message_sends SET updated_at = updated_at - interval '1 hour'")
    with database() as conn:
        sends.sweep(conn, 1e12)


def test_late_approval_waits_for_the_hours_and_is_used_once(database, phone, ready):  # noqa: F811
    ana, bot = ready
    follow(ana, bot, texts=[FIRST])
    tick(database)
    approve_late(database, ana, bot, workday().replace(hour=20))
    sweep(database)
    assert phone.sent == [] and "aprovação continua valendo" in said(ana, bot) and state(ana)["attempts"] == 0
    # No horário, sai o texto aprovado, sem pedir de novo e com o nome de quem aprovou.
    assert tick(database, workday(1)) and phone.sent == [("Maria Silva", FIRST)]
    log = ana.get("/api/approvals/inbox/sends").json()["items"]
    assert [(item["status"], item["approved_by"]) for item in log] == [("sent", "Ana")] and state(ana)["status"] == "done"


def test_waiting_approval_dies_with_the_followup_or_the_answer(database, phone, ready):  # noqa: F811
    ana, bot = ready
    for ends in ("stop", "answer"):
        phone.opens = chat_of()
        follow(ana, bot, texts=[f"{FIRST} {ends}"])
        tick(database)
        approve_late(database, ana, bot, workday().replace(hour=20))
        if ends == "stop":
            ana.post(f"/api/followups/{state(ana)['id']}/stop", json={"reason": "paid"})
        else:
            phone.opens = chat_of("false_9", ["oi"])
            tick(database, workday(1))
        assert phone.sent == [] and ana.get("/api/approvals/inbox/sends").json()["items"][0]["status"] == "failed"
        rewind(database)


def test_approvals_accepted_together_still_go_one_at_a_time(database, phone, ready):  # noqa: F811
    ana, bot = ready
    other = new_bot(ana, "Rui")
    noon = workday()
    follow(ana, bot)
    tick(database, noon)
    phone.opens = {**chat_of(), "chat": "Bia Reis"}
    follow(ana, other, customer="Bia Reis", texts=["Oi Bia, tudo certo com a pintura?"])
    tick(database, noon + timedelta(minutes=11))
    approve_late(database, ana, other, noon + timedelta(minutes=30))
    phone.opens = chat_of()
    approve_late(database, ana, bot, noon + timedelta(minutes=30))
    assert [name for name, _ in phone.sent] == ["Bia Reis"] and "outro cliente acabou" in said(ana, bot)
    assert not tick(database, noon + timedelta(minutes=35))
    assert tick(database, noon + timedelta(minutes=41)) and [name for name, _ in phone.sent] == ["Bia Reis", "Maria Silva"]


def test_crash_in_the_last_delivery_stops_without_sending_again(database, phone, ready):  # noqa: F811
    ana, bot = ready
    follow(ana, bot, texts=[FIRST])
    with database() as conn, conn.transaction():
        conn.execute("UPDATE followups SET attempts = 1")
    assert not tick(database) and phone.sent == []
    assert state(ana)["stop_reason"] == followups.LOST and "não reenvio" in said(ana, bot)


def test_no_mass_sending_and_no_placeholders(database, ready):  # noqa: F811
    ana, bot = ready
    follow(ana, bot, texts=["Oi Maria, sumiu! Volta aqui."])
    same = follow(ana, bot, customer="Joana Dias", texts=["Oi Joana, sumiu! Volta aqui."])
    assert same.status_code == 422 and "igual ao de outro cliente" in same.json()["detail"]
    assert "colchetes" in follow(ana, bot, customer="Leo Paz", texts=["Oi Leo, faltam [valor]"]).json()["detail"]
    assert follow(ana, bot).status_code == 409
    assert follow(ana, bot, customer="Leo Paz", texts=["Oi Leo, tudo certo?"] * 2).status_code == 422
    assert follow(ana, bot, customer="Leo Paz", kind="back", texts=["Oi Leo, um texto", "Outro texto aqui", "E mais um texto"]).status_code == 422


def test_refusing_the_card_or_stopping_ends_it(database, phone, ready):  # noqa: F811
    ana, bot = ready
    follow(ana, bot)
    tick(database)
    decide(ana, last_card(ana, bot), "reject")
    assert state(ana)["stop_reason"] == "Você não autorizou"
    follow(ana, bot)
    rewind(database)
    tick(database)
    item = state(ana)
    assert ana.post(f"/api/followups/{item['id']}/stop", json={"reason": "paid"}).status_code == 204
    # O cartão que estava aberto fecha: um toque atrasado não envia.
    assert last_card(ana, bot)["payload"]["status"] == "rejected"
    assert state(ana)["stop_reason"] == "O pagamento entrou" and phone.sent == []
    assert login(client(), "bruno@demo.local").post(f"/api/followups/{item['id']}/stop", json={"reason": "paid"}).status_code == 404


def send(ana, bot, text):
    assert ana.post("/api/chat", json={"content": text, "bot_id": bot}).status_code == 204


def test_bot_only_proposes_and_never_with_an_invented_price(database, ready):  # noqa: F811
    ana, bot = ready
    send(ana, bot, "usa acompanhamento_propor customer=Maria kind=payment message=Oi_Maria_sua_conta_venceu")
    proposal = next(m for m in messages(ana, bot) if (m["payload"] or {}).get("action") == "followup_proposal")
    assert ana.get("/api/customers").json()["items"] == []
    body = {key: proposal["payload"][key] for key in ("customer", "kind", "texts", "starts", "bot_id")}
    accepted = ana.post("/api/followups", json={**body, "message_id": proposal["id"]})
    assert accepted.status_code == 204 and state(ana, "Maria")["status"] == "active"
    assert ana.post("/api/followups", json={**body, "message_id": proposal["id"]}).status_code == 409


def test_price_and_discount_need_a_source(database, ready):  # noqa: F811
    from uuid import UUID

    from app.customer_tools import check_facts

    ana, bot = ready
    send(ana, bot, "A Maria deve R$ 120")
    with database() as conn, conn.transaction():
        row = conn.execute("SELECT id, company_id, user_id FROM conversations WHERE bot_id = %s", (bot,)).fetchone()

        def check(text):
            check_facts(conn, row["company_id"], row["user_id"], row["id"], UUID(bot), [text])

        check("Oi Maria, são R$ 120 da mensalidade.")
        for text in ("Oi Maria, são R$ 130 da mensalidade.", "Oi Maria, te dou um desconto se pagar hoje."):
            with pytest.raises(customers.CustomerError):
                check(text)


def owner(conn, bot):
    row = conn.execute("SELECT company_id, user_id FROM bots WHERE id = %s", (bot,)).fetchone()
    return row["company_id"], row["user_id"]


def known(conn, who, text):
    return " ".join(spec.description for spec in specs(conn, *who, text))


def test_memory_of_a_customer_is_scoped_and_really_goes_away(database, ready):  # noqa: F811
    ana, bot = ready
    bruno = login(client(), "bruno@demo.local")
    other = new_bot(bruno, "Rui")
    send(ana, bot, "Lembra: usa cliente_anotar do cliente: customer=Maria fact=prefere_tarde")
    follow(ana, bot, customer="Maria")
    tick(database)
    with database() as conn:
        with conn.transaction():
            mine, theirs = owner(conn, bot), owner(conn, other)
            conn.execute("INSERT INTO bot_memories (company_id, user_id, saved_by, content) VALUES (%s, %s, 'Cora', 'Maria paga no dia 10'),"
                         " (%s, %s, 'Cora', 'Mariana cuida do caixa')", (*mine, *mine))
        assert "prefere_tarde" in known(conn, mine, "o que a maria prefere?")
        # Só quando é citada, e nunca para outro dono.
        assert "prefere_tarde" not in known(conn, mine, "fala dos clientes")
        assert "prefere_tarde" not in known(conn, theirs, "o que a maria prefere, cliente?")
    item = ana.get("/api/customers").json()["items"][0]
    assert [m["content"] for m in item["mentions"]] == ["Maria paga no dia 10"]
    assert bruno.get("/api/customers").json()["items"] == []
    assert bruno.post(f"/api/customers/{item['id']}/forget", json={}).status_code == 404
    gone = ana.post(f"/api/customers/{item['id']}/forget", json={"memories": [m["id"] for m in item["mentions"]]})
    assert gone.status_code == 204 and ana.get("/api/customers").json()["items"] == []
    with database() as conn:
        assert "prefere_tarde" not in known(conn, mine, "o que a maria prefere, cliente?")
        with conn.transaction():
            left = conn.execute("""SELECT (SELECT count(*) FROM customer_notes) + (SELECT count(*) FROM followups) AS n,
                                   array(SELECT content FROM bot_memories WHERE user_id = %s) AS general""", (mine[1],)).fetchone()
    assert left["n"] == 0 and left["general"] == ["Mariana cuida do caixa"]
    # A aprovação que esperava fecha junto.
    assert last_card(ana, bot)["payload"]["status"] == "rejected"


def test_notes_need_a_request_and_refuse_documents(database, ready):  # noqa: F811
    from app import customer_tools
    from app.providers import UseTool

    ana, bot = ready
    send(ana, bot, "oi")
    with database() as conn:
        with conn.transaction():
            row = conn.execute("SELECT id, company_id, user_id FROM conversations WHERE bot_id = %s", (bot,)).fetchone()

        def note(fact, asked):
            return customer_tools.run(conn, row["company_id"], row["user_id"], row["id"], bot, "Cora", UseTool(
                action="use_tool", server="ZaiZai", tool=customer_tools.NOTE, arguments={"customer": "Maria", "fact": fact}),
                asked, lambda: None)

        assert "não pediu" in note("gosta de azul", "a Maria gosta de azul").result
        assert "senha ou documento" in note("CPF 123.456.789-09", "anota o CPF da Maria").result
        assert ana.get("/api/customers").json()["items"] == []
        assert not note("gosta de azul", "lembra que a Maria gosta de azul").error


def test_retention_and_company_wide_delete(database, ready):  # noqa: F811
    ana, bot = ready
    with database() as conn, conn.transaction():
        who = owner(conn, bot)
        customers.note(conn, *who, "Maria", "gosta de azul", "Cora")
        customers.note(conn, *who, "João", "vem às sextas", "Cora")
        conn.execute("UPDATE customers SET created_at = created_at - interval '40 days'")
        conn.execute("UPDATE customer_notes SET created_at = created_at - interval '40 days' WHERE content LIKE 'gosta%'")
    assert ana.put("/api/customers/settings", json={"keep_days": 30, "daily": 5}).status_code == 204
    # Some da consulta na hora e do banco na limpeza.
    listed = {item["name"]: len(item["notes"]) for item in ana.get("/api/customers").json()["items"]}
    assert listed == {"João": 1, "Maria": 0}
    with database() as conn:
        with conn.transaction():
            customers.expire(conn)
        with conn.transaction():
            assert [row["name"] for row in conn.execute("SELECT name FROM customers").fetchall()] == ["João"]
    assert ana.delete("/api/customers?everyone=true").status_code == 204
    assert ana.get("/api/customers").json()["everyone"] == 0


def test_optout_survives_forgetting_and_can_be_undone(database, ready):  # noqa: F811
    ana, bot = ready
    follow(ana, bot)
    ana.post(f"/api/followups/{state(ana)['id']}/stop", json={"reason": "optout"})
    item = ana.get("/api/customers").json()["items"][0]
    assert item["blocked"] is True
    ana.post(f"/api/customers/{item['id']}/forget", json={})
    assert follow(ana, bot).status_code == 409
    with database() as conn, conn.transaction():
        customers.note(conn, *owner(conn, bot), "Maria Silva", "voltou a falar", "Cora")
    again = ana.get("/api/customers").json()["items"][0]
    assert ana.post(f"/api/customers/{again['id']}/allow").status_code == 204 and follow(ana, bot).status_code == 204


@pytest.mark.parametrize(("text", "stops"), [
    ("para de me mandar mensagem", True), ("Não quero mais receber", True), ("PARE", True), ("me tira da lista", True),
    ("Pode me mandar o pix?", False), ("vou parar aí amanhã", False), ("não mandei o comprovante", False),
])
def test_what_counts_as_asking_to_stop(text, stops):
    from app.providers import normalize

    assert bool(followups.STOP_ASKED.search(normalize(text))) is stops


@pytest.mark.parametrize(("text", "paid"), [("já paguei", True), ("Pix feito!", True), ("ainda não paguei", False), ("não está pago?", False)])
def test_what_counts_as_paid(text, paid):
    from app.providers import normalize

    assert bool(followups.PAID.search(normalize(text))) is paid
