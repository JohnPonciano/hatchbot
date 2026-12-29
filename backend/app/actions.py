"""Ferramentas internas e eventos tipados do chat.

Os resultados viram mensagens com `kind` e `payload`; o frontend renderiza cards a partir deles.
Nenhuma função daqui cria tarefas no CRM: isso só acontece em `decide_approval`, depois do OK.
"""

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from psycopg.types.json import Jsonb

from . import trace
from .db import Connection
from .leads import check_leads, check_summary

MessageKind = Literal[
    "text", "status", "result", "approval", "bot_suggestion", "browse", "alert", "watch", "mcp", "dev",
    "routine",
]
RoutineAction = Literal["check_campaign_failures", "check_missing_leads", "check_computer", "run_goal"]
ROUTINE_TITLES: dict[str, str] = {
    "check_campaign_failures": "Disparos que falharam",
    "check_missing_leads": "Leads fora do CRM",
    "check_computer": "Novidades no WhatsApp do computador",
    "run_goal": "Rotina do bot",
}


def post(
    conn: Connection,
    conversation_id: UUID,
    content: str,
    bot_name: str | None,
    kind: MessageKind = "text",
    payload: dict[str, Any] | None = None,
) -> int:
    payload = trace.stamp(kind, payload)
    row = conn.execute(
        """INSERT INTO messages (conversation_id, role, content, bot_name, kind, payload)
           VALUES (%s, 'assistant', %s, %s, %s, %s) RETURNING id""",
        (conversation_id, content, bot_name, kind, Jsonb(payload) if payload is not None else None),
    ).fetchone()
    assert row is not None
    return row["id"]


def campaign_failures(conn: Connection, company_id: UUID) -> dict[str, Any]:
    rows = conn.execute(
        """SELECT s.lead_id, s.lead_name, s.email, s.campaign, s.status, s.error,
                  COALESCE(f.source, 'Sem formulário') AS source,
                  EXISTS (SELECT 1 FROM crm_records c
                          WHERE c.company_id = s.company_id AND c.form_lead_id = s.lead_id) AS in_crm,
                  statement_timestamp() AS checked_at
           FROM campaign_sends s
           LEFT JOIN form_leads f ON f.company_id = s.company_id AND f.lead_id = s.lead_id
           WHERE s.company_id = %s ORDER BY s.sent_at, s.send_id""",
        (company_id,),
    ).fetchall()
    checked_at: datetime | None = rows[0]["checked_at"] if rows else None
    failed = [row for row in rows if row["status"] != "delivered"]
    return {
        "action": "check_campaign_failures",
        "title": ROUTINE_TITLES["check_campaign_failures"],
        "checked_at": checked_at.isoformat() if checked_at else None,
        "total": len(rows),
        "rows": [
            {
                "lead_id": row["lead_id"],
                "name": row["lead_name"],
                "email": row["email"],
                "campaign": row["campaign"],
                "error": row["error"] or "Falha no envio",
                "source": row["source"],
                "in_crm": row["in_crm"],
            }
            for row in failed
        ],
    }


def followup_items(result: dict[str, Any]) -> list[dict[str, str]]:
    return [
        {
            "lead_id": row["lead_id"],
            "lead_name": row["name"],
            "email": row["email"],
            "title": f"Ligar para {row['name']} e confirmar o e-mail ({row['error'].lower()})",
        }
        for row in result["rows"]
    ]


def pending_approval(conn: Connection, conversation_id: UUID) -> bool:
    return (
        conn.execute(
            "SELECT 1 FROM approvals WHERE conversation_id = %s AND status = 'pending' LIMIT 1",
            (conversation_id,),
        ).fetchone()
        is not None
    )


def post_campaign_check(
    conn: Connection,
    company_id: UUID,
    conversation_id: UUID,
    bot_name: str | None,
    routine: bool = False,
) -> str:
    """Grava o resultado e, se houver falhas, um card de aprovação. Retorna o resumo em texto."""
    result = campaign_failures(conn, company_id) | {"routine": routine}
    failed = len(result["rows"])
    if failed == 0:
        summary = f"Cruzei {result['total']} disparos com os leads: nenhum falhou."
    else:
        summary = (
            f"Cruzei {result['total']} disparos com os leads: {failed} "
            f"{'falhou' if failed == 1 else 'falharam'}."
        )
    post(conn, conversation_id, summary, bot_name, "result", result)
    if failed == 0:
        return summary
    if pending_approval(conn, conversation_id):
        post(
            conn,
            conversation_id,
            "Já tem uma aprovação minha esperando você logo acima. Decida por lá.",
            bot_name,
        )
        return summary
    items = followup_items(result)
    content = (
        f"Preparei {len(items)} {'tarefa' if len(items) == 1 else 'tarefas'} de follow-up "
        "no CRM. Só crio depois do seu OK."
    )
    payload = {"action": "create_followup_tasks", "items": items}
    message_id = post(conn, conversation_id, content, bot_name, "approval", payload)
    conn.execute(
        """INSERT INTO approvals (conversation_id, message_id, action, payload)
           VALUES (%s, %s, 'create_followup_tasks', %s)""",
        (conversation_id, message_id, Jsonb(payload)),
    )
    return summary


def post_missing_leads(
    conn: Connection,
    company_id: UUID,
    conversation_id: UUID,
    bot_name: str | None,
    routine: bool = False,
) -> str:
    _, check = check_leads(conn, company_id, conversation_id)
    content = check_summary(check, "Comparei os formulários com o CRM.")
    payload = {
        "action": "check_missing_leads",
        "title": ROUTINE_TITLES["check_missing_leads"],
        "checked_at": check.checked_at,
        "total": None,
        "routine": routine,
        "rows": [{"lead_id": lead.lead_id, "source": lead.source} for lead in check.missing],
    }
    post(conn, conversation_id, content, bot_name, "result", payload)
    return content


def run_routine_action(
    conn: Connection, action: str, company_id: UUID, conversation_id: UUID, bot_name: str | None
) -> str:
    if action == "check_campaign_failures":
        return post_campaign_check(conn, company_id, conversation_id, bot_name, routine=True)
    if action == "check_missing_leads":
        return post_missing_leads(conn, company_id, conversation_id, bot_name, routine=True)
    raise ValueError(f"Ação de rotina desconhecida: {action}")
