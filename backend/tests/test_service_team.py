"""Produto, serviço ou os dois: o que muda na equipe e no que todo bot sabe."""

import pytest

from app import company, connections, service_team, store_team
from app.db import connect
from app.providers import RoutineRequest
from tests.test_flow import client, database, login  # noqa: F401
from tests.test_flow import pytestmark  # noqa: F401
from tests.test_inbox import inbox

SALON = company.CompanyProfile(sells="services", segment="Salão de beleza")
REPAIR = company.CompanyProfile(sells="services", segment="Instalação de ar-condicionado")


def team(**card):
    return company.suggest_team(company.CompanyProfile(**card), set())


def test_what_the_person_says_beats_the_segment():
    assert company.trade(company.CompanyProfile(segment="Loja de celular", sells="services")) == "services"
    assert company.trade(company.CompanyProfile(segment="Agência de marketing")) == "services"
    assert company.trade(company.CompanyProfile(segment="Loja de roupas")) == "products"
    assert company.trade(company.CompanyProfile(segment="Cooperativa")) == ""
    assert company.trade(company.CompanyProfile(segment="Doceria", about="Doces para eventos.")) == ""


@pytest.mark.parametrize(("card", "roles", "people"), [
    ({"sells": "products", "segment": "Doceria"}, ["Atendimento", "Vendas", "Pedidos e pós-venda"], ["Lia", "Téo", "Bia"]),
    ({"sells": "services", "segment": "Agência"}, ["Atendimento", "Orçamentos", "Serviços em andamento"], ["Lia", "Téo", "Davi"]),
    ({"sells": "services", "segment": "Barbearia"}, ["Atendimento", "Agenda", "Financeiro"], ["Lia", "Bia", "Nina"]),
    ({"sells": "both", "segment": "Vidraçaria"}, ["Atendimento", "Vendas", "Pedidos e pós-venda"], ["Lia", "Téo", "Bia"]),
    ({"sells": "both", "segment": "Pet shop"}, ["Atendimento", "Agenda", "Pedidos e pós-venda"], ["Lia", "Bia", "Cora"]),
])
def test_team_follows_what_the_company_sells(card, roles, people):
    made = team(**card)
    assert [item.role for item in made if item.picked] == roles
    assert [item.bot.name for item in made if item.picked] == people
    assert len({item.bot.name for item in made}) == 4


def test_service_company_gets_its_own_texts():
    for profile in (SALON, REPAIR):
        ready = company.ready_team(profile)
        assert "orders" not in ready
        for key, text in service_team.INSTRUCTIONS.items():
            assert ready[key].bot.instructions == text and "Só envie depois que eu aprovar." in text
            assert ready[key].bot.default_plugins == (["whatsapp"] if key == "service" else [])
    both = company.ready_team(company.CompanyProfile(sells="both", segment="Vidraçaria"))
    assert both["service"].bot.instructions == store_team.INSTRUCTIONS["service"] + service_team.ALSO["service"]
    # Clínica que também vende creme atende como clínica, não como loja.
    clinic = company.ready_team(company.CompanyProfile(sells="both", segment="Clínica de estética"))["service"].bot.instructions
    assert clinic.startswith(service_team.INSTRUCTIONS["service"]) and "atendimento da loja" not in clinic
    assert "também vende produtos" in clinic and "Não dê diagnóstico" in clinic
    assert "jobs" not in company.ready_team(company.CompanyProfile(sells="products"))


def test_health_rule_reaches_everyone_who_talks_to_patients():
    ready = company.ready_team(company.CompanyProfile(sells="services", segment="Clínica odontológica"))
    assert {key for key, item in ready.items() if "Não dê diagnóstico" in item.bot.instructions} == set(ready) - {"finance"}


def test_every_text_has_its_own_routine():
    seen = set()
    for module in (store_team, service_team):
        for key, text in module.INSTRUCTIONS.items():
            role, routine = store_team.routine_for(text + "\nAjuste da pessoa.")
            assert (role, routine) == (key, module.ROUTINES[key]) and isinstance(routine, RoutineRequest)
            seen.add(text.split("\n", 1)[0])
    assert len(seen) == len(store_team.INSTRUCTIONS) + len(service_team.INSTRUCTIONS)
    assert store_team.routine_for("Cuide das mensagens.") is None


def test_every_bot_knows_what_the_company_sells():
    text = company.text(company.CompanyProfile(sells="services", services="Limpeza — R$ 180", delivery="Pix"))
    assert text.splitlines()[0].startswith("O que a empresa vende: serviços.")
    assert "Serviços, com preços: Limpeza" in text and "Onde atende e pagamento: Pix" in text
    assert "Entrega, pagamento e trocas: Pix" in company.text(company.CompanyProfile(sells="products", delivery="Pix"))
    # Quem ainda não respondeu continua com a ficha de antes.
    assert "vende" not in company.text(company.CompanyProfile(delivery="Pix"))


def test_draft_prefers_the_person_then_the_ai_then_the_segment():
    class Fake:
        def __init__(self, sells):
            self.answer = '{"sells": %s, "segment": "Salão"}' % sells

        def complete(self, _system, text, **_kwargs):
            self.asked = text
            return self.answer

    told = Fake('"products"')
    assert company.draft(told, "x", "both").sells == "both"  # type: ignore[arg-type]
    assert "vende produtos e serviços." in told.asked
    assert company.draft(Fake('"products"'), "x").sells == "products"  # type: ignore[arg-type]
    for unknown in ('"serviço"', "null", "[]"):
        assert company.draft(Fake(unknown), "x").sells == "services"  # type: ignore[arg-type]


def test_answer_is_saved_and_connection_suggests_the_service_routine(database):  # noqa: F811
    with client() as ana:
        login(ana)
        card = {"sells": "services", "segment": "Instalação de ar-condicionado"}
        assert ana.put("/api/company/profile", json={**card, "sells": "tudo"}).status_code == 422
        assert ana.put("/api/company/profile", json=card).status_code == 204
        assert ana.get("/api/company/profile").json()["profile"]["sells"] == "services"
        bots = [item["bot"] for item in ana.get("/api/company/team").json() if item["picked"]]
        made = {bot["name"]: bot["id"] for bot in ana.post("/api/company/team", json={"bots": bots}).json()}
        with connect() as conn, conn.transaction():
            connections.record(conn, made["Davi"], "whatsapp", "connected")
        [item] = inbox(ana)["items"]
        assert item["bot"]["name"] == "Davi" and item["kind"] == "routine"
        with connect() as conn:
            goal = conn.execute("SELECT payload->>'goal' AS goal FROM messages WHERE kind = 'routine'").fetchone()["goal"]
        assert goal == service_team.ROUTINES["jobs"].goal


def test_booking_rules_are_only_for_who_books():
    rules = "Sessão de 50 min, 10 de intervalo, online."
    assert rules in company.text(company.CompanyProfile(sells="services", booking=rules))
    shop = company.CompanyProfile(sells="products", booking=rules)
    assert rules not in company.text(shop) and "booking" not in shop.completeness["missing"]
    assert shop.completeness["total"] == company.CompanyProfile(sells="services").completeness["total"] - 4
    timed = company.CompanyProfile(sells="services", visit_length="50 minutos", visit_place="both", cancel_rule="Até 24 horas antes")
    known = company.text(timed)
    assert "50 minutos" in known and "online ou presencial" in known and "Até 24 horas antes" in known
    shop_text = company.text(timed.model_copy(update={"sells": "products"}))
    assert "50 minutos" not in shop_text and "online" not in shop_text and "24 horas" not in shop_text


def test_tools_follow_the_segment(database):  # noqa: F811
    def tools(**card):
        return company.suggest_tools(company.CompanyProfile(**card))

    assert tools(segment="Clínica de psicologia")[:2] == ["google-agenda", "calendly"]
    assert tools(segment="Loja de roupas")[:3] == ["nuvemshop", "mercadolivre", "mercadopago"] and "google-agenda" not in tools(segment="Loja de roupas")
    with client() as browser:
        login(browser)
        browser.put("/api/company/profile", json={"name": "Sol", "sells": "services", "segment": "Barbearia"})
        assert browser.get("/api/company/tools").json()[0] == "google-agenda"
