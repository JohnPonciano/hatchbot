"""Motor dos bots: recuperar de erro, dividir trabalho e continuar enquanto avança."""

import threading
import time

import psycopg
import pytest

from app import agent, chat, jobs, subagents
from app.providers import (
    BotProfile,
    Browse,
    Builtin,
    BuiltinResult,
    ChatContext,
    Delegate,
    GoTo,
    Misstep,
    MockProvider,
    ProviderError,
    ReadPage,
    Remember,
    Reply,
    Source,
    Subagents,
    ToolResult,
    Wait,
    action_tools,
    available_actions,
    native_decision,
    parse_step,
)
from tests.test_agent import FakeBrowser, new_bot
from tests.test_flow import client, database, login  # noqa: F401
from tests.test_flow import pytestmark as needs_database
from tests.test_routines import work

PARTS = ["Levante o preço do fornecedor A", "Levante o preço do fornecedor B", "Levante o preço do fornecedor C"]


def start_task(ana, bot, goal="Escreva um resumo."):
    task = ana.post("/api/routines", json={
        "bot_id": bot, "goal": goal, "interval_minutes": 60, "action": "run_goal",
    }).json()
    assert ana.post(f"/api/routines/{task['id']}/run").status_code == 202


def card_and_answer(ana, bot):
    messages = ana.get("/api/chat", params={"bot_id": bot}).json()
    return messages[-2], messages[-1]


def company_is_locked(connect) -> bool:
    with connect() as other:
        try:
            other.execute("SELECT id FROM companies FOR NO KEY UPDATE NOWAIT").fetchall()
        except psycopg.errors.LockNotAvailable:
            return True
        finally:
            other.rollback()
    return False


def context(**kwargs) -> ChatContext:
    return ChatContext(**{"history": [], "recent_checks": [], "message": "Compare os três", **kwargs})


@needs_database
def test_background_task_frees_the_company_between_steps(database, monkeypatch):  # noqa: F811
    ana = login(client())
    start_task(ana, new_bot(ana))
    locked = []
    real = chat.builtin_card

    def between(*args, **kwargs):
        locked.append(company_is_locked(database))
        return real(*args, **kwargs)

    monkeypatch.setattr(MockProvider, "decide", lambda self, context: (
        Reply(text="Pronto.") if context.tool_results else Builtin(tool="code_interpreter", task="some")))
    monkeypatch.setattr(MockProvider, "run_builtin", lambda self, context: BuiltinResult(text="Deu 2."))
    monkeypatch.setattr(chat, "builtin_card", between)
    work(database)
    assert locked == [False]


@needs_database
def test_a_wrong_choice_is_explained_and_the_task_goes_on(database, monkeypatch):  # noqa: F811
    ana = login(client())
    bot = new_bot(ana)
    start_task(ana, bot)

    def decide(self, context):
        if not context.tool_results:
            return Delegate(teammate="Outro", task="Escreva um resumo.")
        assert "só pode consultar" in context.tool_results[-1].result
        return Reply(text="Resumo pronto.")

    monkeypatch.setattr(MockProvider, "decide", decide)
    work(database)
    card, answer = card_and_answer(ana, bot)
    assert card["payload"]["status"] == "done" and answer["content"] == "Resumo pronto."


@needs_database
def test_chat_survives_an_invalid_model_answer(database, monkeypatch):  # noqa: F811
    seen = []

    def decide(self, context):
        seen.append(context.last_step)
        if len(seen) < 3:
            raise Misstep("O provedor de IA retornou uma resposta fora do formato esperado.")
        return Reply(text="Agora foi.")

    monkeypatch.setattr(MockProvider, "decide", decide)
    ana = login(client())
    assert ana.post("/api/chat", json={"content": "Oi"}).status_code == 204
    assert ana.get("/api/chat").json()[-1]["content"] == "Agora foi."
    # Na última chance o bot só pode responder.
    assert seen == [False, False, True]


@needs_database
@pytest.mark.parametrize("found", [True, False])
def test_an_interrupted_task_delivers_what_it_found(database, monkeypatch, found):  # noqa: F811
    def decide(self, context):
        if context.tool_results:
            raise ProviderError("O provedor de IA está fora do ar.")
        return Builtin(tool="web_search", task="preço do café")

    def search(self, context):
        if not found:
            raise ProviderError("Busca fora do ar.")
        return BuiltinResult(text="O café custa R$ 20.", sources=[Source(url="https://example.com/cafe")])

    monkeypatch.setattr(MockProvider, "decide", decide)
    monkeypatch.setattr(MockProvider, "run_builtin", search)
    ana = login(client())
    bot = new_bot(ana)
    start_task(ana, bot, "Descubra o preço do café.")
    work(database)
    card, answer = card_and_answer(ana, bot)
    assert "fora do ar" in answer["content"]
    assert card["payload"]["status"] == ("partial" if found else "error")
    assert ("O café custa R$ 20." in answer["content"]) is found
    if found:
        assert answer["payload"]["sources"][0]["url"] == "https://example.com/cafe"


@needs_database
@pytest.mark.parametrize("origin", ["chat", "routine"])
def test_subagents_work_together_and_one_failure_is_reported(database, monkeypatch, origin):  # noqa: F811
    together = threading.Barrier(3, timeout=10)
    locked, answers = [], []

    def decide(self, context):
        if context.subagent:
            assert not context.history and context.message in PARTS
            if not context.tool_results:
                return Builtin(tool="web_search", task=context.message)
            return Reply(text=f"{context.message}: R$ 10")
        if not context.tool_results:
            return Subagents(tasks=PARTS)
        answers.append(context.tool_results[-1])
        return Reply(text="A é o mais barato.")

    def search(self, context):
        # Só passa se as três partes estiverem rodando ao mesmo tempo.
        together.wait()
        if context.task == PARTS[1]:
            raise RuntimeError("quebrou")
        if context.task == PARTS[0]:
            locked.append(company_is_locked(database))
        from app.usage import UsageEvent, record
        record(UsageEvent("mock", "simulado", 200, 1, 40_000, 4_000))
        return BuiltinResult(text="R$ 10", sources=[Source(url="https://example.com/" + context.task[-1])])

    monkeypatch.setattr(MockProvider, "decide", decide)
    monkeypatch.setattr(MockProvider, "run_builtin", search)
    ana = login(client())
    bot = new_bot(ana)
    if origin == "chat":
        # Em segundo plano, como em produção: o turno tem a própria conexão.
        monkeypatch.setenv("CHAT_BACKGROUND", "1")
        assert ana.post("/api/chat", json={"content": "Compare os três", "bot_id": bot}).status_code == 202
        limit = time.monotonic() + 15
        while ana.get("/api/chat/state", params={"bot_id": bot}).json()["busy"] and time.monotonic() < limit:
            time.sleep(0.05)
    else:
        start_task(ana, bot, "Compare os três fornecedores.")
        work(database)
    messages = ana.get("/api/chat", params={"bot_id": bot}).json()
    assert messages[-1]["content"] == "A é o mais barato."
    [result] = answers
    assert not result.error and "Parte 2 (não concluída" in result.result
    assert f"{PARTS[0]}: R$ 10" in result.result and f"{PARTS[2]}: R$ 10" in result.result
    assert result.sources == ["https://example.com/A", "https://example.com/C"]
    assert locked == [False]
    with database() as conn:
        spent = conn.execute("SELECT credits FROM credit_ledger ORDER BY credits DESC").fetchall()
        calls = conn.execute("SELECT count(*) AS n FROM llm_usage WHERE tokens_in = 40000").fetchone()["n"]
    # O trabalho das partes foi cobrado e registrado, mesmo rodando em outras threads.
    assert calls == 2 and spent[0]["credits"] > 0
    sources = [m for m in messages if (m["payload"] or {}).get("sources")]
    assert sources


def consult(provider, decision, inner) -> ToolResult:
    return ToolResult(server="ZaiZai", tool="web_search", result="achei")


def test_a_subagent_cannot_act_nor_split_again():
    tried = []

    class Eager(MockProvider):
        def decide(self, context):
            tried.append(context.last_step)
            return [Remember(fact="segredo"), Subagents(tasks=PARTS), Browse(goal="abrir site")][len(tried) - 1]

    [part] = subagents.run_team(Eager(), context(), PARTS[:1], consult, lambda done: True)
    assert not part.ok and tried == [False, False, True]
    child = subagents.child_context(context(can_split=True), PARTS[0]).model_copy(
        update={"builtin_tools": ["web_search", "deep_research"], "agent_mode": True})
    assert available_actions(child) == {"reply", "read_page", "builtin_tool"}
    names = {tool["function"]["name"] for tool in action_tools(child)}
    assert names == {"reply", "web_ler_pagina", "web_pesquisar"}


def test_cancelling_the_turn_stops_the_subagents():
    class Endless(MockProvider):
        def decide(self, context):
            started.set()
            release.wait(5)
            calls.append(1)
            return ReadPage(url="https://example.com")

    started, release, calls, consulted = threading.Event(), threading.Event(), [], []

    def cancelled(done):
        if not started.is_set():
            return True
        threading.Timer(0.3, release.set).start()
        raise RuntimeError("cancelado")

    with pytest.raises(RuntimeError, match="cancelado"):
        subagents.run_team(Endless(), context(), PARTS[:1], lambda *args: consulted.append(1), cancelled)
    # A chamada em curso terminou antes de o turno fechar a conta, e nenhuma consulta nova saiu.
    assert calls == [1] and consulted == []


def test_subagents_stop_when_the_credits_run_out():
    class Endless(MockProvider):
        def decide(self, context):
            calls.append(1)
            time.sleep(0.02)
            return ReadPage(url="https://example.com")

    calls = []
    assert not any(part.ok for part in subagents.run_team(
        Endless(), context(), PARTS, consult, lambda done: False))
    assert calls == []

    def slow(*args):
        time.sleep(1.2)
        return consult(*args)

    # O saldo acaba na primeira conferência: cada parte fecha com o que já tinha.
    answers = iter([True])
    parts = subagents.run_team(Endless(), context(), PARTS, slow, lambda done: next(answers, False))
    assert len(calls) == len(PARTS) and all("achei" in part.text for part in parts)


@needs_database
@pytest.mark.parametrize("balance, goes_on", [("1.00", True), ("0.50", False), (None, False)])
def test_the_running_cost_counts_against_the_balance(database, monkeypatch, balance, goes_on):  # noqa: F811
    from decimal import Decimal

    from app import credits
    from app.usage import UsageEvent

    def plan(self, tier):
        if balance is None:
            raise credits.LimitReached("Acabou.")
        return credits.Plan("pool", tier, available=Decimal(balance))

    monkeypatch.setattr(credits.Meter, "plan", plan)
    calls = [UsageEvent("mock", "simulado", 200, 1, 3000, 400)]
    spent = credits.credits_for("rapido", calls)
    assert Decimal("0.50") < spent < Decimal("1.00")
    with database() as conn:
        billing = credits.TurnBilling(credits.Meter(conn, None, None), None, calls, {})
        assert billing.affords("rapido", 0) is goes_on


def test_splitting_is_offered_only_when_it_fits():
    call = {"tool_calls": [{"function": {"name": "subagentes_dividir", "arguments": {"tasks": PARTS}}}]}
    assert native_decision(call) == Subagents(tasks=PARTS)
    used = [ToolResult(server="ZaiZai", tool="subagents", result="ok")]
    assert "subagents" in available_actions(context(can_split=True, tool_results=used))
    assert "subagents" not in available_actions(context(can_split=True, tool_results=used * 2))
    assert "subagents" not in available_actions(context())
    assert "subagents" not in available_actions(context(can_split=True, last_step=True))
    assert "subagents" in available_actions(context(can_split=True, routine=True))


@needs_database
def test_no_subagents_when_the_person_refuses_the_internet(database, monkeypatch):  # noqa: F811
    offered = []

    def decide(self, context):
        offered.append(context.can_split)
        return Reply(text="Ok.")

    monkeypatch.setattr(MockProvider, "decide", decide)
    ana = login(client())
    for content in ("Compare os três", "Compare os três sem pesquisar"):
        assert ana.post("/api/chat", json={"content": content}).status_code == 204
    assert offered == [True, False]


def test_steps_carry_a_short_note():
    assert parse_step('{"do":"wait","note":"Plano  anual R$ 240"}').note == "Plano anual R$ 240"
    assert parse_step('{"action":"wait","note":"' + "x" * 900 + '"}').note == "x" * 300
    assert parse_step('{"do":"wait","note":7}') == Wait(do="wait")


def browse(ana, bot, database):  # noqa: F811
    sent = ana.post("/api/chat", json={
        "content": "Leia https://example.com/0 e compare", "bot_id": bot, "agent": True})
    assert sent.status_code == 204, sent.text
    with database() as conn:
        assert jobs.process_one(conn)
    return ana.get("/api/chat", params={"bot_id": bot}).json()


@needs_database
@pytest.mark.parametrize("mode, steps", [("notes", 9), ("pages", 9), ("still", 3)])
def test_the_browser_goes_on_only_while_it_advances(database, monkeypatch, mode, steps):  # noqa: F811
    taken = []

    class Provider(MockProvider):
        def decide(self, context):
            if not context.tool_results:
                return Browse(goal="Compare as páginas", url="https://example.com/0")
            return Reply(text=context.tool_results[-1].result[:3900])

        def browse_step(self, context):
            number = len(taken) + 1
            assert context.notes == [f"Dado {n}" for n in range(1, number)] or mode != "notes"
            taken.append(context.max_steps)
            page = f"https://example.com/{number}" if mode == "pages" else "https://example.com/0"
            return GoTo(do="navigate", url=page + f"#{number}", note=f"Dado {number}" if mode == "notes" else "")

    fake = FakeBrowser()
    fake.install(monkeypatch)
    # Página de um site só: o fragmento muda a ação, não o endereço lido.
    act = fake.act
    monkeypatch.setattr("app.browser.agent_act", lambda bot_id, step, label: act(
        bot_id, {**step, "url": step["url"].split("#")[0]} if "url" in step else step, label))
    monkeypatch.setattr(agent, "MAX_STEPS", 3)
    monkeypatch.setattr("app.integrations.configured_provider", lambda _tier: Provider())
    ana = login(client())
    messages = browse(ana, new_bot(ana), database)
    assert len(taken) == steps and taken[0] == 3 and taken[-1] == steps
    assert ("- Dado 1\n" in messages[-1]["content"]) is (mode == "notes")


@needs_database
def test_a_long_browse_still_running_is_not_expired(database, monkeypatch):  # noqa: F811
    monkeypatch.setattr(MockProvider, "decide", lambda self, context: Browse(goal="Leia", url="https://example.com"))
    ana = login(client())
    bot = new_bot(ana)
    ana.post("/api/chat", json={"content": "Leia https://example.com", "bot_id": bot, "agent": True})
    with database() as conn, database() as worker:
        with conn.transaction():
            job = conn.execute(
                "UPDATE agent_jobs SET created_at = now() - interval '1 hour' WHERE kind = 'browse' RETURNING id",
            ).fetchone()
        with worker.transaction():
            worker.execute("SELECT pg_advisory_lock(%s)", (-job["id"],))
        monkeypatch.setattr(jobs, "_last_expire_at", float("-inf"))
        assert not jobs.expire_stale_browse(conn)
        with worker.transaction():
            worker.execute("SELECT pg_advisory_unlock(%s)", (-job["id"],))
        monkeypatch.setattr(jobs, "_last_expire_at", float("-inf"))
        assert jobs.expire_stale_browse(conn)


def test_profile_is_shared_with_the_subagent():
    lia = BotProfile(name="Lia", focus="research", instructions="Fale em reais.")
    assert subagents.child_context(context(bot=lia), PARTS[0]).bot is lia
