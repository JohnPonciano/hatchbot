"""Planos à venda e pedidos: pedir não muda nada, desistir é possível e só o pagamento libera."""

from app import billing, credits, enterprise
from tests.test_company import member
from tests.test_flow import client, database, login  # noqa: F401
from tests.test_flow import pytestmark  # noqa: F401
from tests.test_trial import AURORA, approve
from tests.test_trial import billing as company_billing


def company(database):  # noqa: F811
    with database() as conn:
        return conn.execute("SELECT plan, plan_status, monthly_credits FROM companies WHERE id = %s", (AURORA,)).fetchone()


def pending_pack(database, user, sku="p5k"):  # noqa: F811
    """Fora da demonstração o pacote nasce à espera do pagamento."""
    with database() as conn, conn.transaction():
        row = conn.execute("SELECT id FROM users WHERE email = 'ana@demo.local'").fetchone()
        return str(credits.buy_pack(conn, AURORA, row["id"], sku, paid=False)["id"])


def test_plans_match_the_sales_page(database):  # noqa: F811
    view = login(client()).get("/api/plans").json()
    assert [(plan["label"], plan["price_cents"]) for plan in view["plans"]] == [
        ("Personal", 9900), ("Starter", 14900), ("Equipe", 39990)]
    assert [(plan["monthly_credits"], plan["bots"], plan["users"], plan["machines"]) for plan in view["plans"]] == [
        (1000, 3, 1, 1), (3000, 3, 2, 1), (10000, 3, 10, 1)]
    assert [(pack.credits, pack.price_cents) for pack in credits.PACKS.values()] == [(5000, 14900), (20000, 49000)]
    assert view["order"] is None and view["current"]["for_sale"] is False
    for plan in view["plans"]:
        assert plan["replies"] == int(plan["monthly_credits"] / view["per_reply"])
    # A promessa segue o gasto medido, e não o valor cobrado quando o provedor não conta tokens.
    assert [plan["replies"] for plan in view["plans"]] == [200, 600, 2000]


def test_order_changes_the_plan_only_when_paid(database, monkeypatch):  # noqa: F811
    ana = login(client())
    company_billing(database, "trial", -1)
    before = company(database)
    # Em modo leitura a empresa ainda escolhe o plano para voltar.
    asked = ana.post("/api/plans/orders", json={"plan": "equipe"})
    assert asked.status_code == 201, asked.text
    assert asked.json()["order"]["state"] == "pending" and company(database) == before
    listed = ana.get("/api/platform/orders").json()["orders"]
    assert [(row["kind"], row["label"], row["state"]) for row in listed] == [("plan", "Equipe", "pending")]
    for _ in range(2):  # confirmar duas vezes não muda nada
        assert ana.post(f"/api/platform/orders/plan/{listed[0]['id']}/paid").status_code == 204
    assert company(database) == {
        "plan": "equipe", "plan_status": "active", "monthly_credits": enterprise.PLANS["equipe"]["monthly_credits"]}
    assert ana.get("/api/plans").json()["order"] is None
    assert ana.post("/api/plans/orders", json={"plan": "equipe"}).status_code == 409


def test_order_can_be_replaced_and_cancelled(database):  # noqa: F811
    ana = login(client())
    ana.post("/api/plans/orders", json={"plan": "equipe"})
    first = ana.get("/api/plans").json()["order"]["id"]
    with database() as conn, conn.transaction():
        conn.execute("UPDATE plan_orders SET created_at = now() - interval '8 days'")
    assert ana.get("/api/plans").json()["order"]["state"] == "expired"
    ana.post("/api/plans/orders", json={"plan": "equipe"})
    assert ana.get("/api/plans").json()["order"]["id"] != first
    assert ana.post(f"/api/platform/orders/plan/{first}/paid").status_code == 409
    assert ana.post("/api/plans/orders/cancel").json()["order"] is None
    assert ana.get("/api/platform/orders").json()["orders"] == []


def test_plan_smaller_than_the_team_is_refused(database):  # noqa: F811
    ana = login(client())
    member()
    answer = ana.post("/api/plans/orders", json={"plan": "personal"})
    assert answer.status_code == 409 and "até 1 pessoa" in answer.json()["detail"]
    assert ana.get("/api/plans").json()["order"] is None


def test_payment_link_reaches_the_customer(database):  # noqa: F811
    ana = login(client())
    assert ana.put("/api/platform/orders/links", json={"links": {"equipe": "javascript:alert(1)"}}).status_code == 422
    assert ana.put("/api/platform/orders/links", json={"links": {"equipe": "https://pagar.example/equipe"}}).status_code == 204
    # Salvar outro item não apaga o primeiro.
    ana.put("/api/platform/orders/links", json={"links": {"p5k": "https://pagar.example/p5k"}})
    assert ana.post("/api/plans/orders", json={"plan": "equipe"}).json()["order"]["link"] == "https://pagar.example/equipe"
    assert ana.get("/api/credits").json()["catalog"][0]["link"] == "https://pagar.example/p5k"


def test_pending_pack_is_cancelled_by_the_customer(database):  # noqa: F811
    ana = login(client())
    pack = pending_pack(database, ana)
    states = lambda: {row["id"]: row["state"] for row in ana.get("/api/credits").json()["packs"]}  # noqa: E731
    assert states() == {pack: "pending"}
    assert ana.post(f"/api/credits/packs/{pack}/cancel").status_code == 204
    assert states() == {pack: "cancelled"}
    paid = pending_pack(database, ana)
    assert ana.post(f"/api/platform/orders/pack/{paid}/paid").status_code == 204
    assert ana.post(f"/api/credits/packs/{paid}/cancel").status_code == 409
    late = pending_pack(database, ana)
    with database() as conn, conn.transaction():
        conn.execute("UPDATE credit_packs SET created_at = now() - interval '8 days' WHERE id = %s", (late,))
    assert states() == {pack: "cancelled", paid: "paid", late: "expired"}


def test_only_the_owner_side_sees_and_changes_orders(database):  # noqa: F811
    ana = login(client())
    ana.post("/api/plans/orders", json={"plan": "equipe"})
    pack = pending_pack(database, ana)
    member()
    person = login(client(), "colega@demo.local")
    assert person.get("/api/plans").json()["order"] is None
    order = ana.get("/api/plans").json()["order"]["id"]
    for method, path, body in (
        ("post", "/api/plans/orders", {"plan": "starter"}), ("post", "/api/plans/orders/cancel", None),
        ("post", "/api/credits/packs", {"sku": "p5k"}), ("post", f"/api/credits/packs/{pack}/cancel", None),
        ("get", "/api/platform/orders", None), ("post", f"/api/platform/orders/plan/{order}/paid", None),
        ("put", "/api/platform/orders/links", {"links": {}}),
    ):
        kwargs = {} if body is None else {"json": body}
        assert getattr(person, method)(path, **kwargs).status_code in (403, 404), path


def test_orders_belong_to_one_company(database):  # noqa: F811
    ana = login(client())
    other = approve(database, ana)
    pack = pending_pack(database, ana)
    ana.post("/api/plans/orders", json={"plan": "equipe"})
    with database() as conn, conn.transaction():
        assert billing.cancel_pack(conn, other, pack) is False
        assert billing.cancel_plan(conn, other) is False


def test_gateway_confirms_a_plan(database, monkeypatch):  # noqa: F811
    ana = login(client())
    order = ana.post("/api/plans/orders", json={"plan": "equipe"}).json()["order"]["id"]
    url = f"/api/billing/plans/{order}/paid"
    monkeypatch.setenv("BILLING_WEBHOOK_TOKEN", "segredo-do-gateway")
    gateway = client()
    gateway.headers.pop("X-Dot-Request", None)
    assert gateway.post(url, headers={"X-Billing-Token": "errado"}).status_code == 401
    assert gateway.post(url, headers={"X-Billing-Token": "segredo-do-gateway"}).status_code == 204
    assert company(database)["plan"] == "equipe"
