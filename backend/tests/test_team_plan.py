"""O `+` → Uma equipe: onde ela trabalha, o que vai fazer e o que nasce de uma vez só."""

import json
from concurrent.futures import ThreadPoolExecutor

import pytest

from app import company, team_plan
from app.providers import ProviderError
from tests.test_company import member
from tests.test_flow import client, database, login  # noqa: F401
from tests.test_flow import pytestmark  # noqa: F401
from tests.test_spaces import enter, names, new_bot, new_space, person

GOAL = "Atender clientes no WhatsApp\nRecuperar vendas paradas"
STORE = company.CompanyProfile(segment="Loja de roupas")


class Writer:
    """IA de mentira que devolve o que o teste mandar."""

    def __init__(self, answer):
        self.answer = answer if isinstance(answer, str) else json.dumps({"bots": answer})

    def complete(self, system, text, images=None, kind="browse"):
        self.asked = text
        return self.answer


def custom(**changes):
    return {"name": "Maia", "role": "Conteúdo", "why": "Escreve os posts da semana.", "focus": "custom",
            "tone": "playful", "instructions": "Escreva três ideias de post por semana e me mostre."} | changes


def plan(browser, goal=GOAL, **place):
    answer = browser.post("/api/spaces/team/plan", json={"goal": goal, **place})
    assert answer.status_code == 200, answer.text
    return [item["bot"] for item in answer.json()]


def create(browser, bots, key="equipe-teste-1", **place):
    return browser.post("/api/spaces/team/create", json={"goal": GOAL, "bots": bots, "idempotency_key": key, **place})


def test_ai_mixes_ready_roles_with_new_bots():
    writer = Writer([{"ready": "service"}, custom(), {"ready": "service"}, {"ready": "nada"}, custom(name="Lia", focus="x")])
    team = team_plan.plan(writer, STORE, GOAL, {"maia"})
    # O papel pronto vem com o texto da loja, repetido sai, e nome ocupado troca.
    assert [item.role for item in team] == ["Atendimento", "Conteúdo", "Conteúdo"]
    assert "Só envie depois que eu aprovar." in team[0].bot.instructions
    assert len({item.bot.name for item in team}) == 3 and "Maia" not in {item.bot.name for item in team}
    assert team[2].bot.focus == "custom" and all(item.picked for item in team)
    assert GOAL in writer.asked and "Loja de roupas" in writer.asked


def test_health_rule_reaches_bots_written_by_the_ai():
    [bot] = team_plan.plan(Writer([custom()]), company.CompanyProfile(segment="Clínica odontológica"), GOAL, set())
    assert "Não dê diagnóstico" in bot.bot.instructions


@pytest.mark.parametrize("answer", ["não sei", "[]", [], [custom(name="")], [custom(instructions="")], ["Lia"]])
def test_useless_answer_is_an_error_and_not_an_empty_team(answer):
    with pytest.raises(ProviderError):
        team_plan.plan(Writer(answer), STORE, GOAL, set())


def test_without_external_ai_the_words_choose_the_roles():
    def roles(goal):
        return [item.role for item in team_plan.by_words(company.ready_team(STORE), goal)]

    assert roles(GOAL) == ["Atendimento", "Vendas"]
    assert roles("Organizar as contas a pagar") == ["Financeiro"]
    assert roles("Cuidar de tudo") == ["Atendimento", "Vendas", "Pedidos e pós-venda"]


def test_team_is_born_with_the_new_space_and_opens_it(database):  # noqa: F811
    member()
    with client() as ana, client() as colleague:
        login(ana)
        login(colleague, "colega@demo.local")
        bots = plan(ana)
        assert [bot["name"] for bot in bots] == ["Lia", "Téo"]
        assert ana.get("/api/spaces").json()["spaces"] == []  # sugerir não cria nada
        made = create(ana, bots, space={"name": "Loja", "members": [person("colega@demo.local")]})
        assert made.status_code == 201, made.text
        assert ana.get("/api/me").json()["space"]["id"] == made.json()["space_id"]
        assert names(ana) == ["Lia", "Téo"]
        hello, steps = ana.get("/api/chat", params={"bot_id": made.json()["bots"][0]["id"]}).json()
        assert "“Atender clientes no WhatsApp; Recuperar vendas paradas”" in hello["content"] and "Téo" in hello["content"] and len(hello["payload"]["suggestions"]) == 3
        assert steps["payload"]["action"] == "first_steps" and steps["content"].startswith("Para começar")
        # A colega participa, mas continua onde estava até abrir o espaço.
        assert names(colleague) == [] and enter(colleague, made.json()["space_id"]) == 204
        assert names(colleague) == ["Lia", "Téo"]


def test_existing_space_keeps_its_bots_and_names_do_not_clash(database):  # noqa: F811
    with client() as ana:
        login(ana)
        space = new_space(ana)
        enter(ana, space)
        new_bot(ana, "Lia")
        assert "Lia" not in [bot["name"] for bot in plan(ana, space_id=space)]
        # Alguém criou outro bot com o mesmo nome entre a sugestão e a criação.
        team = [{"name": "Lia", "focus": "messages", "instructions": "Responda clientes."}]
        assert create(ana, team, space_id=space).status_code == 201
        assert sorted(names(ana)) == ["Lia", "Lia 2"]


def test_nothing_is_left_behind_when_it_fails(database):  # noqa: F811
    with client() as ana:
        login(ana)
        bots = plan(ana)
        broken = [bots[0], {**bots[1], "name": "ZaiZai"}]  # nome reservado: o segundo bot falha
        assert create(ana, broken, space={"name": "Loja"}).status_code == 409
        assert ana.get("/api/spaces").json()["spaces"] == [] and ana.get("/api/me").json()["space"] is None
        assert create(ana, bots, space={"name": "Loja"}).status_code == 201
        assert create(ana, bots, key="outra-equipe", space={"name": "loja"}).status_code == 409


def test_double_click_creates_one_team(database):  # noqa: F811
    with client() as ana:
        login(ana)
        bots = plan(ana)
        with ThreadPoolExecutor(2) as pool:
            answers = list(pool.map(lambda _: create(ana, bots, space={"name": "Loja"}), range(2)))
        assert sorted(answer.status_code for answer in answers) == [200, 201]
        assert answers[0].json()["space_id"] == answers[1].json()["space_id"]
        assert names(ana) == ["Lia", "Téo"] and len(ana.get("/api/spaces").json()["spaces"]) == 1


def test_only_members_of_the_same_company_can_add_a_team(database):  # noqa: F811
    member()
    with client() as ana, client() as colleague, client() as other:
        login(ana)
        login(colleague, "colega@demo.local")
        login(other, "bruno@demo.local")
        bots, space = plan(ana), new_space(ana)
        for outsider in (colleague, other):
            assert create(outsider, bots, space_id=space).status_code in (403, 404)
            assert outsider.post("/api/spaces/team/plan", json={"goal": GOAL, "space_id": space}).status_code in (403, 404)
        # Bruno é de outra empresa.
        assert create(ana, bots, space={"name": "Loja", "members": [person("bruno@demo.local")]}).status_code == 422
        assert create(ana, bots).status_code == 422  # sem lugar
        assert create(ana, bots, space_id=space, space={"name": "Loja"}).status_code == 422


def test_repeating_the_request_after_leaving_the_space_shows_nothing(database):  # noqa: F811
    member()
    with client() as ana, client() as colleague:
        login(ana)
        login(colleague, "colega@demo.local")
        bots = plan(colleague)
        first = create(colleague, bots, space={"name": "Loja", "members": [person("ana@demo.local")]})
        assert first.status_code == 201, first.text
        assert create(colleague, bots, space={"name": "Loja"}).json()["bots"] == first.json()["bots"]
        with database() as conn:
            conn.execute("DELETE FROM team_space_members WHERE user_id = %s", (person("colega@demo.local"),))
        again = create(colleague, bots, space={"name": "Loja"})
        assert again.status_code == 409 and "instructions" not in again.text
