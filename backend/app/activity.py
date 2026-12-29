"""O que os bots fizeram num período e quanto custou. Sai do mesmo extrato que a tela de consumo mostra."""

import csv
import io
from datetime import date
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query, Response

from .api import DB, CurrentUser, User
from .db import Connection
from .usage import TIMEZONE

router = APIRouter(prefix="/api/activity")
MAX_DAYS = 31
KINDS = {"reply": "IA em uma resposta", "agent": "Passo no navegador", "agent_task": "Tarefa no navegador", "suggest": "Sugestão",
         "watch": "Vigia", "voice": "Voz"}
STATES = {"queued": "Na fila", "sending": "Enviando", "sent": "Enviada", "unconfirmed": "Enviada, sem confirmação de entrega",
          "uncertain": "Não deu para confirmar", "failed": "Não enviada", "approved": "Aprovado", "rejected": "Recusado"}
WHEN = "{} >= (%(start)s::date)::timestamp AT TIME ZONE %(tz)s AND {} < (%(end)s::date + 1)::timestamp AT TIME ZONE %(tz)s"


def within(column: str) -> str:
    return WHEN.format(column, column)


def scope(user: User, start: date, end: date) -> dict[str, Any]:
    """Quem administra vê a empresa. Os outros, e quem está num espaço, veem só o que é seu."""
    if not 0 <= (end - start).days < MAX_DAYS:
        raise HTTPException(422, f"Escolha um período de até {MAX_DAYS} dias.")
    everyone = user.role == "admin" and user.space is None
    return {"company": user.company_id, "person": None if everyone else user.id, "start": start, "end": end, "tz": TIMEZONE}


def summary(conn: Connection, where: dict[str, Any]) -> dict[str, Any]:
    mine = "company_id = %(company)s AND (%(person)s::uuid IS NULL OR user_id = %(person)s)"
    bots = conn.execute(
        f"""WITH spent AS (
                SELECT bot_id, count(*) FILTER (WHERE kind = 'agent_task') AS tasks, sum(credits) AS credits
                FROM credit_ledger WHERE {mine} AND {within("created_at")} GROUP BY bot_id),
            -- Uma resposta com ferramentas tem várias linhas no extrato: conta a mensagem que fechou, não cada chamada à IA.
            answered AS (
                SELECT c.bot_id, count(*) AS replies FROM conversations c JOIN messages m ON m.conversation_id = c.id
                WHERE c.company_id = %(company)s AND (%(person)s::uuid IS NULL OR c.user_id = %(person)s)
                    AND m.role = 'assistant' AND m.kind NOT IN ('browse', 'approval') AND m.payload->'trace' ? 'paid_by'
                    AND {within("m.created_at")} GROUP BY c.bot_id),
            out AS (
                SELECT bot_id, count(*) FILTER (WHERE status IN ('sent', 'unconfirmed')) AS sent,
                       count(*) FILTER (WHERE status IN ('failed', 'uncertain')) AS failed
                FROM message_sends WHERE {mine} AND {within("created_at")} GROUP BY bot_id)
            SELECT t.bot_id, coalesce(b.name, CASE WHEN t.bot_id IS NULL THEN 'ZaiZai' ELSE 'Bot excluído' END) AS name,
                   sum(t.replies)::int AS replies, sum(t.tasks)::int AS tasks, sum(t.credits)::float AS credits,
                   sum(t.sent)::int AS sent, sum(t.failed)::int AS failed
            FROM (SELECT bot_id, 0 AS replies, tasks, credits, 0 AS sent, 0 AS failed FROM spent
                  UNION ALL SELECT bot_id, replies, 0, 0, 0, 0 FROM answered
                  UNION ALL SELECT bot_id, 0, 0, 0, sent, failed FROM out) t
            LEFT JOIN bots b ON b.id = t.bot_id AND b.company_id = %(company)s
            GROUP BY t.bot_id, b.name
            ORDER BY credits DESC, name""", where).fetchall()
    approvals = conn.execute(
        f"""SELECT count(*) FILTER (WHERE a.status = 'pending') AS pending,
                   count(*) FILTER (WHERE a.status <> 'pending' AND {within("a.decided_at")}) AS decided,
                   (percentile_cont(0.5) WITHIN GROUP (ORDER BY extract(epoch FROM a.decided_at - m.created_at))
                       FILTER (WHERE a.status <> 'pending' AND {within("a.decided_at")}))::float AS wait_seconds
            FROM approvals a JOIN conversations c ON c.id = a.conversation_id JOIN messages m ON m.id = a.message_id
            WHERE c.company_id = %(company)s AND (%(person)s::uuid IS NULL OR c.user_id = %(person)s)
                AND a.message_id > c.cleared_through_message_id""", where).fetchone()
    assert approvals is not None
    return {"bots": bots, "credits": round(sum(row["credits"] for row in bots), 2), "whole_company": where["person"] is None,
            **{key: sum(row[key] for row in bots) for key in ("replies", "tasks", "sent", "failed")}, **approvals}


def log(conn: Connection, where: dict[str, Any]) -> list[dict[str, Any]]:
    """Linha a linha, para o suporte. Nunca leva o texto das conversas."""
    return conn.execute(
        f"""SELECT * FROM (
                SELECT l.created_at AS at, l.kind, b.name AS bot, u.name AS person, '' AS detail, '' AS state, l.credits::float AS credits
                FROM credit_ledger l LEFT JOIN bots b ON b.id = l.bot_id LEFT JOIN users u ON u.id = l.user_id
                WHERE l.company_id = %(company)s AND (%(person)s::uuid IS NULL OR l.user_id = %(person)s) AND {within("l.created_at")}
                UNION ALL
                SELECT s.created_at, 'Mensagem no WhatsApp', s.bot_name, coalesce(s.approver_name, 'Autonomia do bot'),
                       'Para ' || s.recipient || coalesce('. ' || s.reason, ''), s.status, NULL
                FROM message_sends s
                WHERE s.company_id = %(company)s AND (%(person)s::uuid IS NULL OR s.user_id = %(person)s) AND {within("s.created_at")}
                UNION ALL
                SELECT a.decided_at, 'Aprovação', b.name, u.name, coalesce(a.payload->>'step', a.payload->>'tool', a.payload->>'service_name', ''),
                       a.status, NULL
                FROM approvals a JOIN conversations c ON c.id = a.conversation_id
                LEFT JOIN bots b ON b.id = c.bot_id LEFT JOIN users u ON u.id = a.decided_by
                WHERE c.company_id = %(company)s AND (%(person)s::uuid IS NULL OR c.user_id = %(person)s)
                    AND a.status <> 'pending' AND {within("a.decided_at")}
            ) rows ORDER BY at LIMIT 20000""", where).fetchall()


def cell(value: Any) -> str:
    """Planilha executa o que começa com estes sinais: o nome de um cliente não pode virar fórmula."""
    text = "" if value is None else str(value)
    return f"'{text}" if text[:1] in {"=", "+", "-", "@", "\t", "\r"} else text


@router.get("")
def activity(conn: DB, user: CurrentUser, start: Annotated[date, Query()], end: Annotated[date, Query()]) -> dict[str, Any]:
    with conn.transaction():
        return summary(conn, scope(user, start, end))


@router.get("/log.csv")
def export(conn: DB, user: CurrentUser, start: Annotated[date, Query()], end: Annotated[date, Query()]) -> Response:
    with conn.transaction():
        rows = log(conn, scope(user, start, end))
    from zoneinfo import ZoneInfo

    out = io.StringIO()
    sheet = csv.writer(out, delimiter=";")
    sheet.writerow(["Quando", "O quê", "Bot", "Pessoa", "Detalhe", "Situação", "Créditos"])
    for row in rows:
        sheet.writerow([row["at"].astimezone(ZoneInfo(TIMEZONE)).strftime("%d/%m/%Y %H:%M:%S"),
                        *map(cell, (KINDS.get(row["kind"], row["kind"]), row["bot"] or "ZaiZai", row["person"], row["detail"],
                                    STATES.get(row["state"], row["state"]))),
                        "" if row["credits"] is None else str(row["credits"]).replace(".", ",")])
    return Response("\ufeff" + out.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="zaizai-{start}-{end}.csv"', "Cache-Control": "no-store"})


