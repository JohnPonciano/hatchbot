"""O que cada bot precisa para começar, pedido por ele mesmo na própria conversa logo que nasce.

O cartão mostra o estado de agora: o que já foi conectado em outra tela aparece como feito.
"""

from typing import Any, Protocol
from uuid import UUID

from . import access, company, google_plugins, mcp_catalog
from .actions import post
from .db import Connection
from .integrations import IntegrationOwner

AGENDAS = ("agenda", "app:calendly", "app:calcom")
# Serviços que resolvem cada passo. Um basta.
SERVICES = {"agenda": AGENDAS, "sheets": ("sheets",)}
NAMES = {**access.PRODUCT_NAMES, "app:calendly": "Calendly", "app:calcom": "Cal.com"}


class HasId(Protocol):
    id: UUID


def needs(focus: str, plugins: list[str]) -> list[str]:
    """Cada bot pede só o que o trabalho dele usa, para a equipe não repetir o mesmo pedido."""
    steps = []
    if focus == "messages" or "whatsapp" in plugins:
        steps += ["practice", "whatsapp", "company"] if focus == "messages" else ["whatsapp", "company"]
    if focus == "schedule":
        steps.append("agenda")
    if focus == "analysis":
        steps.append("sheets")
    return steps


def greet[T: HasId](conn: Connection, created: T) -> T:
    """A primeira mensagem do bot. Roda na transação que cria o bot e devolve o próprio bot."""
    bot_id = created.id
    bot = conn.execute(
        "SELECT name, focus, default_plugins, company_id, user_id FROM bots WHERE id = %s", (bot_id,)).fetchone()
    assert bot is not None
    if not needs(bot["focus"], bot["default_plugins"] or []):
        return created
    born = conn.execute(
        """INSERT INTO conversations (company_id, user_id, bot_id) VALUES (%s, %s, %s)
           ON CONFLICT (company_id, user_id, bot_id) WHERE bot_id IS NOT NULL DO NOTHING RETURNING id""",
        (bot["company_id"], bot["user_id"], bot_id)).fetchone()
    conversation = born or conn.execute(
        "SELECT id FROM conversations WHERE company_id = %s AND user_id = %s AND bot_id = %s",
        (bot["company_id"], bot["user_id"], bot_id)).fetchone()
    assert conversation is not None
    # Quem já se apresentou na conversa não cumprimenta de novo.
    hello = f"Oi! Eu sou {bot['name']}. " if born else ""
    post(conn, conversation["id"], f"{hello}Para começar, preciso disto:", bot["name"], "text",
         {"action": "first_steps", "bot_id": str(bot_id)})
    return created


def linked(conn: Connection, owner: IntegrationOwner, bot_id: UUID) -> set[str]:
    """Os serviços que o bot já pode usar."""
    found = {f"{mcp_catalog.PREFIX}{row['app']}" for row in conn.execute(
        """SELECT s.app FROM bot_mcp_servers b JOIN mcp_servers s ON s.id = b.server_id
           WHERE b.bot_id = %s AND s.company_id = %s AND s.user_id = %s AND s.app IS NOT NULL""",
        (bot_id, owner.company_id, owner.user_id)).fetchall()}
    status = google_plugins.status(conn, owner.company_id, owner.user_id)
    return found | {product for product in status["bot_products"].get(str(bot_id), []) if status["products"].get(product)}


def offers(conn: Connection, owner: IntegrationOwner, bot_id: UUID) -> dict[str, str]:
    """O que dá para ligar neste bot: o que falta conectar e o que a conta já conectou para outro bot."""
    account = {f"{mcp_catalog.PREFIX}{row['app']}" for row in conn.execute(
        "SELECT app FROM mcp_servers WHERE company_id = %s AND user_id = %s AND app IS NOT NULL",
        (owner.company_id, owner.user_id)).fetchall()}
    names = {**access.missing(conn, owner, bot_id), **{key: NAMES[key] for key in account & set(NAMES)}}
    ready = linked(conn, owner, bot_id)
    return {key: name for key, name in names.items() if key in NAMES and key not in ready}


def status(conn: Connection, owner: IntegrationOwner, bot: dict[str, Any]) -> list[dict[str, Any]]:
    """Os passos deste bot com o que já está feito. Passo sem nenhum caminho disponível não aparece."""
    steps: list[dict[str, Any]] = []
    ready = linked(conn, owner, bot["id"])
    offered = offers(conn, owner, bot["id"])
    for step in needs(bot["focus"], bot["default_plugins"] or []):
        if step == "practice":
            row = conn.execute("SELECT 1 FROM practice_replies WHERE bot_id = %s AND status <> 'pending'",
                               (bot["id"],)).fetchone()
            steps.append({"id": step, "done": row is not None, "services": []})
        elif step == "whatsapp":
            row = conn.execute(
                "SELECT 1 FROM bot_connections WHERE bot_id = %s AND app = 'whatsapp' AND status = 'connected'",
                (bot["id"],)).fetchone()
            steps.append({"id": step, "done": row is not None, "services": []})
        elif step == "company":
            card = company.load_for(conn, owner.company_id, owner.user_id)
            steps.append({"id": step, "done": bool(card.services and card.hours), "services": []})
        else:
            services = [{"id": item, "name": NAMES[item]} for item in SERVICES[step] if item in offered]
            done = bool(ready & set(SERVICES[step]))
            if done or services:
                steps.append({"id": step, "done": done, "services": services})
    return steps


def request(conn: Connection, owner: IntegrationOwner, bot: dict[str, Any], conversation_id: UUID,
            service: str) -> UUID | None:
    """O cartão de acesso deste serviço, novo ou o que já espera. Aprovado, só liga o serviço ao bot."""
    if service not in {item for options in SERVICES.values() for item in options}:
        return None
    name = offers(conn, owner, bot["id"]).get(service)
    if name is None:
        return None
    waiting = conn.execute(
        """SELECT a.id FROM approvals a JOIN conversations c ON c.id = a.conversation_id
           WHERE a.conversation_id = %s AND a.status = 'pending' AND a.action = 'access_request'
               AND a.payload->>'service' = %s AND a.message_id > c.cleared_through_message_id
           ORDER BY a.message_id DESC LIMIT 1""", (conversation_id, service)).fetchone()
    if waiting is not None:
        return waiting["id"]
    return access.ask(conn, conversation_id, "access_request", f"Vou usar o {name} no meu trabalho.", {
        "bot_id": str(bot["id"]), "bot_name": bot["name"], "service": service, "service_name": name,
        "why": "Para começar a trabalhar.", "token_help": None,
    }, {})
