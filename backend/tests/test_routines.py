"""Rotinas do bot: um trabalho livre (ex.: notícias) que roda sozinho no horário combinado."""

from datetime import datetime, time, timezone

import pytest

from tests.test_events import chat, make_bot
from tests.test_flow import client, database, login  # noqa: F401
from tests.test_flow import pytestmark as needs_database

NEWS = "Me manda as principais notícias de IA todo dia às 8h"


def ask(browser, bot_id, content):
    response = browser.post("/api/chat", json={"content": content, "bot_id": bot_id})
    assert response.status_code == 204, response.text
    return chat(browser, bot_id)[-1]


def due_now(database, routine_id):  # noqa: F811
    with database() as conn:
        conn.execute(
            "UPDATE routines SET next_run_at = clock_timestamp() WHERE id = %s", (routine_id,)
        )


def work(database):  # noqa: F811
    from app import jobs
    from app.worker import process_routine

    with database() as conn:
        while process_routine(conn) or jobs.process_one(conn):
            pass


def test_daily_schedule_follows_the_local_clock(monkeypatch):
    from app import routines

    monkeypatch.setattr(routines, "TIMEZONE", "America/Sao_Paulo")
    # 10:00 UTC = 07:00 em São Paulo: a rotina das 8h roda hoje, às 11:00 UTC.
    now = datetime(2026, 12, 10, 10, 0, tzinfo=timezone.utc)
    assert routines.next_run(1440, "08:00", now) == datetime(2026, 12, 10, 11, 0, tzinfo=timezone.utc)
    # Logo depois de rodar às 8h, a próxima é amanhã; a cada 2 dias, depois de amanhã.
    ran = datetime(2026, 12, 10, 11, 0, 5, tzinfo=timezone.utc)
    assert routines.next_run(1440, time(8, 0), ran, after_run=True).day == 11
    assert routines.next_run(2880, time(8, 0), ran, after_run=True).day == 12
    assert routines.next_run(60, None, now) == datetime(2026, 12, 10, 11, 0, tzinfo=timezone.utc)
    assert routines.normalize(5, None) == (routines.MIN_INTERVAL, None)
    assert routines.normalize(600, "09:00") == (1440, "09:00")
    assert routines.schedule_label(1440, "08:00") == "todo dia às 08:00"
    assert routines.schedule_label(10080, None) == "toda semana"


@needs_database
def test_web_watch_conversion_validates_schedule_before_card(database):  # noqa: F811
    with client() as browser:
        login(browser)
        bot_id = make_bot(browser, "Vigia de notícias")
        for message in (
            "Fica de olho nas notícias a cada 5 minutos",
            "Fica de olho nas notícias a cada 8 dias",
            "Fica de olho nas notícias toda segunda-feira",
        ):
            result = ask(browser, bot_id, message)
            assert result["kind"] == "text", result
        card = ask(browser, bot_id, "Fica de olho nas notícias todo dia às 8h")
        assert card["kind"] == "routine", card
        assert card["payload"]["interval_minutes"] == 1440
        assert card["payload"]["at"] == "08:00"


@needs_database
def test_bot_proposes_a_news_routine_and_it_runs_after_confirmation(database):  # noqa: F811
    with client() as browser:
        login(browser)
        bot_id = make_bot(browser, "Notícias")
        card = ask(browser, bot_id, NEWS)
        assert card["kind"] == "routine", card
        assert card["payload"]["stage"] == "proposal"
        assert card["payload"]["status"] == "proposed"
        assert card["payload"]["at"] == "08:00"
        assert card["payload"]["schedule"] == "todo dia às 08:00"
        # Nada roda nem aparece em Tarefas antes do OK.
        assert browser.get("/api/routines").json() == []

        confirmed = browser.post(f"/api/routine-proposals/{card['id']}/confirm")
        assert confirmed.status_code == 201, confirmed.text
        routine = confirmed.json()
        assert routine["action"] == "run_goal" and routine["goal"] == NEWS
        assert routine["at"] == "08:00" and routine["bot_name"] == "Notícias"
        again = browser.post(f"/api/routine-proposals/{card['id']}/confirm")
        assert again.json()["id"] == routine["id"]
        assert "Rotina criada" in chat(browser, bot_id)[-1]["content"]

        listed = browser.get("/api/routines").json()
        assert [item["id"] for item in listed] == [routine["id"]]
        assert listed[0]["goal"] == NEWS

        due_now(database, routine["id"])
        work(database)
        messages = chat(browser, bot_id)
        run = next(m for m in messages if m["kind"] == "routine" and m["payload"]["stage"] == "run")
        assert run["payload"]["status"] == "done"
        assert run["payload"]["routine_id"] == routine["id"]
        assert messages[-1]["bot_name"] == "Notícias"
        assert messages[-1]["content"].startswith("Rotina feita no modo demonstração")

        after = browser.get("/api/routines").json()[0]
        assert after["last_run_at"] and after["last_error"] is None
        # Diária às 8h: a próxima fica ancorada no horário local, não em "agora + 24h".
        with database() as conn:
            local = conn.execute(
                "SELECT to_char(next_run_at AT TIME ZONE 'America/Sao_Paulo', 'HH24:MI') AS at "
                "FROM routines WHERE id = %s",
                (routine["id"],),
            ).fetchone()["at"]
        assert local == "08:00"


@needs_database
def test_a_quiet_run_keeps_its_summary_on_the_card(database):  # noqa: F811
    with client() as browser:
        login(browser)
        bot_id = make_bot(browser, "Radar")
        routine = browser.post("/api/routines", json={
            "bot_id": bot_id, "action": "run_goal", "interval_minutes": 60, "goal": "Ver o preço do dólar",
        }).json()
        browser.post(f"/api/routines/{routine['id']}/run")
        work(database)
        first = [m for m in chat(browser, bot_id) if m["kind"] == "routine"][-1]
        assert first["payload"]["status"] == "done" and not first["payload"].get("quiet")
        assert first["payload"]["result"].startswith("Rotina feita no modo demonstração")
        before = len(chat(browser, bot_id))

        browser.post(f"/api/routines/{routine['id']}/run")
        work(database)
        messages = chat(browser, bot_id)
        # Sem novidade: só o card novo, com o resumo dentro; nenhuma mensagem solta depois dele.
        assert len(messages) == before + 1
        quiet = messages[-1]
        assert quiet["kind"] == "routine" and quiet["payload"]["status"] == "done"
        assert quiet["payload"]["quiet"] is True
        assert quiet["payload"]["result"] == "Nada novo desde a última execução, no modo demonstração."


@needs_database
def test_tasks_screen_creates_runs_pauses_and_deletes_routines(database):  # noqa: F811
    with client() as browser:
        login(browser)
        bot_id = make_bot(browser, "Radar")
        body = {"bot_id": bot_id, "action": "run_goal", "interval_minutes": 60,
                "goal": "Ver o preço do dólar e me dizer se passou de R$ 6"}
        created = browser.post("/api/routines", json=body)
        assert created.status_code == 201, created.text
        routine = created.json()
        assert routine["interval_minutes"] == 60 and routine["at"] is None
        # Duas rotinas do mesmo bot convivem.
        other = browser.post("/api/routines", json={**body, "goal": "Resumo do mercado"})
        assert other.status_code == 201
        assert len(browser.get("/api/routines", params={"bot_id": bot_id}).json()) == 2

        assert browser.post("/api/routines", json={**body, "goal": ""}).status_code == 422
        assert browser.post("/api/routines", json={**body, "bot_id": None}).status_code == 422
        assert browser.post(
            "/api/routines", json={**body, "action": "check_missing_leads"}
        ).status_code == 422

        paused = browser.post(f"/api/routines/{routine['id']}", json={"active": False})
        assert paused.json()["active"] is False
        ran = browser.post(f"/api/routines/{routine['id']}/run")
        assert ran.status_code == 202 and ran.json()["active"] is True
        work(database)
        runs = [m for m in chat(browser, bot_id) if m["kind"] == "routine"]
        assert len(runs) == 1 and runs[0]["payload"]["status"] == "done"

        assert browser.delete(f"/api/routines/{routine['id']}").status_code == 204
        assert browser.delete(f"/api/routines/{routine['id']}").status_code == 404
        assert len(browser.get("/api/routines").json()) == 1


@needs_database
def test_watching_the_news_requires_a_frequency_and_cancel_keeps_nothing(database):  # noqa: F811
    with client() as browser:
        login(browser)
        bot_id = make_bot(browser, "Manchete")
        clarification = ask(browser, bot_id, "Fica de olho nas notícias sobre o Banco Central")
        assert clarification["kind"] == "text"
        assert "frequência" in clarification["content"]

        card = ask(browser, bot_id, "Fica de olho nas notícias sobre o Banco Central a cada 2 horas")
        assert card["kind"] == "routine"
        assert card["payload"]["interval_minutes"] == 120
        assert "Banco Central" in card["payload"]["goal"]
        assert browser.post(f"/api/routine-proposals/{card['id']}/cancel").status_code == 204
        assert browser.post(f"/api/routine-proposals/{card['id']}/confirm").status_code == 409
        assert browser.get("/api/routines").json() == []
        assert browser.get("/api/watches").json()["watches"] == []


@needs_database
def test_a_run_still_in_progress_is_not_doubled(database):  # noqa: F811
    from app.worker import process_routine

    with client() as browser:
        login(browser)
        bot_id = make_bot(browser, "Lento")
        routine = browser.post("/api/routines", json={
            "bot_id": bot_id, "action": "run_goal", "interval_minutes": 15, "goal": "Pesquisar algo",
        }).json()
        due_now(database, routine["id"])
        with database() as conn:
            assert process_routine(conn)
        due_now(database, routine["id"])
        with database() as conn:
            assert process_routine(conn)
        after = browser.get("/api/routines").json()[0]
        assert "anterior ainda não tinha terminado" in after["last_error"]
        assert len([m for m in chat(browser, bot_id) if m["kind"] == "routine"]) == 1


@needs_database
def test_watch_can_be_created_from_the_watches_screen(database):  # noqa: F811
    with client() as browser:
        login(browser)
        bot_id = make_bot(browser, "Sentinela")
        created = browser.post("/api/watches", json={
            "bot_id": bot_id, "source": "inbox", "what": "Avisos do sistema",
            "urgent_when": "servidor parado", "interval_minutes": 5,
        })
        assert created.status_code == 201, created.text
        assert created.json()["key"].startswith("zzw_")
        assert created.json()["watch"]["bot_name"] == "Sentinela"
        assert "Vigia ligado" in chat(browser, bot_id)[-1]["content"]
        assert len(browser.get("/api/watches").json()["watches"]) == 1
        assert browser.post("/api/watches", json={
            "bot_id": bot_id, "source": "noticias", "what": "x",
        }).status_code == 422


def ask_for_login(monkeypatch, fake):
    from app.providers import AskUser, MockProvider

    monkeypatch.setattr(MockProvider, "browse_step",
                        lambda self, context: AskUser(do="ask", question="Entre na sua conta."))


def run_out_of_steps(monkeypatch, fake):
    from app import agent

    monkeypatch.setattr(agent, "MAX_STEPS", 0)


def browser_breaks(monkeypatch, fake):
    from app import browser

    def gone(bot_id):
        raise browser.BrowserUnavailable("O navegador dos bots está indisponível.")

    monkeypatch.setattr("app.browser.agent_snapshot", gone)


def person_stops(monkeypatch, fake):
    fake.states = [{"stopped": True}]


@needs_database
@pytest.mark.parametrize("setup, outcome", [
    (None, "done"),
    (ask_for_login, "ask"),
    (run_out_of_steps, "limit"),
    (browser_breaks, "error"),
    (person_stops, "stopped"),
])
def test_a_routine_that_needs_a_site_reports_how_the_browser_ended(
    database, monkeypatch, setup, outcome,  # noqa: F811
):
    from app.providers import Browse, MockProvider
    from tests.test_agent import FakeBrowser

    real = MockProvider.choose

    def choose(self, context):
        if context.routine:
            return Browse(goal="Ler as manchetes", url="https://example.com/news")
        return real(self, context)

    monkeypatch.setattr(MockProvider, "choose", choose)
    fake = FakeBrowser()
    fake.install(monkeypatch)
    if setup:
        setup(monkeypatch, fake)
    with client() as browser:
        login(browser)
        bot_id = make_bot(browser, "Manchete")
        routine = browser.post("/api/routines", json={
            "bot_id": bot_id, "action": "run_goal", "interval_minutes": 1440, "at": "07:30",
            "goal": "Ler as manchetes do site",
        }).json()
        assert routine["at"] == "07:30"
        due_now(database, routine["id"])
        work(database)
        messages = chat(browser, bot_id)
        run = next(m for m in messages if m["kind"] == "routine")
        page = next(m for m in messages if m["kind"] == "browse")
        assert page["payload"]["status"] == outcome
        # O card da rotina não diz "Feito" quando o navegador não entregou o resultado.
        assert run["payload"]["status"] == outcome
        assert run["payload"]["step"] is None
        assert messages[-1]["bot_name"] == "Manchete"
        if outcome == "done":
            assert fake.acts[0] == "Abrindo example.com" and fake.finished
