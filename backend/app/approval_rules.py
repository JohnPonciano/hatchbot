"""Regras de aprovação salvas pela pessoa (escopos do padrão OpenBot).

Aprovar um cartão pode valer só daquela vez (padrão), nesta conversa, sempre
para aquele agente na mesma ferramenta ou só quando o destinatário for aquele. A regra nunca amplia o que o agente já
podia: ferramenta não ligada para o bot continua indisponível, e ferramenta de
leitura nem passa por aprovação.
"""

import re
from typing import Any
from uuid import UUID

from . import autonomy
from .db import Connection

SCOPES = ("conversation", "bot", "recipient")
# Argumentos em que uma ferramenta diz para quem vai.
TO = re.compile(
    r"^(to|cc|bcc|para|recipients?|destinatari\w*|attendees?|invitees?|guests?|convidad\w*|participants?|participantes?|"
    r"emails?|phones?|telefones?|celular|numbers?|chat|channel|canal)$|"
    r"(^|_)(to|cc|bcc|recipients?|attendees?|email|phone|number|chat_id|channel|channel_id)$", re.IGNORECASE)
FROM = re.compile(r"(^|_)(from|sender|remetente|reply_to|user_google_email)(_|$)", re.IGNORECASE)
EMAIL = re.compile(r"[^\s@<>,;]+@[^\s@<>,;]+\.[^\s@<>,;]+")


def contacts(value: Any) -> set[str] | None:
    """Os contatos de um argumento de destinatário, ou None se algum não der para reconhecer."""
    if value is None or value == "" or value == []:
        return set()
    if isinstance(value, dict):
        value = value.get("email") or value.get("phone") or value.get("address") or [None]
    if isinstance(value, list):
        found = [contacts(item) if item not in (None, "") else None for item in value]
        return None if any(item is None for item in found) else set().union(*[item for item in found if item])
    result = set()
    for part in re.split(r"[,;]", str(value)):
        email = EMAIL.search(part)
        digits = re.sub(r"\D", "", part)
        if email:
            result.add(email.group().casefold())
        elif 10 <= len(digits) <= 15 and re.fullmatch(r"[\d\s()+.-]+", part.strip()):
            result.add(digits)
        else:
            return None
    return result


def recipient_of(tool: str, arguments: dict[str, Any]) -> str | None:
    """O único destinatário da chamada. Vários, nenhum, desconhecido, pagamento ou exclusão: None, e o cartão volta.

    Um e-mail inteiro em outro argumento também conta: um destinatário escondido nunca passa.
    """
    if autonomy.final_call(tool, arguments):
        return None
    everyone: set[str] = set()
    for key, value in arguments.items():
        name = re.sub(r"(?<=[a-z])(?=[A-Z])", "_", key)
        if FROM.search(name):
            continue
        if TO.search(name):
            found = contacts(value)
            if found is None:
                return None
            everyone |= found
        elif isinstance(value, str):
            if EMAIL.fullmatch(value.strip()):
                everyone.add(value.strip().casefold())
        elif isinstance(value, (dict, list)) and EMAIL.search(str(value)):
            return None
    return next(iter(everyone)) if len(everyone) == 1 else None


def allowed(
    conn: Connection, company_id: UUID, user_id: UUID, bot_id: UUID,
    conversation_id: UUID, server_key: str, tool: str, arguments: dict[str, Any] | None = None,
) -> str | None:
    """Escopo da regra que permite a chamada agora ('conversation'/'bot'/'recipient'), ou None."""
    to = recipient_of(tool, arguments) if arguments else None
    with conn.transaction():
        row = conn.execute(
            """SELECT scope FROM approval_rules
               WHERE company_id = %s AND user_id = %s AND bot_id = %s
                 AND server_key = %s AND tool = %s
                 AND (scope = 'bot' OR conversation_id = %s OR (scope = 'recipient' AND recipient = %s))
               ORDER BY (scope = 'conversation') DESC LIMIT 1""",
            (company_id, user_id, bot_id, server_key, tool, conversation_id, to),
        ).fetchone()
    return row["scope"] if row is not None else None


def grant(
    conn: Connection, company_id: UUID, user_id: UUID, bot_id: UUID, scope: str,
    conversation_id: UUID, server_key: str, server_label: str, tool: str,
    recipient: str | None = None,
) -> None:
    if scope not in SCOPES or scope == "recipient" and not recipient:
        return
    with conn.transaction():
        conn.execute(
            """INSERT INTO approval_rules (company_id, user_id, bot_id, scope,
                   conversation_id, server_key, server_label, tool, recipient)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
               ON CONFLICT DO NOTHING""",
            (company_id, user_id, bot_id, scope,
             conversation_id if scope == "conversation" else None,
             server_key, server_label[:120], tool, recipient if scope == "recipient" else None),
        )


def listing(conn: Connection, company_id: UUID, user_id: UUID) -> list[dict]:
    return conn.execute(
        """SELECT r.id, r.scope, r.server_label, r.tool, r.recipient, r.created_at, b.name AS bot_name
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
