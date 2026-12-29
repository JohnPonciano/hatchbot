"""Custo em cada resposta, limite por integração e o relatório do que os bots fizeram."""

from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
from app import credits, manifest, trace
from app.providers import ToolResult
from tests.test_agent import needs_database, new_bot
from tests.test_flow import client, database, login  # noqa: F401

pytestmark = needs_database


def today():
    return datetime.now(ZoneInfo("America/Sao_Paulo")).date().isoformat()


def report(who, path=""):
    return who.get(f"/api/activity{path}?start={today()}&end={today()}")


def test_every_reply_carries_its_cost_and_the_sum_is_the_consumption(database):  # noqa: F811
    ana = login(client())
    first, second = new_bot(ana, "Lia"), new_bot(ana, "Téo")
    for bot in (first, second, first):
        ana.post("/api/chat", json={"content": "Me ajuda com uma dúvida", "bot_id": bot})
    replies = [item for bot in (first, second) for item in ana.get(f"/api/chat?bot_id={bot}").json()
               if item["role"] == "assistant" and (item["payload"] or {}).get("trace", {}).get("credits")]
    assert len(replies) == 3
    assert all(item["payload"]["trace"]["seconds"] >= 0 and item["payload"]["trace"]["paid_by"] for item in replies)
    total = sum(Decimal(str(item["payload"]["trace"]["credits"])) for item in replies)
    found = report(ana).json()
    assert Decimal(str(found["credits"])) == total == Decimal(str(ana.get("/api/credits").json()["month"]["used"]))
    assert {row["name"]: row["replies"] for row in found["bots"]} == {"Lia": 2, "Téo": 1}


def test_a_step_in_the_middle_leaves_the_cost_for_the_answer():
    with trace.following():
        trace.spent(Decimal("2.5"), "pool")
        assert trace.stamp("mcp", {"tool": "x"}) == {"tool": "x"}
        trace.spent(Decimal("1.5"), "pool")
        trace.seen(ToolResult(server="s", tool="t", result="ok", sources=["https://a.com/x"]))
        mark = trace.stamp("text", None)["trace"]
        assert (mark["credits"], mark["paid_by"], mark["sources"]) == (4.0, "pool", ["https://a.com/x"])
        assert trace.stamp("text", None)["trace"]["credits"] == 0
    assert trace.stamp("text", None) is None


def test_report_and_file_never_show_another_company_or_message_text(database):  # noqa: F811
    ana, bruno = login(client()), login(client(), "bruno@demo.local")
    bot = new_bot(ana, "Lia")
    with database() as conn, conn.transaction():
        conn.execute(
            """INSERT INTO message_sends (company_id, user_id, bot_id, bot_name, recipient, body, status, key)
               SELECT company_id, user_id, id, name, '=Maria', 'segredo do cliente', 'sent', 'k1' FROM bots WHERE id = %s""", (bot,))
    assert report(ana).json()["sent"] == 1 and report(bruno).json()["sent"] == 0
    text = report(ana, "/log.csv").text
    assert "Para =Maria" in text and "Enviada" in text and "segredo" not in text
    assert "Maria" not in report(bruno, "/log.csv").text
    assert ana.get("/api/activity?start=2026-01-01&end=2026-12-01").status_code == 422


def test_daily_limit_stops_a_change_even_when_approved(database):  # noqa: F811
    ana = login(client())
    me = ana.get("/api/me").json()
    assert ana.post("/api/plugins/apps/manifests/google-gmail/daily", json={"daily": 2}).status_code == 204
    assert ana.post("/api/plugins/apps/manifests/inventada/daily", json={"daily": 2}).status_code == 404
    with database() as conn:
        with conn.transaction():
            company = conn.execute("SELECT company_id FROM users WHERE id = %s", (me["id"],)).fetchone()["company_id"]
        assert [manifest.take(conn, company, "google-gmail") is None for _ in range(3)] == [True, True, False]
        assert manifest.take(conn, company, "google-drive") is None
    gmail = next(item for item in ana.get("/api/plugins/apps/manifests").json() if item["id"] == "google-gmail")
    assert (gmail["daily"], gmail["used"]) == (2, 2) and "email_rascunho" in gmail["writes"]
    # O limite de uma empresa não vale para a outra.
    other = login(client(), "bruno@demo.local").get("/api/plugins/apps/manifests").json()
    assert next(item for item in other if item["id"] == "google-gmail")["daily"] == manifest.DAILY


def test_site_and_app_read_the_same_plans(database):  # noqa: F811
    answer = client().get("/api/public/plans")
    assert answer.headers["access-control-allow-origin"] == "*"
    app = login(client()).get("/api/plans").json()
    assert (answer.json()["plans"], answer.json()["per_reply"]) == (app["plans"], app["per_reply"])
    assert app["per_reply"] == credits.reply_cost("equilibrado")


def test_every_google_tool_belongs_to_one_manifest(database):  # noqa: F811
    from app import google_plugins

    ana = login(client())
    listed = [name for item in ana.get("/api/plugins/apps/manifests").json() for name in item["reads"] + item["writes"]]
    assert set(google_plugins.TOOL_PRODUCTS) <= set(listed) and len(listed) == len(set(listed))
    assert google_plugins.WRITE_TOOLS <= set(google_plugins.TOOL_PRODUCTS)


@pytest.mark.parametrize("value", ["=1+1", "@cmd", "-2"])
def test_a_name_never_becomes_a_formula(value):
    from app.activity import cell

    assert cell(value) == f"'{value}"


def test_a_reply_with_tools_counts_once(database):  # noqa: F811
    ana = login(client())
    bot = new_bot(ana, "Lia")
    assert ana.post("/api/chat", json={"content": "Me ajuda com uma dúvida", "bot_id": bot}).status_code == 204
    before = report(ana).json()
    with database() as conn, conn.transaction():
        # Cada chamada à IA da mesma resposta é uma linha do extrato.
        conn.execute(
            """INSERT INTO credit_ledger (company_id, user_id, bot_id, kind, tier, source, credits)
               SELECT company_id, user_id, bot_id, 'reply', tier, source, 2 FROM credit_ledger WHERE bot_id = %s LIMIT 1""", (bot,))
    after = report(ana).json()
    assert before["replies"] == after["replies"] == 1
    assert after["credits"] == pytest.approx(before["credits"] + 2)
