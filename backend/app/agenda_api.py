"""Tela da agenda: as regras de marcação e a simulação, que não cria nem envia nada."""

from datetime import date, datetime, timedelta, timezone
from typing import Annotated

import httpx
from fastapi import APIRouter, HTTPException, Response
from pydantic import StringConstraints

from . import agenda, company, google_plugins, service_team
from .api import DB, CurrentUser, Payload, WorkspaceAdmin
from .enterprise import audit

# Em spaces.PERSONAL: a agenda usada na simulação é a da conta Google da própria pessoa.
router = APIRouter(prefix="/api/agenda")
SIMULATED_DAYS = 14


@router.get("")
def get_agenda(conn: DB, user: CurrentUser) -> dict:
    with conn.transaction():
        rules = agenda.load(conn, user.company_id)
        google = google_plugins.status(conn, user.company_id, user.id)
        using = [bot for bot, products in google["bot_products"].items() if "agenda" in products]
        bots = conn.execute(
            "SELECT id, name FROM bots WHERE company_id = %s AND user_id = %s AND id = ANY(%s::uuid[]) ORDER BY name",
            (user.company_id, user.id, using)).fetchall()
        reminder = service_team.ROUTINES["schedule"]
        reminding = conn.execute(
            """SELECT 1 FROM routines r JOIN conversations c ON c.id = r.conversation_id
               WHERE c.company_id = %s AND c.user_id = %s AND r.goal = %s AND r.active LIMIT 1""",
            (user.company_id, user.id, reminder.goal)).fetchone() is not None
        return {
            "reminder": {"goal": reminder.goal, "at": reminder.at, "on": reminding},
            "saved": rules is not None, "rules": rules or agenda.suggested(company.load(conn, user.company_id)),
            "connected": google["products"]["agenda"], "email": google["email"], "bots": bots,
        }


@router.put("", status_code=204)
def save_agenda(payload: agenda.Rules, conn: DB, user: WorkspaceAdmin) -> Response:
    with conn.transaction():
        agenda.save(conn, user.company_id, user.id, payload)
        audit(conn, user.company_id, user.id, "company.agenda", "regras da agenda")
    return Response(status_code=204)


class Simulation(Payload):
    rules: agenda.Rules
    service: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
    client: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)] = "Cliente de teste"
    email: Annotated[str, StringConstraints(strip_whitespace=True, max_length=254)] = ""
    # Vazio: só os horários livres.
    moment: Annotated[str, StringConstraints(max_length=16)] = ""


@router.post("/simulate")
def simulate(payload: Simulation, conn: DB, user: CurrentUser) -> dict:
    """Os horários que o bot ofereceria e o que aconteceria ao marcar. Só lê a agenda."""
    rules, now = payload.rules, datetime.now(timezone.utc)
    if payload.email and not agenda.EMAIL.fullmatch(payload.email):
        raise HTTPException(422, "Confira o e-mail do cliente.")
    with conn.transaction():
        connected = google_plugins.status(conn, user.company_id, user.id)["products"]["agenda"]
    try:
        headers = {}
        if connected:
            with conn.transaction():
                headers = google_plugins.authorization(conn, user.company_id, user.id)
        with httpx.Client(timeout=12, trust_env=False) as client:
            calendar = agenda.Calendar(client, headers)

            def busy(begin: datetime, end: datetime) -> agenda.Busy:
                return calendar.busy(begin, end, rules.zone) if connected else []

            service = agenda.service_of(rules, payload.service)
            if payload.moment:
                planned = agenda.book(rules, {
                    "servico": service.name, "quando": payload.moment, "cliente": payload.client, "email": payload.email,
                    "local": "Rua do Cliente, 100"}, busy, now)
                return {"connected": connected, "notice": planned.notice, "message": agenda.confirmation(
                    rules, service, payload.client, agenda.moment_of(rules, payload.moment))}
            first: date = now.astimezone(rules.zone).date()
            return {"connected": connected, "days": agenda.slots(
                rules, service, busy, first, first + timedelta(days=SIMULATED_DAYS), now)}
    except agenda.AgendaError as exc:
        raise HTTPException(409, str(exc)) from exc
    except (httpx.HTTPError, ValueError, KeyError) as exc:
        raise HTTPException(502, "Não consegui ler a sua Agenda Google agora. Tente de novo.") from exc
    except google_plugins.GooglePluginError as exc:
        raise HTTPException(502, str(exc)) from exc
