"""Automático: sobe para o Avançado quando compensa, e para no teto que a empresa definiu."""

from decimal import Decimal

import pytest

from app.providers import MockProvider
from tests.test_agent import new_bot
from tests.test_flow import client, database, login  # noqa: F401
from tests.test_flow import pytestmark  # noqa: F401

HARD = "Analisa as vendas do mês e compara com o anterior"
COMPANY = "00000000-0000-4000-8000-000000000001"


@pytest.fixture
def models(monkeypatch):
    """Um modelo por nível. O teste pode igualar dois deles."""
    names = {tier: f"modelo-{tier}" for tier in ("rapido", "equilibrado", "avancado")}

    def provider(tier="equilibrado"):
        made = MockProvider()
        object.__setattr__(made, "model", names[tier])
        return made

    monkeypatch.setattr("app.integrations.configured_provider", provider)
    return names


def ask(browser, content, bot):
    assert browser.post("/api/chat", json={"content": content, "bot_id": bot}).status_code == 204


def spent(database):  # noqa: F811
    with database() as conn:
        return [(row["tier"], row["auto"], row["source"]) for row in conn.execute(
            "SELECT tier, auto, source FROM credit_ledger WHERE kind = 'reply' ORDER BY id").fetchall()]


def company(database, **values):  # noqa: F811
    with database() as conn, conn.transaction():
        for key, value in values.items():
            conn.execute(f"UPDATE companies SET {key} = %s WHERE id = %s", (value, COMPANY))


def test_each_message_gets_its_own_level(database, models):  # noqa: F811
    ana = login(client())
    bot = new_bot(ana)
    assert ana.get("/api/bots").json()[0]["model_tier"] == "auto"
    for message in ["oi", "Responde a Joana que chega amanhã", HARD]:
        ask(ana, message, bot)
    assert [tier for tier, _, _ in spent(database)] == ["rapido", "equilibrado", "avancado"]
    # Só a subida conta no teto do Avançado automático.
    assert [auto for _, auto, _ in spent(database)] == [False, False, True]
    status = ana.get("/api/credits").json()
    assert status["auto_advanced"]["used"] > 0
    assert status["auto_advanced"]["limit"] == status["month"]["limit"] * 0.2


@pytest.mark.parametrize("fixed", ["rapido", "equilibrado", "avancado"])
def test_fixed_level_never_rises(database, models, fixed):  # noqa: F811
    ana = login(client())
    bot = new_bot(ana)
    assert ana.post(f"/api/bots/{bot}/tier", json={"tier": fixed}).json()["model_tier"] == fixed
    ask(ana, HARD, bot)
    assert spent(database) == [(fixed, False, "pool")]


def test_company_limit_stops_the_rise_but_not_the_bot(database, models):  # noqa: F811
    ana = login(client())
    bot = new_bot(ana)
    # Exatamente o que a tela recebe é o que ela devolve ao salvar.
    settings = ana.get("/api/credits").json()["settings"]
    assert ana.post("/api/credits/settings", json={**settings, "auto_advanced_pct": 0}).status_code == 204
    ask(ana, HARD, bot)
    assert ana.post("/api/credits/settings", json={**settings, "auto_advanced_pct": 1}).status_code == 204
    # Uma tela antiga, que não conhece o campo, não muda o que foi salvo.
    settings.pop("auto_advanced_pct")
    assert ana.post("/api/credits/settings", json=settings).status_code == 204
    assert ana.get("/api/credits").json()["settings"]["auto_advanced_pct"] == 1
    ask(ana, HARD, bot)
    with database() as conn, conn.transaction():
        conn.execute("UPDATE credit_ledger SET credits = %s WHERE auto", (Decimal(60),))
    ask(ana, HARD, bot)
    assert [tier for tier, _, _ in spent(database)] == ["equilibrado", "avancado", "equilibrado"]


def test_it_never_charges_more_for_the_same_model(database, models):  # noqa: F811
    models["avancado"] = models["equilibrado"]
    ana = login(client())
    ask(ana, HARD, new_bot(ana))
    assert spent(database) == [("equilibrado", False, "pool")]


def test_bought_credits_are_not_spent_on_the_rise(database, models):  # noqa: F811
    ana = login(client())
    bot = new_bot(ana)
    company(database, monthly_credits=0)
    assert ana.post("/api/credits/packs", json={"sku": "p2k"}).status_code == 201
    ask(ana, HARD, bot)
    assert spent(database) == [("equilibrado", False, "pack")]


def test_zaizai_routes_too_and_background_work_does_not_rise(database, models):  # noqa: F811
    ana = login(client())
    assert ana.get("/api/guide/tier").json() == {"tier": "auto"}
    assert ana.post("/api/chat", json={"content": HARD}).status_code == 204
    assert spent(database) == [("avancado", True, "pool")]
    bot = new_bot(ana)
    ana.post("/api/chat", json={"content": "pesquisa café", "bot_id": bot, "agent": True})
    with database() as conn:
        task = conn.execute("SELECT tier, auto FROM credit_ledger WHERE kind = 'agent_task'").fetchone()
    assert (task["tier"], task["auto"]) == ("equilibrado", False)


@pytest.mark.parametrize("change", ["auto_advanced_pct = 0", "monthly_credits = 0"])
def test_waiting_chat_rechecks_after_the_other_one_spent(database, models, change):  # noqa: F811
    """Duas conversas ao mesmo tempo: a segunda espera a trava e vê o que a primeira deixou."""
    from concurrent.futures import ThreadPoolExecutor
    from time import monotonic, sleep

    ana = login(client())
    bot = new_bot(ana)
    assert ana.post("/api/credits/packs", json={"sku": "p2k"}).status_code == 201
    with database() as first, ThreadPoolExecutor(1) as pool:
        # A primeira conversa segura a empresa e muda o saldo antes de soltar.
        first.execute("SELECT id FROM companies WHERE id = %s FOR NO KEY UPDATE", (COMPANY,))
        second = pool.submit(ask, ana, HARD, bot)
        with database() as watcher:
            limit = monotonic() + 10
            while not watcher.execute(
                """SELECT 1 FROM pg_stat_activity WHERE datname = current_database()
                   AND wait_event_type = 'Lock' AND query ILIKE '%%FOR NO KEY UPDATE%%'""").fetchone():
                watcher.rollback()
                assert monotonic() < limit, "a segunda conversa não esperou a trava"
                sleep(0.02)
        first.execute(f"UPDATE companies SET {change} WHERE id = %s", (COMPANY,))
        first.commit()
        second.result(timeout=20)
    assert [(tier, auto) for tier, auto, _ in spent(database)] == [("equilibrado", False)]


def test_subagents_stay_on_the_usual_level(database, models, monkeypatch):  # noqa: F811
    """As partes rodam sem a trava do saldo: não podem gastar no nível que subiu sozinho."""
    from app import chat, credits

    used, settled = [], []
    run, settle = chat.subagents.run_team, credits.TurnBilling.settle
    monkeypatch.setattr(chat.subagents, "run_team", lambda provider, *rest: used.append(provider.model) or run(provider, *rest))
    monkeypatch.setattr(credits.TurnBilling, "settle",
                        lambda self, bot, tier, mark: settled.append(tier) or settle(self, bot, tier, mark))
    ana = login(client())
    ask(ana, "Use subagentes para analisar: preço do café em grão; preço do leite integral", new_bot(ana))
    assert used == ["modelo-equilibrado"] and settled == ["equilibrado"]
    assert ("avancado", True, "pool") in spent(database)
