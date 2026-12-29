"""Mais de uma ficha: cada espaço atende com a sua, e a principal segue com os bots pessoais."""

from app import company, memory
from app.db import connect
from tests.test_company import CLINIC, member
from tests.test_flow import client, database, login  # noqa: F401
from tests.test_flow import pytestmark  # noqa: F401

SHOP = {**CLINIC, "name": "Loja Sol", "sells": "products", "segment": "Loja de roupas", "services": "Vestido R$ 189"}


def team(browser, card_id, name="Balcão"):
    bot = {"name": "Lia", "instructions": "Responde clientes.", "focus": "messages"}
    return browser.post("/api/spaces/team/create", json={
        "goal": "Atender clientes", "bots": [bot], "idempotency_key": f"chave-{name}",
        "space": {"name": name, "members": []}, "card_id": card_id})


def test_each_space_answers_with_its_own_card(database):  # noqa: F811
    with client() as ana:
        login(ana)
        assert ana.put("/api/company/profile", json=CLINIC).status_code == 204
        shop = ana.post("/api/company/profiles", json=SHOP).json()["id"]
        # A equipe sugerida segue a ficha escolhida.
        roles = [[item["role"] for item in ana.post("/api/spaces/team/plan", json={
            "goal": "Atender clientes e cuidar dos pedidos", "card_id": card}).json()] for card in (None, shop)]
        assert "Pedidos e pós-venda" in roles[1] and "Pedidos e pós-venda" not in roles[0]
        me = ana.get("/api/me").json()
        assert team(ana, shop).status_code == 201
        # Dentro do espaço, a pessoa continua vendo e editando todas.
        cards = ana.get("/api/company/profiles").json()["cards"]
        assert [(card["id"], card["profile"]["name"], [space["name"] for space in card["spaces"]]) for card in cards] == [
            (None, "Clínica Flor", []), (shop, "Loja Sol", ["Balcão"])]
        assert ana.get("/api/me").json()["company"] == "Clínica Flor"
        assert ana.put(f"/api/company/profiles/{shop}", json={**SHOP, "hours": "Só sábado"}).status_code == 204
        with connect() as conn:
            row = conn.execute("SELECT owner_id FROM team_spaces").fetchone()
            shop_text = memory.company_text(conn, me["company_id"], row["owner_id"])
            own_text = memory.company_text(conn, me["company_id"], me["id"])
        assert "Loja Sol" in shop_text and "Só sábado" in shop_text and "Clínica" not in shop_text
        assert "Clínica Flor" in own_text and "Loja Sol" not in own_text
        # Em uso, não apaga: os bots passariam a falar por outra empresa.
        assert ana.delete(f"/api/company/profiles/{shop}").status_code == 409
        spare = ana.post("/api/company/profiles", json={**SHOP, "name": "Sobra"}).json()["id"]
        assert ana.delete(f"/api/company/profiles/{spare}").status_code == 204
        assert ana.post("/api/company/profiles", json={**SHOP, "name": " "}).status_code == 422


def test_cards_stay_inside_the_company_and_only_admins_change_them(database):  # noqa: F811
    member()
    with client() as ana, client() as colleague, client() as other:
        login(ana)
        login(colleague, "colega@demo.local")
        login(other, "bruno@demo.local")
        shop = ana.post("/api/company/profiles", json=SHOP).json()["id"]
        assert team(ana, shop).status_code == 201
        seen = colleague.get("/api/company/profiles").json()
        # Quem não participa do espaço não fica sabendo dele.
        assert seen["can_edit"] is False and seen["cards"][1]["spaces"] == []
        assert colleague.post("/api/company/profiles", json=SHOP).status_code == 403
        assert colleague.put(f"/api/company/profiles/{shop}", json=SHOP).status_code == 403
        assert colleague.delete(f"/api/company/profiles/{shop}").status_code == 403
        assert len(other.get("/api/company/profiles").json()["cards"]) == 1
        assert other.put(f"/api/company/profiles/{shop}", json=SHOP).status_code == 404
        assert other.delete(f"/api/company/profiles/{shop}").status_code == 404
        assert team(other, shop).status_code == 404
        assert other.post("/api/spaces/team/plan", json={"goal": "Atender", "card_id": shop}).status_code == 404
        assert other.get("/api/spaces").json()["spaces"] == []


def test_card_saved_before_the_new_fields_comes_complete(database):  # noqa: F811
    with client() as ana:
        login(ana)
        shop = ana.post("/api/company/profiles", json=SHOP).json()["id"]
        with database() as conn:
            conn.execute("UPDATE company_cards SET profile = profile - 'visit_length' - 'cancel_rule' - 'visit_place' WHERE id = %s", (shop,))
        [card] = [card for card in ana.get("/api/company/profiles").json()["cards"] if card["id"] == shop]
        # A tela Empresa conta todos os campos: faltando um, ela não abria.
        assert set(card["profile"]) == set(company.CompanyProfile.model_fields) and card["profile"]["cancel_rule"] == ""


def test_new_space_starts_without_any_company(database):  # noqa: F811
    member()
    with client() as ana, client() as colleague, client() as other:
        login(ana)
        login(colleague, "colega@demo.local")
        login(other, "bruno@demo.local")
        assert ana.put("/api/company/profile", json=CLINIC).status_code == 204
        me = ana.get("/api/me").json()
        space = ana.post("/api/spaces", json={"name": "Loja nova", "members": []}).json()["id"]
        assert ana.post("/api/spaces/open", json={"space_id": space}).status_code == 204

        def text():
            with connect() as conn:
                row = conn.execute("SELECT owner_id FROM team_spaces WHERE id = %s", (space,)).fetchone()
                return memory.company_text(conn, me["company_id"], row["owner_id"])

        def today():
            seen = ana.get("/api/dashboard/today").json()
            return seen["choose_company"], [step["done"] for step in seen["checklist"]]

        # Nada da clínica passa para o espaço: nem o checklist, nem o que os bots sabem.
        assert today() == (True, [False, False, False])
        assert "Clínica" not in text() and "Não adivinhe" in text()
        assert all(card["spaces"] == [] for card in ana.get("/api/company/profiles").json()["cards"])
        # Só quem administra o espaço escolhe, e só entre as fichas da própria empresa.
        for person in (colleague, other):
            assert person.post("/api/spaces/card", json={"space_id": space, "card_id": None}).status_code == 404
        foreign = other.post("/api/company/profiles", json=SHOP).json()["id"]
        assert ana.post("/api/spaces/card", json={"space_id": space, "card_id": foreign}).status_code == 404
        shop = ana.post("/api/company/profiles", json={**SHOP, "hours": "", "delivery": ""}).json()["id"]
        assert ana.post("/api/spaces/card", json={"space_id": space, "card_id": shop}).status_code == 204
        assert today() == (False, [False, False, False]) and "Loja Sol" in text()
        # Escolher a principal continua valendo, agora de propósito.
        assert ana.post("/api/spaces/card", json={"space_id": space, "card_id": None}).status_code == 204
        assert "Clínica Flor" in text() and today()[0] is False
