"""Plano sob medida: proposta não muda nada até pagar, e cada empresa só vê a própria."""

import pytest

from app import credits, enterprise
from tests.test_company import member
from tests.test_flow import client, database, login  # noqa: F401
from tests.test_flow import pytestmark  # noqa: F401
from tests.test_trial import AURORA, approve
from tests.test_trial import billing as company_billing

TERMS = {"label": "Clínica Aurora", "price_cents": 79900, "monthly_credits": 25000, "bots": 12, "users": 15,
         "machines": 3, "own_key": False, "notes": "Implantação e treinamento"}
URL = f"/api/platform/companies/{AURORA}/custom-plan"


def save(user, mode, url=URL, **changes):
    return user.put(url, json={"mode": mode, "terms": {**TERMS, **changes}})


def limits(database, company=AURORA):  # noqa: F811
    with database() as conn, conn.transaction():
        return enterprise.company_limits(conn, company)


def confirm(user):
    [order] = user.get("/api/platform/orders").json()["orders"]
    assert user.post(f"/api/platform/orders/plan/{order['id']}/paid").status_code == 204
    return order


def test_the_offer_only_counts_after_payment(database):  # noqa: F811
    ana = login(client())
    with database() as conn, conn.transaction():
        conn.execute("UPDATE companies SET extra_bots = 5, extra_seats = 5 WHERE id = %s", (AURORA,))
    before = limits(database)
    assert save(ana, "offer").status_code == 204
    view = ana.get("/api/plans").json()
    assert {key: view["offer"][key] for key in TERMS} == TERMS and not view["renew"] and limits(database) == before
    asked = ana.post("/api/plans/orders", json={"plan": "custom"})
    assert asked.status_code == 201, asked.text
    assert asked.json()["order"]["label"] == "Clínica Aurora" and asked.json()["order"]["price_cents"] == 79900
    assert limits(database) == before
    assert confirm(ana)["label"] == "Clínica Aurora"
    now = limits(database)
    # O combinado é o total: os extras antigos não somam.
    assert (now["label"], now["monthly_credits"], now["bots"], now["users"], now["machines"]) == ("Clínica Aurora", 25000, 12, 15, 3)
    view = ana.get("/api/plans").json()
    assert view["offer"] is None and view["order"] is None and view["current"]["price_cents"] == 79900
    assert ana.post("/api/plans/orders", json={"plan": "custom"}).status_code == 409


def test_a_new_offer_cancels_the_old_order(database):  # noqa: F811
    ana = login(client())
    save(ana, "offer")
    old = ana.post("/api/plans/orders", json={"plan": "custom"}).json()["order"]["id"]
    save(ana, "offer", price_cents=99900, bots=20)
    assert ana.get("/api/plans").json()["order"] is None
    assert ana.post(f"/api/platform/orders/plan/{old}/paid").status_code == 409, "liberaria a proposta antiga"
    ana.post("/api/plans/orders", json={"plan": "custom"})
    assert ana.delete(URL).status_code == 204
    view = ana.get("/api/plans").json()
    assert view["offer"] is None and view["order"] is None


def test_a_new_offer_does_not_touch_the_plan_in_use(database):  # noqa: F811
    ana = login(client())
    save(ana, "apply")
    save(ana, "offer", label="Aurora 2", bots=2, users=None)
    assert limits(database)["bots"] == 12 and ana.get("/api/plans").json()["offer"]["label"] == "Aurora 2"
    ana.post("/api/plans/orders", json={"plan": "custom"})
    confirm(ana)
    assert (limits(database)["bots"], limits(database)["users"]) == (2, None)


def test_apply_now_and_go_back_to_a_fixed_plan(database):  # noqa: F811
    ana = login(client())
    company_billing(database, "trial", 5)
    assert save(ana, "apply", price_cents=0).status_code == 204
    assert limits(database)["bots"] == 12, "o combinado vale também no teste"
    for path in ("/api/workspace", "/api/credits", f"/api/platform/companies/{AURORA}", "/api/platform/overview", "/api/me"):
        assert ana.get(path).status_code == 200, path
    # Extras continuam possíveis por cima do sob medida.
    assert ana.post(f"/api/platform/companies/{AURORA}", json={"extra_bots": 3}).status_code == 204
    assert limits(database)["bots"] == 15 and limits(database)["monthly_credits"] == 25000
    assert ana.post(f"/api/platform/companies/{AURORA}", json={"plan": "equipe", "extra_bots": 0}).status_code == 204
    company_billing(database, "active")
    assert limits(database)["label"] == "Equipe" and limits(database)["monthly_credits"] == 10000


def test_a_late_custom_plan_can_be_paid_again(database):  # noqa: F811
    ana = login(client())
    save(ana, "apply")
    company_billing(database, "past_due")
    view = ana.get("/api/plans").json()
    assert view["renew"] and view["offer"]["label"] == "Clínica Aurora"
    ana.post("/api/plans/orders", json={"plan": "custom"})
    confirm(ana)
    assert ana.get("/api/me").json()["plan_status"] == "active" and limits(database)["bots"] == 12


def test_own_key_has_no_credits_and_the_team_must_fit(database):  # noqa: F811
    ana = login(client())
    member()
    save(ana, "offer", own_key=True, users=1)
    answer = ana.post("/api/plans/orders", json={"plan": "custom"})
    assert answer.status_code == 409 and "até 1 pessoa" in answer.json()["detail"]
    save(ana, "offer", own_key=True)
    order = ana.post("/api/plans/orders", json={"plan": "custom"}).json()["order"]
    assert order["own_key"] and order["label"] == "Clínica Aurora"
    confirm(ana)
    assert limits(database)["monthly_credits"] == 0
    with database() as conn, conn.transaction():
        person = conn.execute("SELECT id FROM users WHERE email = 'ana@demo.local'").fetchone()["id"]
        found = credits.snapshot(conn, AURORA, person)
    assert found.own_key and found.auto_advanced.limit > 0


@pytest.mark.parametrize("wrong", [
    {"price_cents": 0}, {"price_cents": -1}, {"bots": 0}, {"machines": 0}, {"users": 0}, {"label": "  "}])
def test_a_wrong_offer_is_refused(database, wrong):  # noqa: F811
    ana = login(client())
    assert save(ana, "offer", **wrong).status_code == 422
    assert ana.get("/api/plans").json()["offer"] is None


def test_only_the_platform_writes_and_only_the_company_reads(database):  # noqa: F811
    ana = login(client())
    other = approve(database, ana)
    member()
    person = login(client(), "colega@demo.local")
    for call in (lambda: save(person, "offer"), lambda: save(person, "apply"), lambda: person.delete(URL)):
        assert call().status_code in (403, 404)
    save(ana, "offer", url=f"/api/platform/companies/{other}/custom-plan")
    assert ana.get("/api/plans").json()["offer"] is None, "a proposta é de outra empresa"
    assert ana.post("/api/plans/orders", json={"plan": "custom"}).status_code == 409
    save(ana, "offer")
    assert person.get("/api/plans").json()["offer"] is None, "preço negociado é de quem administra"
    assert person.post("/api/plans/orders", json={"plan": "custom"}).status_code in (403, 404)
    assert ana.post(f"/api/platform/companies/{AURORA}", json={"plan": "custom"}).status_code == 422
    assert "custom_plan" not in ana.get("/api/workspace").text
