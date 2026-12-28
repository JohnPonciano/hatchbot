"""Caixa de aprovações: tudo que espera a pessoa, dos bots dela e dos espaços de que participa.

Aqui só se lê e se ajusta o texto. Quem executa é a mesma decisão do cartão no chat.
"""

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from psycopg.types.json import Jsonb
from pydantic import BaseModel

from .db import Connection
from .providers import HANNI_NAME

LIMIT = 200
PAGE = 30
# Limite de um texto digitado no navegador (TypeText).
TYPED_MAX = 2000
# Argumentos de ferramenta que são o texto que o cliente vai ler.
TEXT_KEYS = ("body", "text", "message", "content")
ALERT, ROUTINE, WATCH, RECHECK, PRACTICE = "alerta-", "rotina-", "vigia-", "checagem-", "treino-"
# Sugestão ignorada por uma semana sai da fila. O cartão continua no chat.
PROPOSAL_DAYS = 7


class ItemBot(BaseModel):
    id: UUID | None
    name: str


class Item(BaseModel):
    id: str
    kind: Literal["draft_reply", "followup", "action", "access", "routine"]
    action: str
    bot: ItemBot
    space: str | None = None
    channel: Literal["whatsapp", "instagram", "email", "app"] = "app"
    title: str
    body: str = ""
    why: str = ""
    # Só o texto que sai para o cliente pode ser editado.
    editable: bool = False
    # Ferramenta: a tela traduz o nome e mostra o resto dos campos.
    tool: str | None = None
    server: str | None = None
    arguments: dict[str, Any] | None = None
    need: str | None = None
    # App de mensagem: aprovar libera só este texto ou passo, e não o resto da tarefa.
    single: bool = False
    service: str | None = None
    customer: str | None = None
    run_at: datetime | None = None
    urgency: Literal["high", "normal"] = "normal"
    created_at: datetime


OWNERS = """(c.user_id = %(person)s OR c.user_id IN (
    SELECT t.owner_id FROM team_spaces t JOIN team_space_members m ON m.space_id = t.id
    WHERE m.user_id = %(person)s AND t.company_id = %(company)s))"""


def channel_of(*texts: str | None) -> Literal["whatsapp", "instagram", "email", "app"]:
    joined = " ".join(filter(None, texts)).lower()
    if "whatsapp" in joined:
        return "whatsapp"
    if "instagram" in joined:
        return "instagram"
    return "email" if "gmail" in joined or "mail.google" in joined else "app"


def text_key(data: dict[str, Any]) -> str | None:
    arguments = data.get("arguments") or {}
    return next((key for key in TEXT_KEYS if isinstance(arguments.get(key), str) and arguments[key].strip()), None)


def draft_of(action: str, data: dict[str, Any]) -> str | None:
    """O texto que a pessoa pode mudar antes de aprovar, se houver."""
    if action == "browse_permission":
        return data.get("draft") if data.get("need") == "permission" else None
    if action in {"google_call", "mcp_call"} and (key := text_key(data)):
        return data["arguments"][key]
    return None


def item_of(row: dict[str, Any]) -> Item:
    data, action = row["payload"], row["action"]
    bot = ItemBot(id=row["bot_id"], name=row["bot_name"])
    draft = draft_of(action, data)
    fields: dict[str, Any] = {
        "id": str(row["id"]), "action": action, "bot": bot, "space": row["space"],
        "created_at": row["created_at"], "kind": "action", "why": data.get("why") or "",
        "editable": draft is not None,
    }
    if action == "browse_permission":
        site = data.get("site") or "navegador"
        need = data["need"]
        fields |= {
            # O bot parou no meio do trabalho: cada minuto aqui é um cliente esperando.
            "urgency": "high", "need": need, "channel": channel_of(site), "body": draft or "",
            "kind": "draft_reply" if draft else "action",
            "single": bool(data.get("single")), "title": {
                "login": f"Entrar na conta em {site}", "confirm": "Confirmar uma ação sem volta",
            }.get(need, f"Enviar esta mensagem em {site}" if draft else f"Continuar em {site}"),
            "why": data["goal"] if draft or need == "login" else data.get("step") or data["goal"],
        }
    elif action in {"google_call", "mcp_call", "computer_call"}:
        arguments = dict(data.get("arguments") or {})
        if draft is not None:
            arguments.pop(text_key(data) or "", None)
        fields |= {
            "title": f"Usar {data['tool']}", "tool": data["tool"], "server": data["server"],
            "arguments": arguments, "body": draft or "", "kind": "draft_reply" if draft else "action",
            "channel": channel_of(data["server"], data["tool"]),
        }
    elif action == "access_request":
        fields |= {"kind": "access", "title": f"Conectar {data['service_name']}", "service": data["service"],
                   "urgency": "high"}
    elif action == "delegate":
        fields |= {"title": f"Passar uma tarefa para {data['bot_name']}", "body": data["task"]}
    elif action == "install_mcp":
        fields |= {"title": f"Instalar {data['name']}", "body": data["url"]}
    elif action == "dev_push":
        fields |= {"title": f"Publicar código em {data['base']}", "body": f"{data['repo']} · {data['branch']}"}
    else:
        items = data.get("items") or []
        fields |= {"kind": "followup", "title": f"Criar {len(items)} {'tarefa' if len(items) == 1 else 'tarefas'}",
                   "body": "\n".join(item["title"] for item in items)}
    return Item(**fields)


def pending(conn: Connection, company_id: UUID, person_id: UUID) -> list[Item]:
    """Urgente primeiro; em cada grupo, quem espera há mais tempo."""
    who = {"company": company_id, "person": person_id, "guide": HANNI_NAME, "limit": LIMIT}
    approvals = conn.execute(
        f"""SELECT a.id, a.action, a.payload - 'resume' AS payload, m.created_at, c.bot_id, t.name AS space,
                   coalesce(b.name, %(guide)s) AS bot_name
            FROM approvals a JOIN conversations c ON c.id = a.conversation_id
            JOIN messages m ON m.id = a.message_id LEFT JOIN bots b ON b.id = c.bot_id
            LEFT JOIN team_spaces t ON t.owner_id = c.user_id
            WHERE a.status = 'pending' AND c.company_id = %(company)s AND {OWNERS}
                AND a.message_id > c.cleared_through_message_id
            ORDER BY a.message_id LIMIT %(limit)s""",
        who,
    ).fetchall()
    alerts = conn.execute(
        f"""SELECT e.id, e.sender, e.subject, e.summary, e.why, e.draft, e.received_at, c.bot_id,
                   t.name AS space, coalesce(b.name, %(guide)s) AS bot_name
            FROM watch_events e JOIN watches w ON w.id = e.watch_id
            JOIN conversations c ON c.id = w.conversation_id LEFT JOIN bots b ON b.id = c.bot_id
            LEFT JOIN team_spaces t ON t.owner_id = c.user_id
            WHERE e.status = 'urgent' AND c.company_id = %(company)s AND {OWNERS}
            ORDER BY e.id LIMIT %(limit)s""",
        who,
    ).fetchall()
    items = [item_of(row) for row in approvals]
    items += [Item(
        id=f"{ALERT}{row['id']}", kind="draft_reply", action="alert",
        bot=ItemBot(id=row["bot_id"], name=row["bot_name"]), space=row["space"], urgency="high",
        channel=channel_of(row["sender"], row["subject"]), title=row["subject"] or row["summary"] or "Alerta",
        body=row["draft"] or "", why=row["summary"] or "", editable=bool(row["draft"]),
        customer=row["sender"] or None, created_at=row["received_at"],
    ) for row in alerts]
    from . import practice

    items += proposals(conn, who) + practice.items(conn, who)
    return sorted(items, key=lambda item: (item.urgency != "high", item.created_at))


def proposals(conn: Connection, who: dict[str, Any]) -> list[Item]:
    """Rotina, vigia e checagem que o bot sugeriu e só começam depois do OK."""
    cards = conn.execute(
        f"""SELECT m.id, m.kind, m.payload, m.created_at, c.bot_id, t.name AS space,
                   coalesce(b.name, %(guide)s) AS bot_name
            FROM messages m JOIN conversations c ON c.id = m.conversation_id
            LEFT JOIN bots b ON b.id = c.bot_id LEFT JOIN team_spaces t ON t.owner_id = c.user_id
            WHERE m.kind IN ('routine', 'watch') AND m.payload->>'status' = 'proposed'
                AND c.company_id = %(company)s AND {OWNERS} AND m.id > c.cleared_through_message_id
                AND m.created_at > clock_timestamp() - %(days)s * interval '1 day'
            ORDER BY m.id LIMIT %(limit)s""",
        {**who, "days": PROPOSAL_DAYS},
    ).fetchall()
    checks = conn.execute(
        f"""SELECT p.id, p.run_at, m.created_at, c.bot_id, s.name AS space, coalesce(b.name, %(guide)s) AS bot_name
            FROM proposals p JOIN messages m ON m.id = p.message_id JOIN conversations c ON c.id = p.conversation_id
            LEFT JOIN tasks t ON t.proposal_id = p.id
            LEFT JOIN bots b ON b.id = c.bot_id LEFT JOIN team_spaces s ON s.owner_id = c.user_id
            WHERE t.id IS NULL AND p.dismissed_at IS NULL AND p.run_at > clock_timestamp()
                AND c.company_id = %(company)s AND {OWNERS} AND p.message_id > c.cleared_through_message_id
            ORDER BY p.message_id LIMIT %(limit)s""",
        who,
    ).fetchall()
    items = []
    for row in cards:
        data = row["payload"]
        routine = row["kind"] == "routine"
        items.append(Item(
            id=f"{ROUTINE if routine else WATCH}{row['id']}", kind="routine", action=row["kind"],
            bot=ItemBot(id=row["bot_id"], name=row["bot_name"]), space=row["space"], created_at=row["created_at"],
            title=f"Fazer sozinho {data['schedule']}" if routine else f"Ficar de olho: {data['label']}",
            body=data["goal"] if routine else data["what"],
            why="" if routine else f"Avisa quando: {data['urgent_when']}",
        ))
    return items + [Item(
        id=f"{RECHECK}{row['id']}", kind="routine", action="recheck",
        bot=ItemBot(id=row["bot_id"], name=row["bot_name"]), space=row["space"], created_at=row["created_at"],
        title="Rechecar leads do CRM", run_at=row["run_at"],
    ) for row in checks]


def edit(conn: Connection, approval: dict[str, Any], text: str, person_id: UUID) -> None:
    """Troca o texto na aprovação e no cartão do chat e guarda o par. Roda antes de aprovar."""
    data, original = approval["payload"], draft_of(approval["action"], approval["payload"])
    assert original is not None
    if text == original:
        return
    if approval["action"] == "browse_permission":
        change: dict[str, Any] = {"draft": text}
    else:
        change = {"arguments": {**data["arguments"], str(text_key(data)): text}}
    conn.execute("UPDATE approvals SET payload = payload || %s WHERE id = %s", (Jsonb(change), approval["id"]))
    conn.execute("UPDATE messages SET payload = payload || %s WHERE id = %s",
                 (Jsonb(change), approval["message_id"]))
    save_edit(conn, original, text, person_id, approval["bot_id"], approval_id=approval["id"])


def save_edit(conn: Connection, original: str, edited: str, person_id: UUID, bot_id: UUID | None, *,
              approval_id: UUID | None = None, watch_event_id: int | None = None,
              practice_id: UUID | None = None) -> None:
    conn.execute(
        """INSERT INTO approval_edits (approval_id, watch_event_id, practice_id, bot_id, original, edited, decided_by)
           VALUES (%s, %s, %s, %s, %s, %s, %s)""",
        (approval_id, watch_event_id, practice_id, bot_id, original, edited, person_id),
    )
