from datetime import UTC, datetime
from uuid import UUID

from psycopg.types.json import Jsonb

from .db import Connection
from .providers import Lead, SavedCheck


def check_leads(
    conn: Connection, company_id: UUID, conversation_id: UUID
) -> tuple[int, SavedCheck]:
    # One read-only statement takes a consistent snapshot of both demo datasets.
    check = conn.execute(
        """SELECT statement_timestamp() AS checked_at,
                  COALESCE(jsonb_agg(jsonb_build_object(
                    'lead_id', forms.lead_id, 'source', forms.source
                  ) ORDER BY forms.lead_id), '[]'::jsonb) AS missing
           FROM form_leads forms
           WHERE forms.company_id = %s AND NOT EXISTS (
               SELECT 1 FROM crm_records crm
               WHERE crm.company_id = forms.company_id AND crm.form_lead_id = forms.lead_id
           )""",
        (company_id,),
    ).fetchone()
    assert check is not None
    result = conn.execute(
        """INSERT INTO tool_results (conversation_id, checked_at, missing)
           VALUES (%s, %s, %s) RETURNING id""",
        (conversation_id, check["checked_at"], Jsonb(check["missing"])),
    ).fetchone()
    assert result is not None
    return result["id"], saved_check(check["checked_at"], check["missing"])


def saved_check(checked_at: datetime, missing: list[dict[str, str]]) -> SavedCheck:
    return SavedCheck(checked_at=checked_at.isoformat(), missing=[Lead(**row) for row in missing])


def check_summary(check: SavedCheck, intro: str) -> str:
    checked_at = datetime.fromisoformat(check.checked_at).astimezone(UTC)
    stamp = checked_at.strftime("%d/%m/%Y às %H:%M:%S UTC")
    if check.missing:
        count = len(check.missing)
        summary = (
            f"{count} lead ficou fora do CRM."
            if count == 1
            else f"{count} leads ficaram fora do CRM."
        )
        leads = "\n".join(f"• {lead.lead_id} — {lead.source}" for lead in check.missing)
        return f"{intro} {summary}\n{leads}\nChecagem de demonstração em {stamp}."
    return f"{intro} Todos os leads chegaram ao CRM.\nChecagem de demonstração em {stamp}."
