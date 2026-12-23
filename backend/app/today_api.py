"""Painel "Hoje": o que espera a pessoa, o que a equipe fez e se os apps seguem conectados."""

from typing import Any
from uuid import UUID

from fastapi import APIRouter, HTTPException, Response

from . import agenda, company, inbox, usage
from .api import DB, CurrentUser, User
from .computer import label
from .db import Connection

# Em spaces.PERSONAL: o painel é da pessoa e junta os espaços dela.
router = APIRouter(prefix="/api")
ESSENTIAL = ("services", "hours", "delivery")


def scope(user: User) -> dict[str, Any]:
    return {"company": user.company_id, "person": user.id}


def connections_of(conn: Connection, user: User) -> list[dict[str, Any]]:
    rows = conn.execute(
        f"""SELECT k.bot_id, k.app, k.status, k.since, k.checked_at, k.waiting, k.asked, c.name AS bot_name,
                   t.id AS space_id, t.name AS space
            FROM bot_connections k JOIN bots c ON c.id = k.bot_id LEFT JOIN team_spaces t ON t.owner_id = c.user_id
            WHERE c.company_id = %(company)s AND {inbox.OWNERS}
            ORDER BY k.status = 'connected', c.name, k.app""",
        scope(user),
    ).fetchall()
    return [{**row, "name": label(row["app"])} for row in rows]


@router.get("/connections/health")
def connections_health(conn: DB, user: CurrentUser) -> list[dict]:
    with conn.transaction():
        return connections_of(conn, user)


def change(conn: Connection, user: User, bot_id: UUID, app: str, statement: str) -> Response:
    with conn.transaction():
        row = conn.execute(
            f"""{statement} WHERE app = %(app)s AND bot_id = (
                    SELECT c.id FROM bots c WHERE c.id = %(bot)s AND c.company_id = %(company)s AND {inbox.OWNERS})
                RETURNING bot_id""",
            {**scope(user), "bot": bot_id, "app": app},
        ).fetchone()
    if row is None:
        raise HTTPException(404, "Conexão não encontrada.")
    return Response(status_code=204)


@router.post("/connections/{bot_id}/{app}/check", status_code=204)
def check_now(bot_id: UUID, app: str, conn: DB, user: CurrentUser) -> Response:
    """A pessoa reconectou e quer ver o estado agora, sem esperar a próxima conferência."""
    return change(conn, user, bot_id, app, "UPDATE bot_connections SET asked = true, next_check_at = clock_timestamp()")


@router.put("/connections/{bot_id}/whatsapp", status_code=204)
def follow(bot_id: UUID, conn: DB, user: CurrentUser) -> Response:
    """A pessoa vai ler o QR code no navegador do bot: começa a acompanhar, mesmo sem o bot usar o app."""
    with conn.transaction():
        found = conn.execute(
            f"SELECT c.id FROM bots c WHERE c.id = %(bot)s AND c.company_id = %(company)s AND {inbox.OWNERS}",
            {**scope(user), "bot": bot_id},
        ).fetchone()
        if found is None:
            raise HTTPException(404, "Bot não encontrado.")
        conn.execute(
            """INSERT INTO bot_connections (bot_id, app, status, next_check_at)
               VALUES (%s, 'whatsapp', 'new', clock_timestamp() + interval '2 minutes') ON CONFLICT DO NOTHING""",
            (bot_id,))
    return Response(status_code=204)


@router.delete("/connections/{bot_id}/{app}", status_code=204)
def forget(bot_id: UUID, app: str, conn: DB, user: CurrentUser) -> Response:
    """Deixa de acompanhar. O login do bot não muda, e usar o app de novo volta a acompanhar."""
    return change(conn, user, bot_id, app, "DELETE FROM bot_connections")


@router.get("/dashboard/today")
def today(conn: DB, user: CurrentUser) -> dict:
    with conn.transaction():
        done = conn.execute(
            f"""SELECT count(*) FILTER (WHERE c.type IN ('draft_approved', 'draft_edited') AND c.today) AS approved,
                       count(*) FILTER (WHERE c.type = 'draft_edited' AND c.today) AS edited,
                       coalesce(bool_or(c.type IN ('draft_approved', 'draft_edited')), false) AS ever
                FROM (SELECT type, user_id, company_id, (created_at AT TIME ZONE %(tz)s)::date
                             = (clock_timestamp() AT TIME ZONE %(tz)s)::date AS today FROM product_events
                      WHERE company_id = %(company)s) c
                WHERE {inbox.OWNERS}""",
            {**scope(user), "tz": usage.TIMEZONE},
        ).fetchone()
        assert done is not None
        connections = connections_of(conn, user)
        pending = len(inbox.pending(conn, user.company_id, user.id))
        profile = company.load(conn, user.company_id)
        card = profile.model_dump()
        # Só para quem atende com hora marcada: os outros nunca concluiriam este passo.
        booked = company.trade(profile) in {"services", "both"} and (company.is_booked(profile) or company.is_health(profile))
        steps = [{"id": "agenda", "done": agenda.load(conn, user.company_id) is not None}] if booked else []
    counted = [row for row in connections if row["app"] == "whatsapp" and row["status"] == "connected"
               and row["waiting"] is not None]
    return {
        "waiting_conversations": sum(row["waiting"] for row in counted) if counted else None,
        "waiting_checked_at": min(row["checked_at"] for row in counted) if counted else None,
        "pending_approvals": pending,
        "drafts_approved": done["approved"],
        "drafts_edited": done["edited"],
        # Ainda sem fonte confiável: a tela esconde. Nunca inventar número.
        "stale_quotes": None, "orders_today": None, "avg_first_response_minutes": None,
        "connections": connections,
        "checklist": [
            {"id": "company", "done": all(card[key] for key in ESSENTIAL)},
            *steps,
            {"id": "whatsapp", "done": any(row["app"] == "whatsapp" and row["status"] != "new" for row in connections)},
            {"id": "approval", "done": done["ever"]},
        ],
    }
