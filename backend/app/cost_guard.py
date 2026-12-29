"""Alerta de custo: empresas que passaram do gasto diário de IA esperado. Só avisa, nunca bloqueia."""

import time
from types import SimpleNamespace
from typing import Any

from .actions import post
from .credits import CACHE_READ, CACHE_WRITE, tier_prices
from .db import Connection
from .platform import float_setting
from .platform_tools import REFERENCE_PRICES_USD
from .providers import HANNI_NAME
from .usage import RESERVE

# Quem o servidor paga. Chave própria e IA local ficam fora.
SERVER_LABELS = ["openai_compatible", RESERVE, "alibaba_realtime"]
DAYS = 7


def daily_limit() -> float:
    """US$ por empresa e por dia. 0 desliga."""
    return float_setting("daily_cost_alert_usd", "DAILY_COST_ALERT_USD", 3.0, 0.0, 10_000.0)


def estimate(row: dict[str, Any]) -> float:
    """Modelo sem preço de referência conta pelo preço do nível Equilibrado, para não parecer de graça."""
    price_in, price_out = REFERENCE_PRICES_USD.get(row["model"]) or tier_prices("equilibrado")
    cached, written = int(row["cached"]), int(row["written"])
    plain = max(int(row["tokens_in"]) - cached - written, 0)
    return (
        plain * price_in + cached * price_in * CACHE_READ + written * price_in * CACHE_WRITE
        + int(row["tokens_out"]) * price_out
    ) / 1_000_000


def alerts(conn: Connection, timezone: str) -> dict[str, Any]:
    """Dias da última semana acima do limite, do mais recente e mais caro para o resto."""
    limit = daily_limit()
    if limit <= 0:
        return {"limit_usd": 0, "items": []}
    rows = conn.execute(
        """SELECT u.company_id, c.name, to_char(u.created_at AT TIME ZONE %(tz)s, 'YYYY-MM-DD') AS day, u.model,
                  sum(u.tokens_in) AS tokens_in, sum(u.tokens_out) AS tokens_out,
                  sum(u.tokens_cached) AS cached, sum(u.tokens_cache_write) AS written
           FROM llm_usage u JOIN companies c ON c.id = u.company_id
           WHERE u.provider = ANY(%(labels)s) AND u.status < 400
               AND u.created_at >= (date_trunc('day', now() AT TIME ZONE %(tz)s)
                   - %(days)s * interval '1 day') AT TIME ZONE %(tz)s
           GROUP BY 1, 2, 3, 4""",
        {"tz": timezone, "labels": SERVER_LABELS, "days": DAYS - 1},
    ).fetchall()
    spent: dict[tuple, float] = {}
    for row in rows:
        key = (row["company_id"], row["name"], row["day"])
        spent[key] = spent.get(key, 0.0) + estimate(row)
    items = [
        {"company_id": company, "name": name, "day": day, "usd": round(usd, 2)}
        for (company, name, day), usd in spent.items() if usd > limit
    ]
    return {"limit_usd": limit, "items": sorted(items, key=lambda i: (i["day"], i["usd"]), reverse=True)}


def reserve_status(conn: Connection) -> dict[str, Any]:
    from .fallback import settings

    row = conn.execute(
        """SELECT count(*) FILTER (WHERE status < 400) AS answered,
                  count(*) FILTER (WHERE status >= 400) AS failed
           FROM llm_usage WHERE provider = %s AND created_at >= now() - interval '1 day'""",
        (RESERVE,),
    ).fetchone()
    assert row is not None
    return {"configured": settings("equilibrado") is not None, **row}


# Uma instabilidade de dias não vira um aviso por minuto.
WARN_HOURS = 6
WARN_EVERY_SECONDS = 60
FAILURES = 5
WHERE_TO_LOOK = "Veja em Plataforma > Visão geral > Saúde do sistema."
last_look = 0.0


def warn_owner(conn: Connection, now: float | None = None) -> bool:
    """A IA principal caiu: quem administra a plataforma fica sabendo na hora, com aviso no celular."""
    global last_look
    clock = time.monotonic() if now is None else now
    if last_look and clock - last_look < WARN_EVERY_SECONDS:
        return False
    last_look = clock
    with conn.transaction():
        row = conn.execute(
            """SELECT count(*) FILTER (WHERE provider = %(reserve)s AND status < 400) AS answered,
                      count(*) FILTER (WHERE provider = %(reserve)s AND status >= 400) AS failed,
                      count(*) FILTER (WHERE provider = 'openai_compatible' AND status >= 500) AS down
               FROM llm_usage WHERE created_at >= clock_timestamp() - interval '15 minutes'""", {"reserve": RESERVE},
        ).fetchone()
        assert row is not None
        if row["answered"]:
            text = "A IA principal falhou e a reserva assumiu. Os bots continuam respondendo."
        elif row["failed"]:
            text = "A IA principal falhou e a reserva também não respondeu. Os bots estão sem resposta agora."
        elif row["down"] >= FAILURES:
            text = "A IA principal está falhando e não há reserva em uso. Os bots estão sem resposta agora."
        else:
            return False
        admins = conn.execute(
            """SELECT u.id, u.company_id FROM users u WHERE u.platform_admin AND u.disabled_at IS NULL AND NOT EXISTS (
                   SELECT 1 FROM messages m JOIN conversations c ON c.id = m.conversation_id
                   WHERE c.company_id = u.company_id AND c.user_id = u.id AND c.bot_id IS NULL
                       AND m.payload->>'topic' = 'ai_reserve' AND m.content = %s
                       AND m.created_at > clock_timestamp() - %s * interval '1 hour')""",
            (f"{text} {WHERE_TO_LOOK}", WARN_HOURS)).fetchall()
        if admins:
            # Pesado: só entra no worker quando há o que avisar.
            from .api import conversation_for
        for admin in admins:
            conversation = conversation_for(conn, SimpleNamespace(**admin), None)
            post(conn, conversation, f"{text} {WHERE_TO_LOOK}", HANNI_NAME, payload={"push_urgent": True, "topic": "ai_reserve"})
    return bool(admins)
