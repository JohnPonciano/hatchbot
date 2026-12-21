"""Regras de aprovação salvas pela pessoa (escopos do padrão OpenBot).

Aprovar um cartão pode valer só daquela vez (padrão), nesta conversa ou sempre
para aquele agente na mesma ferramenta. A regra nunca amplia o que o agente já
podia: ferramenta não ligada para o bot continua indisponível, e ferramenta de
leitura nem passa por aprovação.
"""

from uuid import UUID

from .db import Connection

SCOPES = ("conversation", "bot")


def allowed(
    conn: Connection, company_id: UUID, user_id: UUID, bot_id: UUID,
    conversation_id: UUID, server_key: str, tool: str,
) -> str | None:
    """Escopo da regra que permite a chamada agora ('conversation'/'bot'), ou None."""
    with conn.transaction():
        row = conn.execute(
            """SELECT scope FROM approval_rules
               WHERE company_id = %s AND user_id = %s AND bot_id = %s
                 AND server_key = %s AND tool = %s
                 AND (scope = 'bot' OR conversation_id = %s)
               ORDER BY (scope = 'conversation') DESC LIMIT 1""",
            (company_id, user_id, bot_id, server_key, tool, conversation_id),
        ).fetchone()
    return row["scope"] if row is not None else None


def grant(
    conn: Connection, company_id: UUID, user_id: UUID, bot_id: UUID, scope: str,
    conversation_id: UUID, server_key: str, server_label: str, tool: str,
) -> None:
    if scope not in SCOPES:
        return
    with conn.transaction():
        conn.execute(
            """INSERT INTO approval_rules (company_id, user_id, bot_id, scope,
                   conversation_id, server_key, server_label, tool)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
               ON CONFLICT DO NOTHING""",
            (company_id, user_id, bot_id, scope,
             conversation_id if scope == "conversation" else None,
             server_key, server_label[:120], tool),
        )


def listing(conn: Connection, company_id: UUID, user_id: UUID) -> list[dict]:
    return conn.execute(
        """SELECT r.id, r.scope, r.server_label, r.tool, r.created_at, b.name AS bot_name
           FROM approval_rules r JOIN bots b ON b.id = r.bot_id
           WHERE r.company_id = %s AND r.user_id = %s
           ORDER BY r.created_at DESC""",
        (company_id, user_id),
    ).fetchall()


def revoke(conn: Connection, company_id: UUID, user_id: UUID, rule_id: UUID) -> bool:
    with conn.transaction():
        gone = conn.execute(
            "DELETE FROM approval_rules WHERE id = %s AND company_id = %s AND user_id = %s RETURNING id",
            (rule_id, company_id, user_id),
        ).fetchone()
    return gone is not None
