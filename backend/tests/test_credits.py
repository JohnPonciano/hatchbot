"""Créditos da franquia, níveis de modelo por bot, excedente, copiloto e trava de envio."""

from decimal import Decimal

from app import agent, credits, jobs
from app.providers import (
    BotProfile,
    Click,
    Element,
    Finish,
    MockProvider,
    PageSnapshot,
    Press,
    TypeText,
)
from app.usage import UsageEvent, read_tokens
from tests.test_agent import FakeBrowser, new_bot
from tests.test_flow import client, database, login  # noqa: F401
from tests.test_flow import pytestmark as needs_database


def test_cached_tokens_cost_less_and_failures_cost_nothing():
    cached = UsageEvent("openai", "m", 200, 1, tokens_in=1000, tokens_out=0, tokens_cached=800)
    # 200 tokens cheios a US$ 2/M + 800 do cache a 10%: US$ 0,00056 = 0,19 crédito.
    assert credits.credits_for("equilibrado", [cached]) == Decimal("0.19")
    assert credits.credits_for("avancado", [UsageEvent("x", "m", 429, 1)]) == 0
    # Sem tokens informados (modo simulado) vale uma resposta típica.
    simulated = [UsageEvent("mock", "simulado", 200, 1)]
    assert credits.credits_for("rapido", simulated) == Decimal("0.90")
    assert credits.credits_for("equilibrado", simulated) == Decimal("3.34")
    assert credits.credits_for("avancado", simulated) == Decimal("9.00")


def test_cache_tokens_are_read_from_each_provider():
    anthropic = read_tokens(
        "anthropic",
        {
            "usage": {
                "input_tokens": 10,
                "cache_read_input_tokens": 900,
                "cache_creation_input_tokens": 90,
                "output_tokens": 5,
            }
        },
    )
    assert (anthropic.tokens_in, anthropic.tokens_cached, anthropic.tokens_cache_write) == (
        1000,
        900,
        90,
    )
    openai = read_tokens(
        "openai",
        {
            "usage": {
                "prompt_tokens": 500,
                "completion_tokens": 3,
                "prompt_tokens_details": {"cached_tokens": 400},
            }
        },
    )
    assert (openai.tokens_in, openai.tokens_cached) == (500, 400)
    gemini = read_tokens(
        "gemini", {"usageMetadata": {"promptTokenCount": 70, "cachedContentTokenCount": 60}}
    )
    assert (gemini.tokens_in, gemini.tokens_cached) == (70, 60)


def test_send_lock_spots_enter_submit_and_send_buttons():
    page = PageSnapshot(
        url="https://web.whatsapp.com/",
        title="WhatsApp",
        text="",
        elements=[
            Element(index=1, tag="button", label="Enviar"),
            Element(index=2, tag="div", label="Maria"),
        ],
    )
    assert agent.sends(TypeText(do="type", index=3, text="oi", submit=True), page)
    assert not agent.sends(TypeText(do="type", index=3, text="oi"), page)
    assert agent.sends(Press(do="key", key="Enter"), page)
    assert agent.sends(Click(do="click", index=1), page)
    assert not agent.sends(Click(do="click", index=2), page)
    from app.browser import send_locked

    assert send_locked("https://web.whatsapp.com/") and send_locked("https://www.instagram.com/x")
    assert not send_locked("https://www.google.com/search?q=whatsapp.com")


def set_company(conn_factory, **values):
    columns = ", ".join(f"{name} = %s" for name in values)
    with conn_factory() as conn:
        conn.execute(
            f"UPDATE companies SET {columns} WHERE id = "
            "(SELECT company_id FROM users WHERE email = 'ana@demo.local')",
            tuple(values.values()),
        )
        conn.commit()


def ledger(conn_factory):
    with conn_factory() as conn:
        return conn.execute(
            "SELECT kind, tier, source, credits FROM credit_ledger ORDER BY id"
        ).fetchall()


def reply(browser, content="Me ajuda com uma dúvida", bot_id=None):
    body = {"content": content} | ({"bot_id": bot_id} if bot_id else {})
    response = browser.post("/api/chat", json=body)
    assert response.status_code == 204, response.text
    return browser.get("/api/chat", params={"bot_id": bot_id} if bot_id else {}).json()[-1]


@needs_database
def test_replies_spend_the_pool_then_econ_mode_then_stop(database):  # noqa: F811
    ana = login(client())
    status = ana.get("/api/credits").json()
    assert status["mode"] == "normal" and status["month"] == {"used": 0, "limit": 6000}
    assert [tier["per_reply"] for tier in status["tiers"]] == [1.27, 5.0, 12.69]

    first = reply(ana)
    assert "econ" not in first["payload"]
    assert ledger(database) == [
        {"kind": "reply", "tier": "equilibrado", "source": "pool", "credits": Decimal("3.34")}
    ]
    assert ana.get("/api/credits").json()["month"]["used"] == 3.34

    # Franquia do dia estourada: a ZaiZai continua no modo econômico (nível Rápido).
    set_company(database, monthly_credits=10)
    econ = reply(ana)
    assert econ["payload"] | {"trace": None} == {"trace": None} | {"econ": True, "reason": "o limite do dia da empresa foi atingido"}
    assert ledger(database)[-1]["source"] == "econ" and ledger(database)[-1]["tier"] == "rapido"
    status = ana.get("/api/credits").json()
    assert status["mode"] == "econ" and status["warning"] == 100

    # Sem modo econômico, a IA para com o motivo.
    set_company(database, econ_daily_credits=0)
    blocked = reply(ana)
    assert blocked["content"].startswith("Parei por aqui: os créditos de IA acabaram")
    assert len(ledger(database)) == 2


@needs_database
def test_prepaid_pack_pays_the_overage(database):  # noqa: F811
    ana = login(client())
    set_company(database, monthly_credits=0)
    bought = ana.post("/api/credits/packs", json={"sku": "p5k"})
    assert bought.status_code == 201, bought.text
    assert bought.json()["pending"] is False  # na demonstração o pacote já entra pago
    assert ana.post("/api/credits/packs", json={"sku": "free"}).status_code == 422
    assert "econ" not in reply(ana)["payload"]
    assert ledger(database)[-1]["source"] == "pack"
    status = ana.get("/api/credits").json()
    assert status["mode"] == "pack" and status["packs_left"] == 4996.66


@needs_database
def test_payment_webhook_releases_a_pending_pack(database, monkeypatch):  # noqa: F811
    ana = login(client())
    # Fora da demonstração o pacote nasce pendente, à espera do pagamento.
    with database() as conn:
        user = conn.execute(
            "SELECT company_id, id FROM users WHERE email = 'ana@demo.local'"
        ).fetchone()
        pack = credits.buy_pack(conn, user["company_id"], user["id"], "p20k", paid=False)
        conn.commit()
    assert ana.get("/api/credits").json()["packs_left"] == 0
    url = f"/api/billing/packs/{pack['id']}/paid"
    assert client().post(url).status_code == 401  # sem token configurado ninguém confirma
    monkeypatch.setenv("BILLING_WEBHOOK_TOKEN", "segredo-do-gateway")
    gateway = client()
    gateway.headers.pop("X-Dot-Request", None)
    assert gateway.post(url, headers={"X-Billing-Token": "errado"}).status_code == 401
    assert gateway.post(url, headers={"X-Billing-Token": "segredo-do-gateway"}).status_code == 204
    assert gateway.post(url, headers={"X-Billing-Token": "segredo-do-gateway"}).status_code == 204
    assert ana.get("/api/credits").json()["packs_left"] == 20000


@needs_database
def test_each_bot_answers_with_its_own_tier(database, monkeypatch):  # noqa: F811
    tiers = []

    def provider(tier="equilibrado"):
        tiers.append(tier)
        return MockProvider()

    monkeypatch.setattr("app.integrations.configured_provider", provider)
    ana = login(client())
    created = ana.post(
        "/api/bots",
        json={
            "name": "Sábio",
            "focus": "analysis",
            "instructions": "Analise com calma.",
            "model_tier": "avancado",
        },
    )
    assert created.status_code == 201 and created.json()["model_tier"] == "avancado"
    bot_id = created.json()["id"]
    assert ana.get("/api/bots").json()[0]["model_tier"] == "avancado"
    reply(ana, "Me ajuda com uma dúvida", bot_id)
    assert tiers == ["avancado"]
    assert ledger(database)[-1]["credits"] == Decimal("9.00")

    fast = ana.post(
        f"/api/bots/{bot_id}",
        json={"name": "Sábio", "focus": "analysis", "instructions": "x", "model_tier": "rapido"},
    )
    assert fast.json()["model_tier"] == "rapido"
    invalid = ana.post(
        f"/api/bots/{bot_id}",
        json={"name": "Sábio", "focus": "analysis", "instructions": "x", "model_tier": "turbo"},
    )
    assert invalid.status_code == 422


@needs_database
def test_own_key_records_usage_without_spending_credits(database):  # noqa: F811
    ana = login(client())
    assert ana.post("/api/integrations", json={"provider": "mock"}).status_code == 200
    set_company(database, monthly_credits=0)
    assert "econ" not in reply(ana)["payload"]
    assert ledger(database)[-1]["source"] == "byok"
    status = ana.get("/api/credits").json()
    assert status["mode"] == "byok" and status["month"]["used"] == 0


@needs_database
def test_agent_mode_needs_credits_and_stops_at_the_task_cap(database, monkeypatch):  # noqa: F811
    ana = login(client())
    bot_id = new_bot(ana)
    ana.post(
        f"/api/bots/{bot_id}",
        json={"name": "Lia", "focus": "messages", "instructions": "x", "model_tier": "rapido"},
    )

    set_company(database, monthly_credits=0)
    ana.post("/api/chat", json={"content": "pesquisa café", "bot_id": bot_id, "agent": True})
    messages = ana.get("/api/chat", params={"bot_id": bot_id}).json()
    card = next(message for message in messages if message["kind"] == "browse")
    assert card["payload"]["status"] == "error"
    with database() as conn:
        assert not jobs.process_one(conn)
    assert messages[-1]["content"].startswith("O modo agente ficou pausado")

    set_company(database, monthly_credits=6000, agent_task_cap=10)
    ana.post("/api/chat", json={"content": "pesquisa café", "bot_id": bot_id, "agent": True})
    fake = FakeBrowser()
    fake.install(monkeypatch)
    with database() as conn:
        # Verify the upgrade to at least Equilibrado, then price the steps at Avançado.
        assert conn.execute(
            "SELECT tier FROM credit_ledger WHERE kind = 'agent_task'"
        ).fetchone()["tier"] == "equilibrado"
        conn.execute("UPDATE bots SET model_tier = 'avancado' WHERE id = %s", (bot_id,))
        conn.commit()
        assert jobs.process_one(conn)
    # O segundo passo consome só o saldo restante do teto.
    assert fake.acts == ["Abrindo www.google.com", "Rolando a página"]
    messages = ana.get("/api/chat", params={"bot_id": bot_id}).json()
    assert messages[-1]["content"].startswith("Cheguei no teto de 10 créditos")
    rows = ledger(database)
    assert sum(row["credits"] for row in rows if row["kind"] == "agent") == 10
    kinds = [row["kind"] for row in rows]
    assert kinds.count("agent_task") == 1 and kinds.count("agent") == 2


@needs_database
def test_agent_never_sends_in_messaging_apps(database, monkeypatch):  # noqa: F811
    ana = login(client())
    bot_id = new_bot(ana)
    ana.post(
        "/api/chat",
        json={"content": "Responda a Maria", "bot_id": bot_id, "plugins": ["whatsapp"], "agent": True},
    )

    class Writer:
        def browse_step(self, context):
            if context.step == 0:
                return TypeText(do="type", index=4, text="Oi Maria!", submit=True)
            return Finish(do="done", summary="Enviei.")

    fake = FakeBrowser()
    fake.install(monkeypatch)
    sent = []
    act = fake.act
    monkeypatch.setattr(
        "app.browser.agent_act", lambda bot, step, label: sent.append(step) or act(bot, step, label)
    )
    monkeypatch.setattr("app.integrations.configured_provider", lambda _tier: Writer())
    with database() as conn:
        assert jobs.process_one(conn)
    assert all(step["do"] != "type" for step in sent)
    messages = ana.get("/api/chat", params={"bot_id": bot_id}).json()
    # O rascunho espera a pessoa no cartão, sem enviar nada.
    assert messages[-1]["payload"]["action"] == "browse_permission"
    assert messages[-1]["payload"]["draft"] == "Oi Maria!"


@needs_database
def test_how_do_i_reply_drafts_from_the_open_conversation(database, monkeypatch):  # noqa: F811
    ana = login(client())
    bot_id = new_bot(ana)
    monkeypatch.setattr("app.browser.page_snapshot", lambda bot: {"gone": True})
    url = f"/api/bots/{bot_id}/browser/suggest"
    assert ana.post(url, json={}).status_code == 409
    page = {
        "url": "https://web.whatsapp.com/",
        "title": "WhatsApp",
        "text": "Maria\nOi, vocês abrem sábado?",
        "elements": [],
    }
    monkeypatch.setattr("app.browser.page_snapshot", lambda bot: page)
    response = ana.post(url, json={"note": "abrimos das 9h às 13h"})
    assert response.status_code == 200, response.text
    body = response.json()
    assert "Abrimos das 9h às 13h." in body["draft"] and "vocês abrem sábado?" in body["summary"]
    assert body["locked_send"] is True and body["econ"] is False
    assert ledger(database)[-1]["kind"] == "suggest"
    assert client().post(url, json={}).status_code == 401


@needs_database
def test_admin_tunes_the_limits(database):  # noqa: F811
    ana = login(client())
    settings = {
        "daily_pct": 20,
        "weekly_pct": 50,
        "person_factor": 3,
        "agent_task_cap": 200,
        "econ_daily_credits": 40,
        "agent_tasks_daily": 10,
    }
    assert ana.post("/api/credits/settings", json=settings).status_code == 204
    status = ana.get("/api/credits").json()
    assert status["settings"]["daily_pct"] == 20 and status["day"]["limit"] == 1200
    wrong = settings | {"weekly_pct": 10}
    assert ana.post("/api/credits/settings", json=wrong).status_code == 422


def test_profile_tier_stays_out_of_the_prompt():
    bot = BotProfile(name="Lia", instructions="x", focus="messages", model_tier="avancado")
    assert "model_tier" not in bot.model_dump_json()


@needs_database
def test_small_pack_never_records_more_than_it_debits(database):  # noqa: F811
    ana = login(client())
    set_company(database, monthly_credits=0)
    assert ana.post("/api/credits/packs", json={"sku": "p5k"}).status_code == 201
    with database() as conn:
        conn.execute("UPDATE credit_packs SET used = credits - 1")
        conn.commit()
    reply(ana)
    assert ledger(database)[-1]["credits"] == Decimal("1.00")
    assert ana.get("/api/credits").json()["packs_left"] == 0
