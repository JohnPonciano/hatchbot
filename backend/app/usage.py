"""Medição de uso dos provedores de IA.

Cada chamada ao modelo vira um `UsageEvent`. Quem roda um turno abre `recording()`
e grava o que foi coletado com `save()`; fora de um `recording()` o registro é ignorado.
"""

import json
import os
import time
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from . import events as product
from .db import Connection

TIMEZONE = os.getenv("CREDIT_TIMEZONE", "America/Sao_Paulo")
# Rótulo da IA reserva no registro de uso (fallback.py).
RESERVE = "reserva"
LIMIT_KEYS = ("requests_limit", "requests_remaining", "tokens_limit", "tokens_remaining", "reset")

# Cabeçalhos de rate limit de cada provedor, já normalizados para LIMIT_KEYS.
HEADER_MAP: dict[str, dict[str, str]] = {
    "openai": {
        "x-ratelimit-limit-requests": "requests_limit",
        "x-ratelimit-remaining-requests": "requests_remaining",
        "x-ratelimit-limit-tokens": "tokens_limit",
        "x-ratelimit-remaining-tokens": "tokens_remaining",
        "x-ratelimit-reset-tokens": "reset",
    },
    "anthropic": {
        "anthropic-ratelimit-requests-limit": "requests_limit",
        "anthropic-ratelimit-requests-remaining": "requests_remaining",
        "anthropic-ratelimit-tokens-limit": "tokens_limit",
        "anthropic-ratelimit-tokens-remaining": "tokens_remaining",
        "anthropic-ratelimit-tokens-reset": "reset",
    },
}
HEADER_MAP["xai"] = HEADER_MAP["openai"]
HEADER_MAP["openai_compatible"] = HEADER_MAP["openai"]


@dataclass(frozen=True)
class UsageEvent:
    provider: str
    model: str
    status: int
    latency_ms: int
    tokens_in: int = 0
    tokens_out: int = 0
    limits: dict[str, int | str] = field(default_factory=dict)
    # Parte de tokens_in lida do cache (cobrada a ~10%) e gravada no cache (~125%).
    tokens_cached: int = 0
    tokens_cache_write: int = 0


_events: ContextVar[list[UsageEvent] | None] = ContextVar("llm_usage_events", default=None)


@contextmanager
def recording() -> Iterator[list[UsageEvent]]:
    events: list[UsageEvent] = []
    token = _events.set(events)
    try:
        yield events
    finally:
        _events.reset(token)


def record(event: UsageEvent) -> None:
    events = _events.get()
    if events is not None:
        events.append(event)


class Timer:
    def __init__(self) -> None:
        self.start = time.perf_counter()

    def ms(self) -> int:
        return round((time.perf_counter() - self.start) * 1000)


def _count(value: Any) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else 0


@dataclass(frozen=True)
class Tokens:
    """Entrada total (já com o cache), saída, lidos do cache e gravados no cache."""

    tokens_in: int = 0
    tokens_out: int = 0
    tokens_cached: int = 0
    tokens_cache_write: int = 0

    def event_fields(self) -> dict[str, int]:
        return {
            "tokens_in": self.tokens_in,
            "tokens_out": self.tokens_out,
            "tokens_cached": self.tokens_cached,
            "tokens_cache_write": self.tokens_cache_write,
        }


def read_tokens(provider: str, body: Mapping[str, Any] | None) -> Tokens:
    """Lê os tokens do corpo da resposta de cada provedor, separando o que veio do cache."""
    if not isinstance(body, Mapping):
        return Tokens()
    if provider == "gemini":
        meta = body.get("usageMetadata")
        if not isinstance(meta, Mapping):
            return Tokens()
        # promptTokenCount já inclui o cache; raciocínio é cobrado como saída.
        return Tokens(
            _count(meta.get("promptTokenCount")),
            _count(meta.get("candidatesTokenCount")) + _count(meta.get("thoughtsTokenCount")),
            _count(meta.get("cachedContentTokenCount")),
        )
    usage = body.get("usage")
    if not isinstance(usage, Mapping):
        return Tokens()
    if provider == "anthropic":
        # input_tokens não inclui o cache: soma leitura e gravação para ter a entrada total.
        cached = _count(usage.get("cache_read_input_tokens"))
        written = _count(usage.get("cache_creation_input_tokens"))
        return Tokens(
            _count(usage.get("input_tokens")) + cached + written,
            _count(usage.get("output_tokens")),
            cached,
            written,
        )
    if "input_tokens" in usage and "prompt_tokens" not in usage:
        # Responses API (OpenAI e Alibaba): input_tokens/output_tokens.
        details = usage.get("input_tokens_details")
        cached = _count(details.get("cached_tokens")) if isinstance(details, Mapping) else 0
        return Tokens(_count(usage.get("input_tokens")), _count(usage.get("output_tokens")), cached)
    details = usage.get("prompt_tokens_details")
    cached = _count(details.get("cached_tokens")) if isinstance(details, Mapping) else 0
    return Tokens(
        _count(usage.get("prompt_tokens")), _count(usage.get("completion_tokens")), cached
    )


def token_counts(provider: str, body: Mapping[str, Any] | None) -> tuple[int, int]:
    """Tokens de entrada (com o cache) e de saída."""
    tokens = read_tokens(provider, body)
    return tokens.tokens_in, tokens.tokens_out


def rate_limits(provider: str, headers: Mapping[str, str]) -> dict[str, int | str]:
    """Extrai os limites que o provedor informou nos cabeçalhos da resposta."""
    limits: dict[str, int | str] = {}
    for header, key in HEADER_MAP.get(provider, {}).items():
        value = headers.get(header)
        if value is None:
            continue
        value = value.strip()[:40]
        limits[key] = int(value) if value.isdigit() else value
    return limits


def save(
    conn: Connection,
    company_id: UUID,
    user_id: UUID,
    bot_id: UUID | None,
    events: list[UsageEvent],
) -> None:
    for event in events:
        conn.execute(
            """INSERT INTO llm_usage (company_id, user_id, bot_id, provider, model, status,
                   latency_ms, tokens_in, tokens_out, limits, tokens_cached, tokens_cache_write)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
            (
                company_id,
                user_id,
                bot_id,
                event.provider,
                event.model[:160],
                event.status,
                event.latency_ms,
                event.tokens_in,
                event.tokens_out,
                json.dumps(event.limits) if event.limits else None,
                event.tokens_cached,
                event.tokens_cache_write,
            ),
        )
    if switched := sum(event.provider == RESERVE and event.status < 400 for event in events):
        product.emit(conn, company_id, user_id, "provider_fallback", bot_id, calls=switched)


def summary(conn: Connection, company_id: UUID, user_id: UUID | None) -> dict[str, Any]:
    """Uso da empresa (user_id None, para admins) ou de um usuário."""
    scope = (company_id, user_id, user_id)
    where = "company_id = %s AND (%s::uuid IS NULL OR user_id = %s)"
    totals = conn.execute(
        f"""SELECT
               count(*) FILTER (WHERE created_at >= date_trunc('day', now())) AS today_calls,
               coalesce(sum(tokens_in + tokens_out)
                   FILTER (WHERE created_at >= date_trunc('day', now())), 0) AS today_tokens,
               count(*) FILTER (WHERE created_at >= now() - interval '7 days') AS week_calls,
               coalesce(sum(tokens_in + tokens_out)
                   FILTER (WHERE created_at >= now() - interval '7 days'), 0) AS week_tokens,
               count(*) FILTER (WHERE created_at >= now() - interval '7 days'
                   AND status = 429) AS week_rate_limited,
               count(*) FILTER (WHERE created_at >= now() - interval '7 days'
                   AND status >= 400) AS week_errors
           FROM llm_usage WHERE {where}""",
        scope,
    ).fetchone()
    models = conn.execute(
        f"""SELECT provider, model, count(*) AS calls,
                   count(*) FILTER (WHERE status >= 400) AS errors,
                   count(*) FILTER (WHERE status = 429) AS rate_limited,
                   sum(tokens_in)::bigint AS tokens_in, sum(tokens_out)::bigint AS tokens_out,
                   round(avg(latency_ms))::int AS avg_latency_ms, max(created_at) AS last_at
            FROM llm_usage WHERE {where} AND created_at >= now() - interval '7 days'
            GROUP BY provider, model ORDER BY calls DESC LIMIT 20""",
        scope,
    ).fetchall()
    daily = conn.execute(
        """SELECT to_char(day, 'YYYY-MM-DD') AS day, count(u.id) AS calls,
                   coalesce(sum(u.tokens_in + u.tokens_out), 0)::bigint AS tokens
            FROM generate_series(date_trunc('day', now()) - interval '6 days',
                                 date_trunc('day', now()), interval '1 day') AS day
            LEFT JOIN llm_usage u ON date_trunc('day', u.created_at) = day
                AND u.company_id = %s AND (%s::uuid IS NULL OR u.user_id = %s)
            GROUP BY day ORDER BY day""",
        scope,
    ).fetchall()
    limits = conn.execute(
        """SELECT DISTINCT ON (provider, model) provider, model, limits, created_at AS seen_at
           FROM llm_usage WHERE company_id = %s AND limits IS NOT NULL
           ORDER BY provider, model, created_at DESC""",
        (company_id,),
    ).fetchall()
    # A franquia é da empresa: os créditos usados (extrato) contam a empresa inteira.
    credits = conn.execute(
        """SELECT c.monthly_credits,
                  (SELECT coalesce(sum(l.credits), 0)::float FROM credit_ledger l
                   WHERE l.company_id = c.id AND l.source = 'pool'
                       AND l.created_at >= date_trunc('month', now() AT TIME ZONE %s)
                           AT TIME ZONE %s) AS used
           FROM companies c WHERE c.id = %s""",
        (TIMEZONE, TIMEZONE, company_id),
    ).fetchone()
    assert totals is not None and credits is not None
    return {
        "scope": "company" if user_id is None else "user",
        "today": {"calls": totals["today_calls"], "tokens": totals["today_tokens"]},
        "week": {
            "calls": totals["week_calls"],
            "tokens": totals["week_tokens"],
            "errors": totals["week_errors"],
            "rate_limited": totals["week_rate_limited"],
        },
        "credits": {"used": credits["used"], "monthly": credits["monthly_credits"]},
        "models": models,
        "daily": daily,
        "limits": limits,
    }
