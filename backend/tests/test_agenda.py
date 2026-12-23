"""Agenda de clientes: conta dos horários, marcação com convite e simulação que não cria nada."""

import json
from contextlib import nullcontext
from datetime import date, datetime, timedelta
from types import SimpleNamespace
from uuid import UUID, uuid4

import httpx
import pytest
from pydantic import ValidationError

from app import agenda, autonomy, company, google_plugins, google_reads, jobs, memory
from app.integrations import IntegrationOwner
from app.providers import BotProfile, UseTool
from tests.test_company import member
from tests.test_events import make_bot
from tests.test_flow import client, database, login  # noqa: F401
from tests.test_flow import pytestmark as needs_database

RULES = {
    "services": [{"name": "Sessão", "minutes": 50, "place": "online"}, {"name": "Avaliação", "minutes": 60},
                 {"name": "Visita", "minutes": 30, "place": "cliente"}],
    "windows": [{"day": 0, "start": "09:00", "end": "12:00"}, {"day": 0, "start": "13:00", "end": "15:00"},
                {"day": 1, "start": "09:00", "end": "11:00"}],
    "buffer": 10, "notice_hours": 24, "ahead_days": 30, "address": "Rua A, 10", "cancel": "Remarca até 24h antes.",
}
MONDAY = date(2027, 1, 4)
ZONE = agenda.Rules(**RULES).zone
NOW = datetime(2027, 1, 1, 9, tzinfo=ZONE)


def rules(**changes):
    return agenda.Rules(**{**RULES, **changes})


def at(hour, minute=0, day=MONDAY):
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=ZONE)


def none(_begin, _end):
    return []


class Google:
    """Agenda Google de mentira: guarda o que foi pedido e o que está marcado."""

    def __init__(self, *events):
        self.events, self.calls = {item["id"]: item for item in events}, []

    def __call__(self, request):
        self.calls.append((request.method, request.url.path.rsplit("/", 1)[-1], dict(request.url.params),
                           json.loads(request.content) if request.content else None))
        method, last = request.method, request.url.path.rsplit("/", 1)[-1]
        if method == "GET" and last == "events":
            return httpx.Response(200, json={"items": list(self.events.values())})
        if method == "POST":
            event = {"id": f"novo{len(self.events)}", "htmlLink": "https://calendar.google.com/x",
                     "hangoutLink": "https://meet.google.com/abc", **json.loads(request.content)}
            self.events[event["id"]] = event
            return httpx.Response(200, json=event)
        if last not in self.events:
            return httpx.Response(404)
        if method == "DELETE":
            del self.events[last]
            return httpx.Response(204)
        if method == "PATCH":
            self.events[last] |= json.loads(request.content)
        return httpx.Response(200, json=self.events[last])

    @property
    def writes(self):
        return [call for call in self.calls if call[0] != "GET"]

    def calendar(self):
        return agenda.Calendar(httpx.Client(transport=httpx.MockTransport(self)), {})


def event(start, end, **extra):
    return {"id": "evento1", "start": {"dateTime": start.isoformat()}, "end": {"dateTime": end.isoformat()}, **extra}


BOOKED = {"summary": "Sessão - Maria", "extendedProperties": {"private": agenda.MARK},
          "attendees": [{"email": "maria@example.test", "responseStatus": "accepted"}]}


def test_free_hours_respect_duration_gap_lunch_and_appointments():
    found = agenda.free(rules(), 50, [], MONDAY, MONDAY + timedelta(days=6), NOW)
    assert found == {MONDAY: ["09:00", "10:00", "11:00", "13:00", "14:00"], MONDAY + timedelta(days=1): ["09:00", "10:00"]}
    # Ocupado das 9h20 às 10h05: com 10 min de intervalo, o próximo quarto de hora é 10h15.
    busy = [(at(9, 20), at(10, 5))]
    assert agenda.free(rules(), 50, busy, MONDAY, MONDAY, NOW)[MONDAY] == ["10:15", "13:00", "14:00"]
    # Antecedência e limite à frente.
    assert agenda.free(rules(), 50, [], MONDAY, MONDAY, at(9, 30) - timedelta(days=1))[MONDAY][0] == "10:00"
    assert agenda.free(rules(ahead_days=2), 50, [], MONDAY, MONDAY, NOW) == {}


def test_every_offered_hour_can_be_booked():
    busy = [(at(9, 20), at(10, 5)), (at(13, 40), at(13, 50))]
    for day, hours in agenda.free(rules(), 50, busy, MONDAY, MONDAY + timedelta(days=1), NOW).items():
        for hour in hours:
            agenda.check(rules(), agenda.moment_of(rules(), f"{day}T{hour}"), 50, lambda *_: busy, NOW)


@pytest.mark.parametrize(("moment", "reason"), [
    ("2027-01-04T12:00", "fora do atendimento"), ("2027-01-04T11:30", "fora do atendimento"),
    ("2027-01-06T09:00", "fora do atendimento"), ("2027-01-01T10:00", "antecedência"),
    ("2027-03-01T09:00", "30 dias"), ("amanhã às 9h tá?", "formato"), ("2027-01-04T09:30", "ocupado"),
])
def test_refuses_what_the_rules_do_not_allow(moment, reason):
    with pytest.raises(agenda.AgendaError, match=reason):
        agenda.book(rules(), {"servico": "Sessão", "quando": moment, "cliente": "Maria"},
                    lambda *_: [(at(10), at(10, 30))], NOW)


def test_time_with_another_offset_is_the_same_instant():
    assert agenda.moment_of(rules(), "2027-01-04T12:00:00+00:00") == at(9)
    assert agenda.moment_of(rules(timezone="America/Manaus"), "2027-01-04T09:00") == at(10)


def test_what_counts_as_busy_in_the_google_calendar():
    google = Google()
    google.events = {str(number): {"id": str(number), **item} for number, item in enumerate((
        event(at(9), at(10)), event(at(10), at(11), transparency="transparent"), event(at(10), at(11), status="cancelled"),
        event(at(10), at(11), attendees=[{"self": True, "responseStatus": "declined"}]),
        event(at(10), at(11), eventType="workingLocation"),
        {"start": {"date": "2027-01-05"}, "end": {"date": "2027-01-06"}},
    ))}
    for number, item in google.events.items():
        item["id"] = number
    tuesday = MONDAY + timedelta(days=1)
    assert google.calendar().busy(at(0), at(0, day=tuesday), ZONE) == [(at(9), at(10)), (at(0, day=tuesday), at(0, day=tuesday) + timedelta(days=1))]


def test_too_many_events_is_an_error_and_not_a_free_day():
    calendar = agenda.Calendar(httpx.Client(transport=httpx.MockTransport(
        lambda _: httpx.Response(200, json={"items": [], "nextPageToken": "x"}))), {})
    with pytest.raises(agenda.AgendaError, match="demais"):
        calendar.busy(at(0), at(23), ZONE)


def test_booking_invites_only_with_email_and_when_the_company_allows():
    google = Google()
    wanted = {"servico": "sessao", "quando": "2027-01-04T09:00", "cliente": "Maria Silva", "email": "maria@example.test"}
    planned = agenda.plan(google.calendar(), rules(), "agenda_marcar", wanted, NOW)
    assert "segunda, 04/01 às 09:00" in planned.notice and "maria@example.test" in planned.notice
    assert not google.writes  # Só conferiu.
    done = planned.execute(google.calendar())
    [(method, _, params, body)] = google.writes
    assert method == "POST" and params == {"sendUpdates": "all", "conferenceDataVersion": "1"}
    assert body["attendees"] == [{"email": "maria@example.test", "displayName": "Maria Silva"}]
    assert body["end"]["dateTime"] == at(9, 50).isoformat() and body["extendedProperties"]["private"] == agenda.MARK
    assert done["status"] == "marcado" and done["meeting"].startswith("https://meet")
    # O mesmo horário não é marcado duas vezes.
    with pytest.raises(agenda.AgendaError, match="ocupado"):
        agenda.plan(google.calendar(), rules(), "agenda_marcar", wanted, NOW)
    for changed, place in ((rules(invite=False), wanted), (rules(), {**wanted, "email": ""})):
        quiet = agenda.book(changed, place, none, NOW)
        assert quiet.params["sendUpdates"] == "none" and "attendees" not in quiet.body
        assert "não recebe aviso" in quiet.notice


def test_place_of_the_service():
    office = agenda.book(rules(), {"servico": "Avaliação", "quando": "2027-01-04T09:00", "cliente": "Ana"}, none, NOW)
    assert office.body["location"] == "Rua A, 10" and "conferenceData" not in office.body
    visit = {"servico": "Visita", "quando": "2027-01-04T09:00", "cliente": "Ana"}
    with pytest.raises(agenda.AgendaError, match="endereço"):
        agenda.book(rules(), visit, none, NOW)
    assert agenda.book(rules(), {**visit, "local": "Rua B, 2"}, none, NOW).body["location"] == "Rua B, 2"


def test_reschedule_and_cancel_only_touch_what_was_booked_here():
    google = Google(event(at(9), at(9, 50), **BOOKED), {**event(at(13), at(14)), "id": "pessoal", "summary": "Médico"})
    # Encosta nele mesmo, mas não em outro: pode.
    planned = agenda.plan(google.calendar(), rules(), "agenda_remarcar", {"event_id": "evento1", "quando": "2027-01-04T09:30"}, NOW)
    assert "sai de segunda, 04/01 às 09:00 e vai para segunda, 04/01 às 09:30, até 10:20" in planned.notice
    planned.execute(google.calendar())
    assert google.writes[-1][0] == "PATCH" and google.writes[-1][2] == {"sendUpdates": "all"}
    with pytest.raises(agenda.AgendaError, match="ocupado"):
        agenda.plan(google.calendar(), rules(), "agenda_remarcar", {"event_id": "evento1", "quando": "2027-01-04T13:00"}, NOW)
    for tool, extra in (("agenda_cancelar", {}), ("agenda_remarcar", {"quando": "2027-01-04T10:00"})):
        with pytest.raises(agenda.AgendaError, match="marcados por mim"):
            agenda.plan(google.calendar(), rules(), tool, {"event_id": "pessoal", **extra}, NOW)
    planned = agenda.plan(google.calendar(), rules(), "agenda_cancelar", {"event_id": "evento1"}, NOW)
    assert "avisa maria@example.test" in planned.notice
    assert planned.execute(google.calendar())["status"] == "cancelado" and "evento1" not in google.events
    with pytest.raises(agenda.AgendaError, match="Não achei"):
        agenda.plan(google.calendar(), rules(), "agenda_cancelar", {"event_id": "evento1"}, NOW)


def test_arguments():
    ok = google_plugins.drive_arguments
    booking = {"servico": "Sessão", "quando": "2027-01-04T09:00", "cliente": "Maria"}
    assert ok("agenda_marcar", booking) and ok("agenda_marcar", {**booking, "email": "a@b.co"})
    for bad in ({"email": "a@b.co, c@d.co"}, {"email": "nada"}, {"cliente": "Maria\nBcc: x"}, {"cliente": " "}, {"outro": "x"}):
        assert not ok("agenda_marcar", {**booking, **bad})
    assert ok("agenda_horarios", {"servico": "Sessão", "inicio": "2027-01-04"})
    assert not ok("agenda_horarios", {"servico": "Sessão", "inicio": "04/01"})
    assert not ok("agenda_cancelar", {"event_id": "../outra"})


def test_canceling_a_client_always_asks():
    assert autonomy.final_call("agenda_cancelar", {"event_id": "evento1"})
    assert not autonomy.final_call("agenda_marcar", {"servico": "Sessão"})
    assert set(agenda.TOOLS) - {"agenda_horarios"} <= google_plugins.WRITE_TOOLS


@pytest.mark.parametrize("bad", [
    {"services": []}, {"windows": []}, {"services": [{"name": "Sessão", "minutes": 50}, {"name": "sessao", "minutes": 30}]},
    {"windows": [{"day": 0, "start": "12:00", "end": "09:00"}]}, {"timezone": "Europe/Paris"},
    {"windows": [{"day": 0, "start": "09:00", "end": "12:00"}, {"day": 0, "start": "11:00", "end": "13:00"}]},
])
def test_bad_rules_are_refused(bad):
    with pytest.raises(ValidationError):
        rules(**bad)


def test_first_rules_come_from_the_card():
    card = company.CompanyProfile(services="Psicoterapia — R$ 200\n• Avaliação: R$ 300, 1h30\nPsicoterapia — casal",
                                  booking="Sessão de 50 min", contact="Rua A, 10\n(11) 9")
    found = agenda.suggested(card)
    assert [(item.name, item.minutes) for item in found.services] == [("Psicoterapia", 50), ("Avaliação", 90)]
    assert found.address == "Rua A, 10"
    assert agenda.suggested(company.CompanyProfile()).services[0].name == "Atendimento"


def test_calendar_reading_shows_who_confirmed():
    google = Google(event(at(9), at(10), **BOOKED), {**event(at(13), at(14)), "id": "pessoal", "description": "segredo"})
    reader = httpx.Client(transport=httpx.MockTransport(google))
    mine, other = json.loads(google_reads.read(reader, {}, "agenda_consultar", {}))
    assert (mine["event_id"], mine["convite"]) == ("evento1", "confirmou")
    assert "event_id" not in other and "segredo" not in json.dumps(other)


def connect(conn, browser, bot=None):
    me = browser.get("/api/me").json()
    ids = (UUID(me["company_id"]), UUID(me["id"]))
    conn.execute(
        """INSERT INTO google_connections (company_id, user_id, email, access_token, refresh_token, expires_at, scopes)
           VALUES (%s, %s, 'dona@example.test', 'x', 'x', clock_timestamp() + interval '1 hour', %s)""",
        (*ids, google_plugins.CALENDAR_EVENTS))
    if bot:
        conn.execute("INSERT INTO google_bot_access (company_id, user_id, bot_id, products) VALUES (%s, %s, %s, '{agenda}')",
                     (*ids, bot))
    return ids


def soon(day=0):
    """Um dia da semana que vem, para a rota que usa o relógio de verdade."""
    today = datetime.now(ZONE).date()
    return today + timedelta(days=7 - today.weekday() + day)


@pytest.fixture
def google(monkeypatch):
    fake = Google()
    monkeypatch.setattr(google_plugins, "_access_token", lambda *_: "token")
    make = SimpleNamespace(Client=lambda **_: httpx.Client(transport=httpx.MockTransport(fake)), HTTPError=httpx.HTTPError)
    monkeypatch.setattr(google_plugins, "httpx", make)
    monkeypatch.setattr("app.agenda_api.httpx", make)
    return fake


@needs_database
def test_rules_are_saved_by_admins_and_read_by_every_bot(database):  # noqa: F811
    member()
    with client() as ana, client() as colleague, client() as other:
        login(ana)
        login(colleague, "colega@demo.local")
        login(other, "bruno@demo.local")
        first = ana.get("/api/agenda").json()
        assert first["saved"] is False and first["connected"] is False and first["reminder"]["on"] is False
        assert ana.put("/api/agenda", json=RULES).status_code == 204
        assert ana.put("/api/agenda", json={**RULES, "windows": []}).status_code == 422
        assert colleague.get("/api/agenda").json()["rules"]["services"][0]["name"] == "Sessão"
        assert colleague.put("/api/agenda", json=RULES).status_code == 403
        assert other.get("/api/agenda").json()["saved"] is False
        company_id = ana.get("/api/me").json()["company_id"]
    with database() as conn:
        told = memory.company_text(conn, UUID(company_id))
        assert "Sessão (50 min, online" in told and "segunda 09:00–12:00 e 13:00–15:00" in told


@needs_database
def test_simulation_reads_the_calendar_and_creates_nothing(database, google):  # noqa: F811
    monday = soon()
    google.events = {"evento1": event(at(9, day=monday), at(10, day=monday))}
    with client() as ana:
        login(ana)
        wide = {**RULES, "notice_hours": 0}
        ask = {"rules": wide, "service": "Sessão"}
        alone = ana.post("/api/agenda/simulate", json=ask).json()
        assert alone["connected"] is False and not google.calls
        assert next(day for day in alone["days"] if day["data"] == str(monday))["livres"][0] == "09:00"
        with database() as conn:
            connect(conn, ana)
        real = ana.post("/api/agenda/simulate", json=ask).json()
        assert next(day for day in real["days"] if day["data"] == str(monday))["livres"][0] == "10:15"
        chosen = {**ask, "client": "Maria Silva", "email": "maria@example.test"}
        done = ana.post("/api/agenda/simulate", json={**chosen, "moment": f"{monday}T11:00"}).json()
        assert "maria@example.test" in done["notice"] and done["message"].startswith("Oi, Maria!")
        assert ana.post("/api/agenda/simulate", json={**chosen, "moment": f"{monday}T09:00"}).status_code == 409
        assert ana.post("/api/agenda/simulate", json={**chosen, "email": "x"}).status_code == 422
        assert not google.writes and ana.get("/api/agenda").json()["saved"] is False


@needs_database
def test_bot_books_only_after_the_person_approves(database, google):  # noqa: F811
    monday = soon()
    with client() as ana:
        login(ana)
        bot = UUID(make_bot(ana, "Bia"))
        ana.post("/api/chat", json={"content": "oi", "bot_id": str(bot)})
        with database() as conn:
            company_id, user_id = connect(conn, ana, bot)
            names = {spec.name for spec in google_plugins.specs(conn, company_id, user_id, bot)}
            # Sem as regras da empresa, o bot nem vê a marcação.
            assert "agenda_criar" in names and not names & set(agenda.TOOLS)
        assert ana.put("/api/agenda", json={**RULES, "notice_hours": 0}).status_code == 204
        wanted = {"servico": "Sessão", "quando": f"{monday}T09:00", "cliente": "Maria", "email": "maria@example.test"}
        with database() as conn:
            assert {spec.name for spec in google_plugins.specs(conn, company_id, user_id, bot)} >= set(agenda.TOOLS)
            conversation = conn.execute("SELECT id FROM conversations WHERE bot_id = %s", (bot,)).fetchone()["id"]
            profile = BotProfile(name="Bia", instructions="Agenda", focus="schedule", tone="friendly", model_tier="auto")
            tools = jobs.chat_tools(conn, IntegrationOwner(company_id, user_id), True, conversation, {id(profile): bot})

            def use(**changes):
                return tools.run(profile, UseTool(server=google_plugins.SERVER, tool="agenda_marcar",
                                                  arguments={**wanted, **changes}, why="Maria pediu"), "Bia")

            # Horário impossível volta para o bot, sem incomodar a pessoa.
            assert "fora do atendimento" in use(quando=f"{monday}T12:00").result
            assert conn.execute("SELECT count(*) AS n FROM approvals").fetchone()["n"] == 0
            assert use() is None and not google.writes
            conn.commit()
        [item] = ana.get("/api/approvals/inbox").json()["items"]
        assert "maria@example.test" in item["notice"] and "Sessão com Maria" in item["notice"]
        assert ana.post(f"/api/approvals/{item['id']}/decide", json={"decision": "approve"}).status_code == 200
        with database() as conn:
            while jobs.process_one(conn):
                pass
        assert [call[0] for call in google.writes] == ["POST"]
        # Aprovar o mesmo horário de novo não marca duas vezes.
        with database() as conn:
            again = google_plugins.run(conn, company_id, user_id, bot, "agenda_marcar", wanted)
            assert again.error and "ocupado" in again.result and len(google.writes) == 1


def test_booking_needs_the_agenda_permission():
    class Row:
        transaction = staticmethod(nullcontext)

        def execute(self, *_):
            return self

        def fetchone(self):
            return {"products": ["agenda"], "scopes": google_plugins.GMAIL_MODIFY, "email": "a@b.co",
                    "drive_enabled": False, "write_enabled": False, "tasks_enabled": False}

        def fetchall(self):
            return []

    assert google_plugins._agenda_specs(Row(), uuid4(), uuid4()) == []  # noqa: SLF001
