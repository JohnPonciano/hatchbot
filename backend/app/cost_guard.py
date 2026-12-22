"""Alerta de custo: empresas que passaram do gasto diário de IA esperado. Só avisa, nunca bloqueia."""

from typing import Any

from .credits import CACHE_READ, CACHE_WRITE, tier_prices
from .db import Connection
from .platform import float_setting
from .platform_tools import REFERENCE_PRICES_USD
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
