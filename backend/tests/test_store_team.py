"""Equipe da loja: instruções próprias, WhatsApp só na Lia e rotina sugerida na hora certa."""

from app import company, connections, store_team
from app.providers import RoutineRequest
from tests.test_flow import client, database, login  # noqa: F401
from tests.test_flow import pytestmark  # noqa: F401
from tests.test_inbox import inbox


def store(**card):
    return company.suggest_team(company.CompanyProfile(segment="Loja de roupas", **card), set())


def hatch(browser):
    made = browser.post("/api/company/team", json={"bots": [item.bot.model_dump() for item in store()[:3]]})
    assert made.status_code == 201, made.text
    return {bot["name"]: bot["id"] for bot in made.json()}


def connect(database, bot, *statuses):  # noqa: F811
    with database() as conn, conn.transaction():
        for status in statuses:
            connections.record(conn, bot, "whatsapp", status)


def test_store_gets_its_own_texts_and_other_businesses_do_not():
    lia, teo, bia = store()[:3]
    assert [store_team.role_of(item.bot.instructions) for item in (lia, teo, bia)] == ["service", "sales", "orders"]
    assert [item.bot.default_plugins for item in (lia, teo, bia)] == [["whatsapp"], [], []]
    assert all("Só envie depois que eu aprovar." in item.bot.instructions for item in (lia, teo, bia))
    office = company.suggest_team(company.CompanyProfile(segment="Contabilidade"), set())
    assert [store_team.role_of(item.bot.instructions) for item in office[:3]] == [None, None, None]
    # Pedir a equipe da loja não muda o texto padrão das outras.
    assert company.TEAM["service"].bot.instructions == office[0].bot.instructions
    assert all(isinstance(item, RoutineRequest) for item in store_team.ROUTINES.values())


def test_routine_waits_for_the_connection_and_for_the_ok(database):  # noqa: F811
    ana = login(client())
    team = hatch(ana)
    assert inbox(ana)["items"] == []
    connect(database, team["Lia"], "connected", "needs_login", "connected")
    [item] = inbox(ana)["items"]
    assert item["kind"] == "routine" and item["bot"]["name"] == "Lia"
    assert ana.get("/api/tasks").status_code == 200
    with database() as conn:
        assert conn.execute("SELECT count(*) AS n FROM routines").fetchone()["n"] == 0
    message = int(item["id"].removeprefix("rotina-"))
    assert ana.post(f"/api/routine-proposals/{message}/confirm").status_code == 201
    with database() as conn:
        row = conn.execute("SELECT goal, interval_minutes, run_at_time::text AS at FROM routines").fetchone()
    assert (row["goal"], row["interval_minutes"], row["at"]) == (store_team.ROUTINES["service"].goal, 1440, "08:00:00")


def test_the_suggestion_does_not_come_back(database):  # noqa: F811
    ana = login(client())
    team = hatch(ana)
    connect(database, team["Bia"], "connected")
    message = int(inbox(ana)["items"][0]["id"].removeprefix("rotina-"))
    assert ana.post(f"/api/routine-proposals/{message}/cancel").status_code == 204
    with database() as conn, conn.transaction():
        conn.execute("DELETE FROM bot_connections")
    connect(database, team["Bia"], "connected")
    assert inbox(ana)["items"] == []


def test_other_bots_and_apps_get_no_store_routine(database):  # noqa: F811
    ana = login(client())
    team = hatch(ana)
    with database() as conn, conn.transaction():
        connections.record(conn, team["Lia"], "instagram", "connected")
        conn.execute("UPDATE bots SET instructions = 'Cuide das mensagens.' WHERE id = %s", (team["Téo"],))
        connections.record(conn, team["Téo"], "whatsapp", "connected")
    assert inbox(ana)["items"] == []


def test_long_instructions_are_accepted_up_to_the_limit_on_screen(database):  # noqa: F811
    """O banco recusava acima de 1.500 caracteres, e a tela aceita 4.000."""
    ana = login(client())
    for size in (1600, 4000):
        text = ("Responda com calma. " * 300)[:size - 1] + "."
        bot = {"name": f"Bot {size}", "focus": "messages", "instructions": text}
        made = ana.post("/api/bots", json=bot)
        assert made.status_code == 201, made.text
        saved = made.json()["instructions"]
        assert saved.startswith(text) and len(saved) <= 4000
        # O que a tela carrega precisa poder ser salvo de volta.
        assert ana.post(f"/api/bots/{made.json()['id']}", json={**bot, "instructions": saved}).status_code == 200
