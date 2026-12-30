"""Gestão da Plataforma: métricas, ficha da empresa, avisos e "entrar como".

Complementa app.platform (empresas, usuários, créditos e registro). Tudo aqui é só para
super admins; cada ação que muda algo fica no registro da Plataforma.
"""

import logging
import os
import time
import traceback
from datetime import datetime
from typing import Any
from uuid import UUID

import httpx

from . import browser, enterprise, workstation
from .db import Connection, connect
from .enterprise import InviteInput, create_workspace, issue_invite
from .enterprise import audit as workspace_audit
from .platform import PlatformError, audit, company_name

logger = logging.getLogger(__name__)
IMPERSONATION_SECONDS = 60 * 60
DAY = "((%(col)s) AT TIME ZONE %%(tz)s)::date"


def day(column: str) -> str:
    return DAY % {"col": column}


# --------------------------------------------------------------------- métricas


def metrics(conn: Connection, timezone: str) -> dict[str, Any]:
    params = {"tz": timezone}
    kpis = conn.execute(
        """SELECT
               (SELECT count(*) FROM companies WHERE NOT is_demo) AS companies,
               (SELECT count(*) FROM companies
                WHERE NOT is_demo AND created_at >= now() - interval '30 days') AS companies_new,
               (SELECT count(*) FROM users WHERE disabled_at IS NULL AND NOT is_space) AS users,
               (SELECT count(*) FROM users
                WHERE NOT is_space AND created_at >= now() - interval '30 days') AS users_new,
               (SELECT count(*) FROM users
                WHERE last_seen_at >= now() - interval '1 day') AS dau,
               (SELECT count(*) FROM users
                WHERE last_seen_at >= now() - interval '7 days') AS wau,
               (SELECT count(*) FROM users
                WHERE last_seen_at >= now() - interval '30 days') AS mau,
               (SELECT count(*) FROM messages
                WHERE role = 'user' AND created_at >= now() - interval '30 days') AS messages,
               (SELECT count(*) FROM bots) AS bots,
               (SELECT count(*) FROM bots
                WHERE created_at >= now() - interval '30 days') AS bots_new,
               (SELECT count(*) FROM signup_requests WHERE status = 'pending') AS signups_pending,
               (SELECT count(*) FROM signup_requests
                WHERE created_at >= now() - interval '30 days') AS signups_new,
               (SELECT coalesce(sum(price_cents), 0) FROM credit_packs
                WHERE paid_at >= now() - interval '30 days' AND sku <> 'grant') AS revenue_cents""",
    ).fetchone()
    ai = conn.execute(
        """SELECT count(*) AS calls,
                  count(*) FILTER (WHERE status >= 400) AS errors,
                  coalesce(sum(tokens_in + tokens_out), 0) AS tokens,
                  coalesce(avg(latency_ms) FILTER (WHERE status < 400), 0)::int AS latency_ms
           FROM llm_usage WHERE created_at >= now() - interval '30 days'"""
    ).fetchone()
    credits = conn.execute(
        """SELECT coalesce(sum(credits), 0)::float AS credits
           FROM credit_ledger WHERE created_at >= now() - interval '30 days'"""
    ).fetchone()
    series = conn.execute(
        f"""WITH days AS (
               SELECT generate_series(
                   (now() AT TIME ZONE %(tz)s)::date - 29, (now() AT TIME ZONE %(tz)s)::date,
                   interval '1 day')::date AS day)
           SELECT d.day,
                  (SELECT count(*) FROM companies c
                   WHERE NOT c.is_demo AND {day('c.created_at')} = d.day) AS companies,
                  (SELECT count(*) FROM users u WHERE NOT u.is_space AND {day('u.created_at')} = d.day) AS users,
                  (SELECT count(*) FROM messages m
                   WHERE m.role = 'user' AND m.created_at >= d.day::timestamp AT TIME ZONE %(tz)s
                     AND m.created_at < (d.day + 1)::timestamp AT TIME ZONE %(tz)s) AS messages,
                  (SELECT count(DISTINCT l.user_id) FROM llm_usage l
                   WHERE l.created_at >= d.day::timestamp AT TIME ZONE %(tz)s
                     AND l.created_at < (d.day + 1)::timestamp AT TIME ZONE %(tz)s) AS people,
                  (SELECT coalesce(sum(k.credits), 0)::float FROM credit_ledger k
                   WHERE k.created_at >= d.day::timestamp AT TIME ZONE %(tz)s
                     AND k.created_at < (d.day + 1)::timestamp AT TIME ZONE %(tz)s) AS credits
           FROM days d ORDER BY d.day""",
        params,
    ).fetchall()
    top = conn.execute(
        """SELECT c.id, c.name, c.suspended_at,
                  coalesce(k.credits, 0)::float AS credits,
                  coalesce(l.calls, 0) AS calls,
                  coalesce(l.people, 0) AS people,
                  coalesce(m.messages, 0) AS messages
           FROM companies c
           LEFT JOIN (SELECT company_id, sum(credits) AS credits FROM credit_ledger
                      WHERE created_at >= now() - interval '30 days' GROUP BY 1) k
               ON k.company_id = c.id
           LEFT JOIN (SELECT company_id, count(*) AS calls, count(DISTINCT user_id) AS people
                      FROM llm_usage WHERE created_at >= now() - interval '30 days' GROUP BY 1) l
               ON l.company_id = c.id
           LEFT JOIN (SELECT v.company_id, count(*) AS messages FROM messages x
                      JOIN conversations v ON v.id = x.conversation_id
                      WHERE x.role = 'user' AND x.created_at >= now() - interval '30 days'
                      GROUP BY 1) m
               ON m.company_id = c.id
           WHERE coalesce(k.credits, 0) > 0 OR coalesce(l.calls, 0) > 0
               OR coalesce(m.messages, 0) > 0
           ORDER BY credits DESC, calls DESC, messages DESC
           LIMIT 10"""
    ).fetchall()
    models = conn.execute(
        """SELECT provider, model, count(*) AS calls,
                  count(*) FILTER (WHERE status >= 400) AS errors,
                  coalesce(sum(tokens_in), 0) AS tokens_in,
                  coalesce(sum(tokens_out), 0) AS tokens_out,
                  coalesce(avg(latency_ms) FILTER (WHERE status < 400), 0)::int AS latency_ms
           FROM llm_usage WHERE created_at >= now() - interval '30 days'
           GROUP BY provider, model ORDER BY calls DESC LIMIT 12"""
    ).fetchall()
    sources = conn.execute(
        """SELECT source, count(*) AS total,
                  count(*) FILTER (WHERE status = 'approved') AS approved
           FROM signup_requests GROUP BY source ORDER BY total DESC"""
    ).fetchall()
    jobs = conn.execute(
        """SELECT count(*) FILTER (WHERE state = 'queued') AS queued,
                  count(*) FILTER (WHERE state = 'running') AS running,
                  extract(epoch FROM now() - min(created_at) FILTER (WHERE state = 'queued'))::int
                      AS oldest_queued_seconds
           FROM agent_jobs"""
    ).fetchone()
    routines = conn.execute(
        """SELECT count(*) FILTER (WHERE active) AS active,
                  count(*) FILTER (WHERE active AND last_error IS NOT NULL) AS failing,
                  count(*) FILTER (WHERE active AND next_run_at < now() - interval '15 minutes')
                      AS late
           FROM routines"""
    ).fetchone()
    return {
        "kpis": {**(kpis or {}), "ai": ai, "credits_30d": credits["credits"] if credits else 0},
        "series": series,
        "top_companies": top,
        "models": models,
        "sources": sources,
        "health": {"jobs": jobs, "routines": routines},
    }


def services() -> dict[str, Any]:
    """Serviços externos à API. Fica fora da transação: cada um pode demorar alguns segundos."""
    return {
        "browser": browser.capacity(),
        "workstation": {"configured": workstation.configured()},
    }


# ------------------------------------------------------------- ficha da empresa


def company(conn: Connection, company_id: UUID, timezone: str) -> dict[str, Any]:
    info = conn.execute(
        """SELECT id, name, notes, is_demo, created_at, suspended_at, monthly_credits,
                  allow_external_ai, plan, custom_plan, plan_offer, own_key, extra_bots, extra_seats, extra_machines,
                  plan_status, trial_ends_at, payment_link
           FROM companies WHERE id = %s""",
        (company_id,),
    ).fetchone()
    if info is None:
        raise PlatformError(404, "Empresa não encontrada.")
    members = conn.execute(
        """SELECT u.id, u.name, u.email, u.role, u.platform_admin, u.disabled_at, u.created_at,
                  u.last_seen_at,
                  EXISTS (SELECT 1 FROM sessions s WHERE s.user_id = u.id
                          AND s.expires_at > now() AND s.impersonator_id IS NULL) AS online
           FROM users u WHERE u.company_id = %s AND NOT u.is_space
           ORDER BY u.disabled_at IS NOT NULL, u.role, lower(u.name)""",
        (company_id,),
    ).fetchall()
    bots = conn.execute(
        """SELECT b.id, b.name, b.focus, b.model_tier, b.created_at, u.name AS owner,
                  (SELECT max(l.created_at) FROM llm_usage l WHERE l.bot_id = b.id) AS last_used
           FROM bots b JOIN users u ON u.id = b.user_id
           WHERE b.company_id = %s ORDER BY last_used DESC NULLS LAST, b.created_at DESC
           LIMIT 100""",
        (company_id,),
    ).fetchall()
    invites = conn.execute(
        """SELECT id, email, role, created_at, expires_at FROM workspace_invites
           WHERE company_id = %s AND accepted_at IS NULL AND revoked_at IS NULL
             AND expires_at > now()
           ORDER BY created_at DESC""",
        (company_id,),
    ).fetchall()
    usage = conn.execute(
        """WITH months AS (
               SELECT generate_series(
                   date_trunc('month', now() AT TIME ZONE %(tz)s) - interval '5 months',
                   date_trunc('month', now() AT TIME ZONE %(tz)s), interval '1 month')::date
                   AS month)
           SELECT m.month,
                  (SELECT coalesce(sum(k.credits), 0)::float FROM credit_ledger k
                   WHERE k.company_id = %(company)s
                     AND k.created_at >= m.month::timestamp AT TIME ZONE %(tz)s
                     AND k.created_at < (m.month + interval '1 month') AT TIME ZONE %(tz)s)
                      AS credits,
                  (SELECT count(*) FROM llm_usage l
                   WHERE l.company_id = %(company)s
                     AND l.created_at >= m.month::timestamp AT TIME ZONE %(tz)s
                     AND l.created_at < (m.month + interval '1 month') AT TIME ZONE %(tz)s)
                      AS calls
           FROM months m ORDER BY m.month""",
        {"tz": timezone, "company": company_id},
    ).fetchall()
    window = "created_at >= now() - interval '30 days'"
    consumption = {
        "bots": conn.execute(
            f"""SELECT coalesce(b.name, 'Sem bot') AS label, sum(k.credits)::float AS credits,
                       count(*) AS uses
                FROM credit_ledger k LEFT JOIN bots b ON b.id = k.bot_id
                WHERE k.company_id = %s AND k.{window}
                GROUP BY 1 ORDER BY credits DESC LIMIT 10""",
            (company_id,),
        ).fetchall(),
        "people": conn.execute(
            f"""SELECT u.name AS label, sum(k.credits)::float AS credits, count(*) AS uses
                FROM credit_ledger k JOIN users u ON u.id = k.user_id
                WHERE k.company_id = %s AND k.{window}
                GROUP BY 1 ORDER BY credits DESC LIMIT 10""",
            (company_id,),
        ).fetchall(),
        "tiers": conn.execute(
            f"""SELECT tier || ' · ' || source AS label, sum(credits)::float AS credits,
                       count(*) AS uses
                FROM credit_ledger WHERE company_id = %s AND {window}
                GROUP BY tier, source ORDER BY credits DESC""",
            (company_id,),
        ).fetchall(),
        "ai": conn.execute(
            f"""SELECT count(*) AS calls, count(*) FILTER (WHERE status >= 400) AS errors,
                       coalesce(sum(tokens_in + tokens_out), 0) AS tokens,
                       coalesce(avg(latency_ms) FILTER (WHERE status < 400), 0)::int
                           AS latency_ms
                FROM llm_usage WHERE company_id = %s AND {window}""",
            (company_id,),
        ).fetchone(),
    }
    packs = conn.execute(
        """SELECT id, sku, credits, used::float AS used, price_cents, created_at, paid_at,
                  expires_at, cancelled_at, note
           FROM credit_packs WHERE company_id = %s ORDER BY created_at DESC LIMIT 20""",
        (company_id,),
    ).fetchall()
    history = conn.execute(
        """(SELECT 'platform' AS origin, a.action, a.subject, a.created_at, u.name AS actor
            FROM platform_audit a JOIN users u ON u.id = a.actor_id
            WHERE a.company_id = %(company)s ORDER BY a.id DESC LIMIT 40)
           UNION ALL
           (SELECT 'workspace', w.action, w.subject, w.created_at, u.name
            FROM workspace_audit w LEFT JOIN users u ON u.id = w.actor_id
            WHERE w.company_id = %(company)s ORDER BY w.id DESC LIMIT 40)
           ORDER BY created_at DESC LIMIT 60""",
        {"company": company_id},
    ).fetchall()
    bots_total = conn.execute(
        "SELECT count(*) AS n FROM bots WHERE company_id = %s", (company_id,),
    ).fetchone()["n"]
    machines_running = conn.execute(
        """SELECT count(*) AS n FROM agent_jobs j
           JOIN conversations c ON c.id = j.conversation_id
           WHERE c.company_id = %s AND j.kind = 'browse' AND j.state = 'running'""",
        (company_id,),
    ).fetchone()["n"]
    return {
        **info,
        "plan_limits": enterprise.plan_limits(dict(info)),
        "plan_usage": {
            "bots": int(bots_total),
            "users": sum(1 for member in members if not member["disabled_at"]),
            "machines_running": int(machines_running),
        },
        "members": members,
        "bots": bots,
        "invites": invites,
        "usage": usage,
        "packs": packs,
        "consumption": consumption,
        "history": history,
    }


def update_details(
    conn: Connection, actor_id: UUID, company_id: UUID, name: str | None, notes: str | None
) -> None:
    current = company_name(conn, company_id)
    if name is not None and name != current:
        conn.execute("UPDATE companies SET name = %s WHERE id = %s", (name, company_id))
        audit(conn, actor_id, company_id, "company.renamed", f"{current} → {name}")
    if notes is not None:
        conn.execute("UPDATE companies SET notes = %s WHERE id = %s", (notes, company_id))
        audit(conn, actor_id, company_id, "company.notes", name or current)


def create_company(
    conn: Connection, actor_id: UUID, name: str, email: str, base_url: str
) -> dict[str, Any]:
    # Empresa nova: o e-mail pode já existir em outra empresa (login escolhe a empresa).
    company_id = create_workspace(conn, name)
    workspace_audit(conn, company_id, None, "workspace_created", name)
    invite = issue_invite(conn, company_id, None, InviteInput(email=email, role="admin"))
    audit(conn, actor_id, company_id, "company.created", f"{name} · {email}")
    return {
        "email": email,
        "name": email.split("@")[0],
        "company": name,
        "company_id": company_id,
        "link": f"{base_url.rstrip('/')}/#convite={invite.token}",
        "expires_at": invite.expires_at,
    }


def delete_company(conn: Connection, actor_id: UUID, company_id: UUID) -> dict[str, Any]:
    """Apaga a empresa e tudo dela, em ordem de dependência, com auditoria.

    Descobre as tabelas pelas colunas de escopo (company/user/conversation/bot)
    e repete passes até nada mais sair — quem referencia o quê se resolve sozinho.
    Registros históricos com company_id anulável (auditoria da plataforma, erros)
    são desvinculados em vez de apagados. Qualquer FK restante no fim derruba a
    transação inteira (nada fica pela metade).
    """
    import re

    from psycopg import Error as PgError

    company = conn.execute(
        "SELECT name FROM companies WHERE id = %s", (company_id,)).fetchone()
    if company is None:
        raise PlatformError(404, "Empresa não encontrada.")
    user_ids = [row["id"] for row in conn.execute(
        "SELECT id FROM users WHERE company_id = %s", (company_id,)).fetchall()]
    conv_ids = [row["id"] for row in conn.execute(
        "SELECT id FROM conversations WHERE company_id = %s", (company_id,)).fetchall()]
    bot_ids = [row["id"] for row in conn.execute(
        "SELECT id FROM bots WHERE company_id = %s", (company_id,)).fetchall()]
    columns = conn.execute(
        """SELECT table_name, column_name, is_nullable FROM information_schema.columns
           WHERE table_schema = current_schema()
             AND column_name IN ('company_id', 'user_id', 'conversation_id', 'bot_id')""",
    ).fetchall()
    tables: dict[str, dict[str, bool]] = {}
    for row in columns:
        if re.fullmatch(r"[a-z_][a-z0-9_]*", row["table_name"]):
            tables.setdefault(row["table_name"], {})[row["column_name"]] = (
                row["is_nullable"] == "YES")
    deleted: dict[str, int] = {}
    with conn.transaction():
        for table, cols in sorted(tables.items()):
            if table == "companies":
                continue
            if cols.get("company_id"):
                conn.execute(
                    f'UPDATE "{table}" SET company_id = NULL WHERE company_id = %s',
                    (company_id,))
        for _pass in range(12):
            removed = 0
            for table, cols in sorted(tables.items()):
                if table == "companies":
                    continue
                clauses: list[str] = []
                params: list[Any] = []
                if "company_id" in cols:
                    clauses.append("company_id = %s")
                    params.append(company_id)
                if "user_id" in cols and user_ids:
                    clauses.append("user_id = ANY(%s)")
                    params.append(user_ids)
                if "conversation_id" in cols and conv_ids:
                    clauses.append("conversation_id = ANY(%s)")
                    params.append(conv_ids)
                if "bot_id" in cols and bot_ids:
                    clauses.append("bot_id = ANY(%s)")
                    params.append(bot_ids)
                if not clauses:
                    continue
                try:
                    with conn.transaction():
                        removed += conn.execute(
                            f'DELETE FROM "{table}" WHERE ' + " OR ".join(clauses), params,
                        ).rowcount
                except PgError:
                    continue
            if not removed:
                break
        conn.execute("DELETE FROM companies WHERE id = %s", (company_id,))
        audit(conn, actor_id, None, "company.deleted",
              f"{company['name']} ({company_id}) · usuários: {len(user_ids)} · bots: {len(bot_ids)}")
    deleted["company"] = 1
    return {"company_id": str(company_id), "users": len(user_ids), "bots": len(bot_ids)}


def invite_admin(
    conn: Connection, actor_id: UUID, company_id: UUID, email: str, role: str, base_url: str
) -> dict[str, Any]:
    name = company_name(conn, company_id)
    if conn.execute(
        "SELECT 1 FROM users WHERE email = %s AND company_id = %s", (email, company_id),
    ).fetchone():
        raise PlatformError(409, "Esse e-mail já tem conta nesta empresa.")
    conn.execute(
        """UPDATE workspace_invites SET revoked_at = clock_timestamp()
           WHERE company_id = %s AND email = %s AND accepted_at IS NULL AND revoked_at IS NULL""",
        (company_id, email),
    )
    invite = issue_invite(
        conn, company_id, None, InviteInput(email=email, role="admin" if role == "admin" else "member")
    )
    audit(conn, actor_id, company_id, "company.invite", f"{name}: {email} ({role})")
    return {
        "email": email,
        "name": email.split("@")[0],
        "company": name,
        "company_id": company_id,
        "link": f"{base_url.rstrip('/')}/#convite={invite.token}",
        "expires_at": invite.expires_at,
    }


def end_company_sessions(conn: Connection, actor_id: UUID, company_id: UUID) -> int:
    name = company_name(conn, company_id)
    actor = conn.execute("SELECT company_id FROM users WHERE id = %s", (actor_id,)).fetchone()
    keep = actor_id if actor and actor["company_id"] == company_id else None
    rows = conn.execute(
        """DELETE FROM sessions WHERE user_id IN (SELECT id FROM users WHERE company_id = %s)
               AND user_id IS DISTINCT FROM %s
           RETURNING 1""",
        (company_id, keep),
    ).fetchall()
    audit(conn, actor_id, company_id, "company.sessions_ended", name)
    return len(rows)


def end_user_sessions(conn: Connection, actor_id: UUID, user_id: UUID) -> int:
    if user_id == actor_id:
        raise PlatformError(409, "Para sair das suas sessões, use Sair.")
    target = conn.execute(
        "SELECT email, company_id FROM users WHERE id = %s", (user_id,)
    ).fetchone()
    if target is None:
        raise PlatformError(404, "Usuário não encontrado.")
    rows = conn.execute(
        "DELETE FROM sessions WHERE user_id = %s RETURNING 1", (user_id,)
    ).fetchall()
    audit(conn, actor_id, target["company_id"], "user.sessions_ended", target["email"])
    return len(rows)


# ------------------------------------------------------------------ catálogo de modelos

SUGGESTED_MODELS = [
    ("opencode", "muse-ember-1.1-free"),
    ("server", "qwen3-coder-plus"),
    ("server", "qwen-audio-3.0-realtime-plus"),
    ("server", "qwen-image-2.0-pro"),
    ("server", "wan2.6-t2v"),
]
_catalog_cache: tuple[float, dict[str, Any]] | None = None


def classify_model(model_id: str) -> list[str]:
    """Categorias prováveis de um modelo pelo nome (heurística para montar os seletores)."""
    name = model_id.lower()
    categories: list[str] = []
    if "image" in name:
        categories.append("image")
    if "wan" in name or "t2v" in name or "video" in name:
        categories.append("video")
    if "audio" in name or "realtime" in name or name.startswith("tts"):
        categories.append("voice")
    if "coder" in name or "ember" in name or "-code" in name:
        categories.extend(["chat", "coder"])
    elif not categories:
        categories.append("chat")
    return categories


def _fetch_model_ids(base_url: str, api_key: str) -> list[str]:
    with httpx.Client(timeout=10, trust_env=False) as client:
        response = client.get(
            f"{base_url.rstrip('/')}/models",
            headers={"Authorization": f"Bearer {api_key}"} if api_key else {},
        )
        response.raise_for_status()
        payload = response.json()
    rows = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        return []
    return [str(row["id"]) for row in rows if isinstance(row, dict) and row.get("id")]


def model_catalog() -> dict[str, Any]:
    """Modelos disponíveis nas APIs configuradas (servidor + OpenCode), com cache de 5 min."""
    global _catalog_cache
    now = time.monotonic()
    if _catalog_cache is not None and _catalog_cache[0] > now:
        return {**_catalog_cache[1], "cached": True}
    sources: dict[str, str] = {}
    found: dict[tuple[str, str], dict[str, Any]] = {}
    for source, model_id in SUGGESTED_MODELS:
        found[(source, model_id)] = {
            "id": model_id, "source": source, "categories": classify_model(model_id),
        }
    mode = os.getenv("LLM_PROVIDER", "mock").strip()
    if mode == "openai_compatible":
        base_url = os.getenv("LLM_BASE_URL", "").strip()
        key = os.getenv("LLM_API_KEY", "").strip()
        if base_url and key:
            try:
                for model_id in _fetch_model_ids(base_url, key):
                    found.setdefault(("server", model_id), {
                        "id": model_id, "source": "server", "categories": classify_model(model_id),
                    })
                sources["server"] = "ok"
            except Exception:  # noqa: BLE001 - catálogo parcial vale mais que erro no painel
                sources["server"] = "unavailable"
        else:
            sources["server"] = "not_configured"
    elif mode in {"ollama", "lmstudio"}:
        try:
            from .integrations import list_local_models

            for model_id in list_local_models(mode):
                found.setdefault(("local", model_id), {
                    "id": model_id, "source": "local", "categories": classify_model(model_id),
                })
            sources["local"] = "ok"
        except Exception:  # noqa: BLE001
            sources["local"] = "unavailable"
    else:
        sources["server"] = "not_configured"
    opencode_key = (os.getenv("WORKSTATION_MODEL_API_KEY", "").strip()
                    or os.getenv("OPENCODE_API_KEY", "").strip())
    if opencode_key:
        try:
            base = (os.getenv("WORKSTATION_MODEL_BASE_URL", "").strip()
                    or "https://opencode.ai/inference/openai/v1")
            for model_id in _fetch_model_ids(base, opencode_key):
                found.setdefault(("opencode", model_id), {
                    "id": model_id, "source": "opencode", "categories": classify_model(model_id),
                })
            sources["opencode"] = "ok"
        except Exception:  # noqa: BLE001
            sources["opencode"] = "unavailable"
    else:
        sources["opencode"] = "not_configured"
    result = {
        "models": sorted(found.values(), key=lambda item: (item["source"], item["id"])),
        "sources": sources, "cached": False,
    }
    _catalog_cache = (now + 300, result)
    return result


# ------------------------------------------------------------------ custos e cotas

# Preço de referência (US$ por 1M de tokens, entrada/saída) para estimar o valor do uso —
# o Token Plan é pacote fixo; isto mostra quanto custaria no pay-as-you-go, modelo a modelo.
REFERENCE_PRICES_USD = {
    "qwen3.8-max": (2.0, 6.0),
    "qwen3.8-flash": (0.15, 0.47),
    "qwen4-max": (2.0, 6.0),
    "qwen3.7-plus": (0.5, 2.0),
    "qwen3-coder-plus": (0.5, 1.5),
    "gemini-3.8-flash": (0.75, 3.75),
}
_costs_cache: tuple[float, dict[str, Any]] | None = None


def estimate_usd(model: str, tokens_in: int, tokens_out: int) -> float:
    price = REFERENCE_PRICES_USD.get(model)
    if price is None:
        return 0.0
    return (tokens_in * price[0] + tokens_out * price[1]) / 1_000_000


def sum_sendgrid_stats(payload: Any) -> tuple[int, int]:
    """Soma requests/delivered dos stats diários do SendGrid (formato da API v3)."""
    requests = delivered = 0
    rows = payload.get("stats") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        return requests, delivered
    for row in rows:
        if not isinstance(row, dict):
            continue
        for item in row.get("stats") or []:
            if isinstance(item, dict):
                metrics = item.get("metrics") or {}
                requests += int(metrics.get("requests") or 0)
                delivered += int(metrics.get("delivered") or 0)
    return requests, delivered


def _get_json(url: str, key: str) -> tuple[int, Any]:
    with httpx.Client(timeout=8, trust_env=False) as client:
        response = client.get(url, headers={"Authorization": f"Bearer {key}"})
    try:
        return response.status_code, response.json()
    except ValueError:
        return response.status_code, None


def _sendgrid_costs() -> dict[str, Any]:
    from .registration import mail_status

    status = mail_status()
    result: dict[str, Any] = {
        "provider": status["provider"], "issue": status["issue"],
        "status": "not_configured", "requests_30d": None, "delivered_30d": None,
    }
    key = os.getenv("DOT_SENDGRID_API_KEY", "").strip()
    if status["provider"] != "SendGrid" or not key:
        return result
    try:
        from datetime import date, timedelta

        end = date.today()
        start = end - timedelta(days=29)
        code, payload = _get_json(
            "https://api.sendgrid.com/v3/stats"
            f"?start_date={start.isoformat()}&end_date={end.isoformat()}&aggregated_by=day",
            key,
        )
    except Exception:  # noqa: BLE001 - painel parcial vale mais que erro
        return {**result, "status": "unavailable"}
    if code != 200:
        return {**result, "status": "unavailable"}
    requests, delivered = sum_sendgrid_stats(payload)
    return {**result, "status": "ok", "requests_30d": requests, "delivered_30d": delivered}


def _opencode_go_costs() -> dict[str, Any]:
    key = (os.getenv("OPENCODE_API_KEY", "").strip()
           or os.getenv("WORKSTATION_MODEL_API_KEY", "").strip())
    if not key:
        return {"status": "not_configured", "usage": None}
    try:
        code, payload = _get_json("https://opencode.ai/inference/go/v1/usage", key)
    except Exception:  # noqa: BLE001
        return {"status": "unavailable", "usage": None}
    if code == 403:
        return {"status": "no_go", "usage": None}
    if code != 200 or not isinstance(payload, dict):
        return {"status": "unavailable", "usage": None}
    return {"status": "ok", "usage": payload.get("usage")}


def costs(conn: Connection) -> dict[str, Any]:
    """Visão de custo para manter a plataforma de pé: uso do Token Plan (estimado), e-mail
    (SendGrid) e cota do OpenCode Go quando há chave. Cache de 5 min como o catálogo."""
    global _costs_cache
    now = time.monotonic()
    if _costs_cache is not None and _costs_cache[0] > now:
        return {**_costs_cache[1], "cached": True}
    rows = conn.execute(
        """SELECT model, count(*) AS calls,
                  COALESCE(sum(tokens_in), 0) AS tokens_in,
                  COALESCE(sum(tokens_out), 0) AS tokens_out
           FROM llm_usage
           WHERE created_at >= clock_timestamp() - interval '30 days'
           GROUP BY model ORDER BY calls DESC"""
    ).fetchall()
    models = []
    total_usd = 0.0
    for row in rows:
        usd = estimate_usd(row["model"], int(row["tokens_in"]), int(row["tokens_out"]))
        total_usd += usd
        models.append({
            "model": row["model"], "calls": int(row["calls"]),
            "tokens_in": int(row["tokens_in"]), "tokens_out": int(row["tokens_out"]),
            "estimated_usd": round(usd, 4),
        })
    result = {
        "token_plan": {
            "calls_30d": sum(item["calls"] for item in models),
            "tokens_in_30d": sum(item["tokens_in"] for item in models),
            "tokens_out_30d": sum(item["tokens_out"] for item in models),
            "estimated_usd_30d": round(total_usd, 2),
            "models": models,
        },
        "sendgrid": _sendgrid_costs(),
        "opencode_go": _opencode_go_costs(),
        "cached": False,
    }
    _costs_cache = (now + 300, result)
    return result


# ------------------------------------------------------------------ acessar empresa

ACCESS_SECONDS = IMPERSONATION_SECONDS


def access_company(conn: Connection, actor_id: UUID, company_id: UUID, token_hash: str) -> None:
    """Abre uma sessão de 1 h do super admin no contexto de outra empresa (sem virar membro).

    A sessão roda como uma linha de usuário da empresa alvo com o e-mail do super admin:
    é essa identidade que satisfaz as FKs (company_id, user_id) e o papel de admin do tenant.
    A linha é reutilizada a cada acesso; o login continua caindo na conta-casa (ver login).
    """
    actor = conn.execute(
        """SELECT email, name, password_hash, company_id, platform_admin, disabled_at
           FROM users WHERE id = %s""",
        (actor_id,),
    ).fetchone()
    if actor is None or not actor["platform_admin"]:
        raise PlatformError(403, "Esta área é só para quem administra a plataforma.")
    if actor["disabled_at"]:
        raise PlatformError(403, "Sua conta de super admin está desativada.")
    target = conn.execute(
        "SELECT name, suspended_at FROM companies WHERE id = %s", (company_id,)
    ).fetchone()
    if target is None:
        raise PlatformError(404, "Empresa não encontrada.")
    if company_id == actor["company_id"]:
        raise PlatformError(409, "Você já está na sua empresa.")
    if target["suspended_at"]:
        raise PlatformError(409, "Reative a empresa antes de acessá-la.")
    shadow = conn.execute(
        """INSERT INTO users (id, company_id, email, name, password_hash, role,
               must_change_password, password_expires_at)
           VALUES (gen_random_uuid(), %s, %s, %s, %s, 'admin', false, NULL)
           ON CONFLICT (company_id, email) DO UPDATE SET
               name = EXCLUDED.name, password_hash = EXCLUDED.password_hash,
               role = 'admin', must_change_password = false,
               password_expires_at = NULL, disabled_at = NULL
           RETURNING id""",
        (company_id, actor["email"], actor["name"], actor["password_hash"]),
    ).fetchone()
    conn.execute(
        """INSERT INTO sessions (token_hash, user_id, expires_at, impersonator_id, active_company_id)
           VALUES (%s, %s, clock_timestamp() + %s * interval '1 second', %s, %s)""",
        (token_hash, shadow["id"], ACCESS_SECONDS, actor_id, company_id),
    )
    audit(conn, actor_id, company_id, "company.access_started", target["name"])


# ------------------------------------------------------------------ entrar como


def impersonate(conn: Connection, actor_id: UUID, user_id: UUID, token_hash: str) -> None:
    """Abre uma sessão de 1 h como outra pessoa. Não vale para super admins nem contas fora do ar."""
    if user_id == actor_id:
        raise PlatformError(409, "Você já está na sua conta.")
    target = conn.execute(
        """SELECT u.email, u.company_id, u.platform_admin, u.disabled_at, c.suspended_at
           FROM users u JOIN companies c ON c.id = u.company_id WHERE u.id = %s AND NOT u.is_space""",
        (user_id,),
    ).fetchone()
    if target is None:
        raise PlatformError(404, "Usuário não encontrado.")
    if target["platform_admin"]:
        raise PlatformError(403, "Não dá para entrar como outro super admin.")
    if target["disabled_at"] or target["suspended_at"]:
        raise PlatformError(409, "Reative a pessoa ou a empresa antes de entrar como ela.")
    conn.execute(
        """INSERT INTO sessions (token_hash, user_id, expires_at, impersonator_id)
           VALUES (%s, %s, clock_timestamp() + %s * interval '1 second', %s)""",
        (token_hash, user_id, IMPERSONATION_SECONDS, actor_id),
    )
    audit(conn, actor_id, target["company_id"], "user.impersonated", target["email"])


# ----------------------------------------------------------------------- avisos


ANNOUNCEMENT_COLUMNS = """a.id, a.message, a.level, a.company_id, c.name AS company,
    a.starts_at, a.ends_at, a.created_at, u.name AS created_by,
    (a.starts_at <= now() AND (a.ends_at IS NULL OR a.ends_at > now())) AS live"""


def announcements(conn: Connection) -> list[dict[str, Any]]:
    return conn.execute(
        f"""SELECT {ANNOUNCEMENT_COLUMNS} FROM announcements a
            LEFT JOIN companies c ON c.id = a.company_id
            LEFT JOIN users u ON u.id = a.created_by
            ORDER BY live DESC, a.created_at DESC LIMIT 100"""
    ).fetchall()


def create_announcement(
    conn: Connection,
    actor_id: UUID,
    message: str,
    level: str,
    company_id: UUID | None,
    ends_at: datetime | None,
) -> None:
    target = company_name(conn, company_id) if company_id else "todo mundo"
    conn.execute(
        """INSERT INTO announcements (message, level, company_id, ends_at, created_by)
           VALUES (%s, %s, %s, %s, %s)""",
        (message, level, company_id, ends_at, actor_id),
    )
    audit(conn, actor_id, company_id, "announcement.created", f"{target}: {message}")


def end_announcement(conn: Connection, actor_id: UUID, announcement_id: UUID) -> None:
    row = conn.execute(
        """UPDATE announcements SET ends_at = clock_timestamp()
           WHERE id = %s AND (ends_at IS NULL OR ends_at > clock_timestamp())
               AND starts_at < clock_timestamp()
           RETURNING company_id, message""",
        (announcement_id,),
    ).fetchone()
    if row is None:
        raise PlatformError(404, "Aviso não encontrado ou já encerrado.")
    audit(conn, actor_id, row["company_id"], "announcement.ended", row["message"])


def live_announcements(conn: Connection, company_id: UUID) -> list[dict[str, Any]]:
    return conn.execute(
        """SELECT id, message, level FROM announcements
           WHERE starts_at <= now() AND (ends_at IS NULL OR ends_at > now())
             AND (company_id IS NULL OR company_id = %s)
           ORDER BY level = 'warning' DESC, created_at DESC LIMIT 3""",
        (company_id,),
    ).fetchall()


# ------------------------------------------------------------------- registro


def history(
    conn: Connection, query: str, action: str, company_id: UUID | None,
    initiator: str = "",
) -> list[dict[str, Any]]:
    pattern = "%" + query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    nobody = initiator == "nobody"
    return conn.execute(
        """SELECT a.id, a.action, a.subject, a.created_at, u.name AS actor,
                  a.company_id, c.name AS company, a.initiator_kind, a.initiator_id
           FROM platform_audit a JOIN users u ON u.id = a.actor_id
           LEFT JOIN companies c ON c.id = a.company_id
           WHERE (%(q)s = '' OR a.subject ILIKE %(p)s OR u.name ILIKE %(p)s OR c.name ILIKE %(p)s)
             AND (%(action)s = '' OR a.action LIKE %(action)s || '%%')
             AND (%(company)s::uuid IS NULL OR a.company_id = %(company)s::uuid)
             AND (%(initiator)s = '' OR (%(nobody)s AND a.initiator_kind <> 'person')
                  OR (%(nobody)s = false AND a.initiator_kind = 'person'))
           ORDER BY a.id DESC LIMIT 500""",
        {"q": query, "p": pattern, "action": action, "company": company_id,
         "initiator": initiator, "nobody": nobody},
    ).fetchall()


# -------------------------------------------------------------------- erros


def record_error(
    source: str,
    exc: BaseException,
    *,
    company_id: Any = None,
    user_id: Any = None,
    method: str | None = None,
    path: str | None = None,
) -> None:
    """Guarda um erro inesperado para o relatório. Nunca levanta: é só registro."""
    error = f"{type(exc).__name__}: {exc}"[:300]
    detail = "".join(traceback.format_exception(exc))[-4000:]
    try:
        with connect() as conn, conn.transaction():
            conn.execute(
                """INSERT INTO error_events (source, company_id, user_id, method, path, error,
                       detail)
                   VALUES (%s, %s, %s, %s, %s, %s, %s)""",
                (source, company_id, user_id, method, path, error, detail),
            )
    except Exception as failure:  # noqa: BLE001 - o registro de erro não pode derrubar nada
        logger.warning("Não deu para registrar o erro: %s", type(failure).__name__)


def errors(conn: Connection, days: int, company_id: UUID | None) -> dict[str, Any]:
    params = {"days": days, "company": company_id}
    scope = "(%(company)s::uuid IS NULL OR {col} = %(company)s::uuid)"
    since = "created_at >= now() - %(days)s * interval '1 day'"
    summary = conn.execute(
        f"""SELECT
               (SELECT count(*) FROM llm_usage WHERE status >= 400 AND {since}
                  AND {scope.format(col="company_id")}) AS ai_errors,
               (SELECT count(*) FROM llm_usage WHERE {since}
                  AND {scope.format(col="company_id")}) AS ai_calls,
               (SELECT count(*) FROM error_events WHERE {since}
                  AND {scope.format(col="company_id")}) AS app_errors,
               (SELECT count(*) FROM routines r JOIN conversations v ON v.id = r.conversation_id
                WHERE r.active AND r.last_error IS NOT NULL
                  AND {scope.format(col="v.company_id")}) AS routines_failing""",
        params,
    ).fetchone()
    groups = conn.execute(
        f"""SELECT l.company_id, c.name AS company, l.provider, l.model, l.status,
                   count(*) AS total, max(l.created_at) AS last_at
            FROM llm_usage l JOIN companies c ON c.id = l.company_id
            WHERE l.status >= 400 AND l.{since} AND {scope.format(col="l.company_id")}
            GROUP BY 1, 2, 3, 4, 5 ORDER BY total DESC, last_at DESC LIMIT 50""",
        params,
    ).fetchall()
    ai = conn.execute(
        f"""SELECT l.id, l.company_id, c.name AS company, u.name AS person, b.name AS bot,
                   l.provider, l.model, l.status, l.latency_ms, l.created_at
            FROM llm_usage l JOIN companies c ON c.id = l.company_id
            LEFT JOIN users u ON u.id = l.user_id LEFT JOIN bots b ON b.id = l.bot_id
            WHERE l.status >= 400 AND l.{since} AND {scope.format(col="l.company_id")}
            ORDER BY l.created_at DESC LIMIT 100""",
        params,
    ).fetchall()
    app = conn.execute(
        f"""SELECT e.id, e.source, e.company_id, c.name AS company, u.name AS person,
                   e.method, e.path, e.error, e.detail, e.created_at
            FROM error_events e LEFT JOIN companies c ON c.id = e.company_id
            LEFT JOIN users u ON u.id = e.user_id
            WHERE e.{since} AND {scope.format(col="e.company_id")}
            ORDER BY e.created_at DESC LIMIT 100""",
        params,
    ).fetchall()
    routines = conn.execute(
        f"""SELECT r.id, v.company_id, c.name AS company, b.name AS bot, r.action, r.target,
                   r.last_run_at, r.last_error
            FROM routines r JOIN conversations v ON v.id = r.conversation_id
            JOIN companies c ON c.id = v.company_id LEFT JOIN bots b ON b.id = v.bot_id
            WHERE r.active AND r.last_error IS NOT NULL AND {scope.format(col="v.company_id")}
            ORDER BY r.last_run_at DESC NULLS LAST LIMIT 100""",
        params,
    ).fetchall()
    return {"summary": summary, "groups": groups, "ai": ai, "app": app, "routines": routines}
