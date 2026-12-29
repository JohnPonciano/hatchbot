"""Metas: ritmo honesto, criação só pela pessoa, conferência que só lê e isolamento entre donos."""

from datetime import date, datetime, timedelta, timezone
from uuid import UUID

import pytest

from app import goals
from app.providers import Reply, ToolSpec, UseTool, available_actions
from tests.test_events import chat, make_bot
from tests.test_flow import client, database, login  # noqa: F401
from tests.test_flow import pytestmark as needs_database
from tests.test_mcp import FakeMcp, add_server, server  # noqa: F401

NOON = datetime(2026, 1, 15, 15, tzinfo=timezone.utc)


def row(**changes):
    return {"id": 1, "title": "Faturar", "unit": "R$", "bot_id": None, "bot_name": None, "routine_id": None,
            "start_value": 0, "target": 30000, "current_value": 12400, "measured_at": NOON, "measured_by": "você",
            "source": "", "next_step": "", "starts_on": date(2026, 1, 1), "due_on": date(2026, 1, 31), **changes}


def state(now=NOON, late=10, **changes):
    return goals.describe(row(**changes), late, now)["state"]


def test_pace_compares_the_number_with_the_day_it_was_measured():
    seen = goals.describe(row(), 10, NOON)
    assert seen["state"] == "behind" and seen["behind_text"] == "R$ 1.600" and seen["current_text"] == "R$ 12.400"
    assert state(late=5) == "late"
    # Dez dias sem medir não viram atraso: a comparação segue no dia da medição.
    assert state(now=NOON + timedelta(days=10)) == "behind"
    assert state(current_value=14000) == "on_track"
    assert state(current_value=30000) == "reached"
    assert state(current_value=None, measured_at=None) == "unmeasured"
    assert state(now=datetime(2026, 2, 1, 15, tzinfo=timezone.utc)) == "ended"
    assert state(now=datetime(2025, 12, 30, 15, tzinfo=timezone.utc)) == "soon"
    # Meta de baixar: de 40 para 10 minutos.
    assert state(start_value=40, target=10, current_value=9) == "reached"
    assert state(start_value=40, target=10, current_value=38) == "late"


def test_first_check_is_the_next_monday_at_eight():
    thursday = datetime(2026, 1, 15, 15, tzinfo=timezone.utc)
    assert goals.next_monday(thursday).isoformat() == "2026-01-19T08:00:00-03:00"
    monday_after = datetime(2026, 1, 19, 11, 1, tzinfo=timezone.utc)
    assert goals.next_monday(monday_after).isoformat() == "2026-01-26T08:00:00-03:00"
    assert goals.next_monday(datetime(2026, 1, 19, 10, tzinfo=timezone.utc)).isoformat() == "2026-01-19T08:00:00-03:00"


def due(days=30):
    return (goals.today() + timedelta(days=days)).isoformat()


@needs_database
def test_bot_proposes_and_only_the_person_creates(database):  # noqa: F811
    with client() as browser:
        login(browser)
        bot_id = make_bot(browser, "Bia")
        ask = f"usa meta propor title=Vendas target=30000 due={due()} unit=R$ source=Planilha"
        assert browser.post("/api/chat", json={"content": ask, "bot_id": bot_id}).status_code == 204
        card = next(m for m in chat(browser, bot_id) if (m["payload"] or {}).get("action") == "goal_proposal")
        assert browser.get("/api/goals").json() == [] and browser.get("/api/routines").json() == []

        # A pessoa ajusta o alvo no cartão antes de criar.
        body = {**card["payload"]["goal"], "target": 25000, "bot_id": bot_id, "message_id": card["id"]}
        made = browser.post("/api/goals", json=body)
        assert made.status_code == 201, made.text
        goal = made.json()
        assert goal["target"] == 25000 and goal["checked"] and goal["state"] == "unmeasured"
        assert browser.post("/api/goals", json=body).status_code == 409
        routine = browser.get("/api/routines").json()[0]
        assert routine["interval_minutes"] == 10080 and "Planilha" in routine["goal"]

        number = browser.post(f"/api/goals/{goal['id']}/number", json={"current": 26000}).json()
        assert number["state"] == "reached" and number["measured_by"] == "você"
        edited = browser.put(f"/api/goals/{goal['id']}", json={
            "title": "Vendas de janeiro", "target": 40000, "due": due(40), "source": "", "bot_id": bot_id})
        assert edited.status_code == 200, edited.text
        # Sem fonte não há o que conferir: a rotina sai junto.
        assert not edited.json()["checked"] and browser.get("/api/routines").json() == []
        assert browser.delete(f"/api/goals/{goal['id']}").status_code == 204
        assert browser.get("/api/goals").json() == []


@needs_database
def test_goals_never_leak_to_another_owner(database):  # noqa: F811
    body = {"title": "Vender mais", "target": 10, "due": due()}
    with client() as ana, client() as bruno:
        login(ana)
        login(bruno, "bruno@demo.local")
        goal = ana.post("/api/goals", json=body).json()["id"]
        theirs = make_bot(ana, "Bia")
        assert bruno.get("/api/goals").json() == []
        assert bruno.post(f"/api/goals/{goal}/number", json={"current": 1}).status_code == 404
        assert bruno.put(f"/api/goals/{goal}", json=body).status_code == 404
        assert bruno.delete(f"/api/goals/{goal}").status_code == 404
        assert bruno.post("/api/goals", json={**body, "bot_id": theirs}).status_code == 404
        assert ana.post("/api/goals", json={**body, "due": "2020-01-01"}).status_code == 422
        assert ana.post("/api/goals", json={**body, "target": 0}).status_code == 422
        assert ana.get("/api/goals").json()[0]["current"] is None


@needs_database
def test_tools_cost_nothing_outside_the_subject(database):  # noqa: F811
    with database() as conn:
        user = conn.execute("SELECT id, company_id FROM users WHERE email = 'ana@demo.local'").fetchone()
        assert goals.specs(conn, user["company_id"], user["id"], "Qual o horário da loja?") == []
        names = [spec.name for spec in goals.specs(conn, user["company_id"], user["id"], "Quero vender mais em janeiro")]
        assert names == ["meta_propor", "avisos_ajustar"]


@needs_database
def test_weekly_check_reads_records_and_cannot_change_anything(database, monkeypatch):  # noqa: F811
    from app import jobs
    from tests.test_routines import work

    offered, ran = [], []
    sheet = ToolSpec(server="Google", name="planilha_ler", read_only=True)
    send = ToolSpec(server="Loja", name="mandar_mensagem", read_only=False)
    real = jobs.chat_tools

    def fake_tools(*args, **kwargs):
        hooks = real(*args, **kwargs)
        hooks.specs = lambda _bot: [sheet, send]
        hooks.run = lambda _bot, decision, _name: ran.append(decision.tool) or goals.outcome(decision, "Total: 12400")
        return hooks

    plan = iter([UseTool(server="Loja", tool="mandar_mensagem"), UseTool(server="Google", tool="planilha_ler"),
                 UseTool(server="ZaiZai", tool="meta_atualizar", arguments={"current": 12400, "next_step": "Chamar 8 clientes"}),
                 Reply(text="Conferi.")])

    def choose(_self, context):
        offered.append([tool.name for tool in context.tools])
        # O modelo de verdade só chama o que esta lista oferece.
        assert ("use_tool" in available_actions(context)) == bool(context.tools)
        return next(plan)

    monkeypatch.setattr(jobs, "chat_tools", fake_tools)
    monkeypatch.setattr("app.providers.MockProvider.choose", choose)
    with client() as browser:
        login(browser)
        bot_id = make_bot(browser, "Bia")
        goal = browser.post("/api/goals", json={
            "title": "Vendas", "target": 30000, "due": due(), "source": "Planilha", "bot_id": bot_id}).json()
        with database() as conn:
            conn.execute("UPDATE routines SET next_run_at = clock_timestamp()")
        work(database)
        seen = browser.get("/api/goals").json()[0]
        assert seen["id"] == goal["id"] and seen["current"] == 12400 and seen["measured_by"] == "Bia"
        assert seen["next_step"] == "Chamar 8 clientes"
        assert all(names == ["meta_atualizar", "planilha_ler"] for names in offered if names), offered
        assert ran == ["planilha_ler"]
        # O resultado fica no cartão da rotina. Quem chama a pessoa é o aviso do dia.
        assert all(message["kind"] != "text" or message["content"] != "Conferi." for message in chat(browser, bot_id))


@needs_database
def test_check_reaches_sources_hidden_behind_the_tool_search(database, server, monkeypatch):  # noqa: F811
    from app import jobs
    from app.integrations import IntegrationOwner
    from app.providers import BotProfile
    from tests import test_mcp

    monkeypatch.setattr(test_mcp, "TOOLS", [
        *({"name": f"mudar_{n}", "inputSchema": {"type": "object"}} for n in range(10)),
        *({"name": f"ler_{n}", "inputSchema": {"type": "object"}, "annotations": {"readOnlyHint": True}} for n in range(30)),
        {"name": "caixa_total", "description": "Total do Caixa.", "inputSchema": {"type": "object"},
         "annotations": {"readOnlyHint": True}}])
    with client() as browser:
        login(browser)
        bot_id = make_bot(browser, "Bia")
        browser.post(f"/api/bots/{bot_id}/mcp", json={"server_ids": [add_server(browser, server).json()["id"]]})
        browser.post("/api/chat", json={"content": "oi", "bot_id": bot_id})
        goal = browser.post("/api/goals", json={"title": "Vendas", "target": 10, "due": due(), "source": "Caixa"}).json()
        with database() as conn:
            row = conn.execute("SELECT id, company_id, user_id FROM bots WHERE id = %s", (bot_id,)).fetchone()
            conversation = conn.execute("SELECT id FROM conversations WHERE bot_id = %s", (bot_id,)).fetchone()["id"]
            conn.commit()
            owner, bot = IntegrationOwner(row["company_id"], row["user_id"]), BotProfile(name="Bia", focus="custom", tone="friendly", instructions="")
            full = goals.one(conn, owner.company_id, owner.user_id, UUID(goal["id"]))
            hooks = goals.check_hooks(conn, owner, row["id"], full, lambda allow: jobs.chat_tools(
                conn, owner, allow, conversation, {id(bot): row["id"]}))
            names = [spec.name for spec in hooks.specs(bot)]
            assert names[:2] == ["meta_atualizar", "caixa_total"] and len(names) == 25
            assert not any(name.startswith("mudar") for name in names)
            assert not hooks.run(bot, UseTool(server="Loja", tool="caixa_total"), "Bia").error
            assert hooks.run(bot, UseTool(server="Loja", tool="mudar_1"), "Bia").error
        assert [name for name, _ in FakeMcp.calls] == ["caixa_total"]


@pytest.mark.parametrize("value, unit, text", [
    (12400, "R$", "R$ 12.400"), (1234.5, "R$", "R$ 1.234,50"), (12, "%", "12%"), (6, "avaliações", "6 avaliações")])
def test_numbers_read_like_brazilian_portuguese(value, unit, text):
    assert goals.amount(value, unit) == text
