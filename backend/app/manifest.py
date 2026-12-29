"""O que cada integração faz: o que lê, o que altera, quanto custa, quando pede aprovação e o limite do dia.

As listas saem das próprias ferramentas, então a tela não promete uma coisa e o roteador faz outra. O limite vale
para alterações e é da empresa inteira: chegou nele, a ação não roda, mesmo aprovada ou com autonomia ligada.
"""

from typing import Any

from . import credits, mcp, mcp_catalog
from .db import Connection
from .integrations import IntegrationOwner
from .providers import ToolResult
from .usage import TIMEZONE

WHATSAPP = "whatsapp"
FOLLOWUPS = "followups"
DAILY = 200
# Conversa a conversa, com a conta do cliente: volume alto é o que faz o WhatsApp bloquear um número.
DEFAULTS = {WHATSAPP: 50, FOLLOWUPS: 10}

ASKS = "Pede sua aprovação a cada vez, a menos que você ligue a autonomia do bot."
ALWAYS = "Sempre pede sua aprovação, mesmo com a autonomia ligada."
NEVER = "Só lê: nunca altera nada."
TODAY = f"(clock_timestamp() AT TIME ZONE '{TIMEZONE}')::date"


def daily(conn: Connection, company_id: Any, tool: str) -> int:
    row = conn.execute(
        "SELECT daily FROM tool_limits WHERE company_id = %s AND tool = %s", (company_id, tool)).fetchone()
    return row["daily"] if row else DEFAULTS.get(tool, DAILY)


def take(conn: Connection, company_id: Any, tool: str) -> str | None:
    """Conta uma alteração. Devolve o motivo quando o limite de hoje já foi usado."""
    with conn.transaction():
        limit = daily(conn, company_id, tool)
        row = conn.execute(
            f"""INSERT INTO tool_uses AS t (company_id, tool, day, used) SELECT %s, %s, {TODAY}, 1 WHERE %s > 0
                ON CONFLICT (company_id, tool, day) DO UPDATE SET used = t.used + 1 WHERE t.used < %s
                RETURNING used""", (company_id, tool, limit, limit)).fetchone()
    return None if row else (f"A empresa chegou ao limite de {limit} alterações por dia nesta integração. Nada foi feito. "
                             "Quem administra pode mudar o limite em Integrações.")


def run_mcp(conn: Connection, owner: IntegrationOwner, row: dict[str, Any], tool: str, arguments: dict[str, Any],
            allow_external_ai: bool) -> ToolResult:
    """Uma alteração por um servidor conectado, dentro do limite do dia."""
    if reason := take(conn, owner.company_id, row["app"] or str(row["id"])):
        return ToolResult(server=row["name"], tool=tool, arguments=arguments, result=reason, error=True)
    return mcp.run(owner, row, tool, arguments, allow_external_ai)


def listing(conn: Connection, owner: IntegrationOwner) -> list[dict[str, Any]]:
    from . import google_plugins

    found: list[dict[str, Any]] = [
        {"id": WHATSAPP, "name": "WhatsApp", "reads": ["Conversas não lidas"], "writes": ["Enviar uma mensagem"], "approval": ASKS}]
    for product in google_plugins.PRODUCTS:
        names = [name for name, owner_product in google_plugins.TOOL_PRODUCTS.items() if owner_product == product]
        found.append({"id": f"google-{product}", "name": product,
                      "reads": [name for name in names if name not in google_plugins.WRITE_TOOLS],
                      "writes": [name for name in names if name in google_plugins.WRITE_TOOLS]})
    for row in mcp.listing(conn, owner):
        found.append({"id": row["app"] or str(row["id"]), "name": row["name"],
                      "reads": [tool["name"] for tool in row["tools"] if tool["read_only"]],
                      "writes": [tool["name"] for tool in row["tools"] if not tool["read_only"]],
                      "approval": ALWAYS if mcp_catalog.protected(row["app"]) else ASKS})
    used = {row["tool"]: row["used"] for row in conn.execute(
        f"SELECT tool, used FROM tool_uses WHERE company_id = %s AND day = {TODAY}", (owner.company_id,)).fetchall()}
    # Cada consulta ou alteração é mais uma etapa da IA na mesma resposta.
    cost = credits.reply_cost("equilibrado")
    return [{**item, "approval": item.get("approval", ASKS) if item["writes"] else NEVER, "credits": cost,
             "daily": daily(conn, owner.company_id, item["id"]), "used": used.get(item["id"], 0)} for item in found]


def set_daily(conn: Connection, owner: IntegrationOwner, tool: str, value: int) -> None:
    if tool not in {item["id"] for item in listing(conn, owner)}:
        raise LookupError("Integração não encontrada.")
    conn.execute(
        """INSERT INTO tool_limits (company_id, tool, daily) VALUES (%s, %s, %s)
           ON CONFLICT (company_id, tool) DO UPDATE SET daily = EXCLUDED.daily""", (owner.company_id, tool, value))
