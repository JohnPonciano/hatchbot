"""Painel do dono da plataforma (super admin): todas as empresas e todos os usuários.

Quem é super admin fica em users.platform_admin. Para promover alguém:

    python -m app.platform promote pessoa@empresa.com
"""

import sys
import time
from typing import Any
from uuid import UUID

from .credits import PACK_DAYS
from .db import Connection, connect


class PlatformError(Exception):
    def __init__(self, status: int, detail: str) -> None:
        super().__init__(detail)
        self.status = status
        self.detail = detail


def audit(
    conn: Connection, actor_id: UUID, company_id: UUID | None, action: str, subject: str
) -> None:
    from .initiator import current

    kind, ident = current()
    conn.execute(
        """INSERT INTO platform_audit (actor_id, company_id, action, subject,
               initiator_kind, initiator_id)
           VALUES (%s, %s, %s, %s, %s, %s)""",
        (actor_id, company_id, action, subject[:300], kind, ident),
    )


def get_setting(conn: Connection, key: str) -> str | None:
    row = conn.execute(
        "SELECT value FROM platform_settings WHERE key = %s", (key,)
    ).fetchone()
    return row["value"] if row else None


def set_setting(conn: Connection, key: str, value: str | None, actor_id: UUID) -> None:
    """Grava (ou limpa, com None) uma configuração global; a mudança fica no registro."""
    if value is None:
        conn.execute("DELETE FROM platform_settings WHERE key = %s", (key,))
        subject = "(ambiente)"
    else:
        conn.execute(
            """INSERT INTO platform_settings (key, value, updated_by)
               VALUES (%s, %s, %s)
               ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value,
                   updated_by = EXCLUDED.updated_by, updated_at = clock_timestamp()""",
            (key, value, actor_id),
        )
        subject = value
    _setting_cache[_cache_key(key)] = (value, time.monotonic() + 30)
    audit(conn, actor_id, None, f"settings.{key}", subject)


# Leitura sem conexão (provedor/voz/imagem): cache curto por processo; o PUT atualiza na hora
# e os outros processos (worker) veem em até 30 s. Falha de banco não derruba a chamada.
# A chave inclui DATABASE_URL/DB_SCHEMA para não vazar entre bancos no mesmo processo (testes).
_setting_cache: dict[tuple[str, str, str], tuple[str | None, float]] = {}


def _cache_key(key: str) -> tuple[str, str, str]:
    import os

    return (os.getenv("DATABASE_URL", ""), os.getenv("DB_SCHEMA", ""), key)


def bool_setting(key: str, env_name: str, default: bool = False) -> bool:
    """Painel > ambiente > padrão, para chaves ligadas/desligadas."""
    import os

    stored = get_setting_cached(key)
    if stored is not None:
        return stored == "1"
    raw = os.getenv(env_name, "").strip().lower()
    return raw in {"1", "true", "on"} if raw else default


def int_setting(key: str, env_name: str, default: int, low: int, high: int) -> int:
    """Inteiro limitado: painel > ambiente > padrão."""
    import os

    raw = get_setting_cached(key) or os.getenv(env_name, "").strip()
    try:
        return min(high, max(low, int(raw))) if raw else default
    except ValueError:
        return default


def float_setting(key: str, env_name: str, default: float, low: float, high: float) -> float:
    """Decimal limitado: painel > ambiente > padrão."""
    import os

    raw = get_setting_cached(key) or os.getenv(env_name, "").strip()
    try:
        return min(high, max(low, float(raw))) if raw else default
    except ValueError:
        return default


def text_setting(key: str, env_name: str, default: str = "") -> str:
    """Texto livre: painel > ambiente > padrão."""
    import os

    return get_setting_cached(key) or os.getenv(env_name, "").strip() or default


def get_setting_cached(key: str) -> str | None:
    now = time.monotonic()
    cache_key = _cache_key(key)
    hit = _setting_cache.get(cache_key)
    if hit is not None and hit[1] > now:
        return hit[0]
    import os

    if not (os.getenv("DATABASE_URL") or os.getenv("PGHOST") or os.getenv("PGDATABASE")):
        return hit[0] if hit is not None else None
    try:
        with connect() as conn:
            value = get_setting(conn, key)
    except Exception:  # noqa: BLE001 - banco fora do ar cai para o ambiente, não para a chamada
        value = hit[0] if hit is not None else None
        _setting_cache[cache_key] = (value, now + 5)
        return value
    _setting_cache[cache_key] = (value, now + 30)
    return value


MONTH_START = "date_trunc('month', now() AT TIME ZONE %(tz)s) AT TIME ZONE %(tz)s"


def overview(conn: Connection, timezone: str) -> dict[str, Any]:
    params = {"tz": timezone}
    totals = conn.execute(
        f"""SELECT
               (SELECT count(*) FROM companies) AS companies,
               (SELECT count(*) FROM companies WHERE suspended_at IS NOT NULL) AS suspended,
               (SELECT count(*) FROM users WHERE disabled_at IS NULL AND NOT is_space) AS users,
               (SELECT count(*) FROM bots) AS bots,
               (SELECT coalesce(sum(credits), 0)::float FROM credit_ledger
                WHERE source = 'pool' AND created_at >= {MONTH_START}) AS credits_month,
               (SELECT coalesce(sum(price_cents), 0) FROM credit_packs
                WHERE paid_at >= {MONTH_START} AND sku <> 'grant') AS packs_revenue_cents,
               (SELECT count(*) FROM credit_packs WHERE paid_at IS NULL AND cancelled_at IS NULL
                AND created_at > now() - interval '7 days') AS packs_pending,
               (SELECT count(*) FROM signup_requests WHERE status = 'pending') AS signups_pending""",
        params,
    ).fetchone()
    companies = conn.execute(
        f"""SELECT c.id, c.name, c.is_demo, c.created_at, c.suspended_at, c.monthly_credits,
                  c.allow_external_ai, c.plan, c.own_key, c.plan_status, c.trial_ends_at, c.extra_bots, c.extra_seats, c.extra_machines,
                  (SELECT count(*) FROM users u
                   WHERE u.company_id = c.id AND u.disabled_at IS NULL AND NOT u.is_space) AS users,
                  (SELECT count(*) FROM bots b WHERE b.company_id = c.id) AS bots,
                  (SELECT coalesce(sum(l.credits), 0)::float FROM credit_ledger l
                   WHERE l.company_id = c.id AND l.source = 'pool'
                       AND l.created_at >= {MONTH_START}) AS credits_used,
                  (SELECT coalesce(sum(p.credits - p.used), 0)::float FROM credit_packs p
                   WHERE p.company_id = c.id AND p.paid_at IS NOT NULL
                       AND p.expires_at > now()) AS packs_left,
                  (SELECT max(m.created_at) FROM messages m
                   JOIN conversations v ON v.id = m.conversation_id
                   WHERE v.company_id = c.id) AS last_activity
           FROM companies c
           ORDER BY c.suspended_at IS NOT NULL, last_activity DESC NULLS LAST, c.name
           LIMIT 500""",
        params,
    ).fetchall()
    return {"totals": totals, "companies": companies}


def users(conn: Connection, query: str) -> list[dict[str, Any]]:
    pattern = "%" + query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    return conn.execute(
        """SELECT u.id, u.name, u.email, u.role, u.platform_admin, u.disabled_at,
                  u.created_at, u.last_seen_at,
                  c.id AS company_id, c.name AS company, c.suspended_at, c.is_demo,
                  (SELECT max(s.expires_at) FROM sessions s WHERE s.user_id = u.id) AS session_until
           FROM users u JOIN companies c ON c.id = u.company_id
           WHERE NOT u.is_space AND (%s = '' OR u.email ILIKE %s OR u.name ILIKE %s OR c.name ILIKE %s)
           ORDER BY u.platform_admin DESC, c.name, u.name
           LIMIT 200""",
        (query, pattern, pattern, pattern),
    ).fetchall()


def company_name(conn: Connection, company_id: UUID) -> str:
    row = conn.execute("SELECT name FROM companies WHERE id = %s", (company_id,)).fetchone()
    if row is None:
        raise PlatformError(404, "Empresa não encontrada.")
    return row["name"]


def update_company(
    conn: Connection,
    actor_id: UUID,
    company_id: UUID,
    monthly_credits: int | None,
    suspended: bool | None,
    plan: str | None = None,
    extra_bots: int | None = None,
    extra_seats: int | None = None,
    extra_machines: int | None = None,
) -> None:
    with conn.transaction():
        name = company_name(conn, company_id)
        if suspended is not None:
            actor = conn.execute(
                "SELECT company_id FROM users WHERE id = %s", (actor_id,)
            ).fetchone()
            if suspended and actor and actor["company_id"] == company_id:
                raise PlatformError(409, "Você não pode suspender a sua própria empresa.")
            conn.execute(
                """UPDATE companies SET suspended_at = CASE WHEN %s
                       THEN coalesce(suspended_at, clock_timestamp()) END WHERE id = %s""",
                (suspended, company_id),
            )
            if suspended:
                conn.execute(
                    """DELETE FROM sessions WHERE user_id IN
                       (SELECT id FROM users WHERE company_id = %s)""",
                    (company_id,),
                )
            audit(
                conn,
                actor_id,
                company_id,
                "company.suspended" if suspended else "company.reactivated",
                name,
            )
        if monthly_credits is not None:
            conn.execute(
                "UPDATE companies SET monthly_credits = %s WHERE id = %s",
                (monthly_credits, company_id),
            )
            audit(
                conn,
                actor_id,
                company_id,
                "company.plan",
                f"{name}: {monthly_credits} créditos por mês",
            )
        if plan is not None or extra_bots is not None or extra_seats is not None \
                or extra_machines is not None:
            from .enterprise import PLANS

            current = conn.execute(
                "SELECT plan, extra_bots, extra_seats, extra_machines FROM companies WHERE id = %s",
                (company_id,),
            ).fetchone()
            chosen = plan or (current["plan"] if current else "essencial")
            if plan is not None and plan not in PLANS:
                raise PlatformError(422, "Plano desconhecido.")
            conn.execute(
                """UPDATE companies SET plan = %s,
                       extra_bots = COALESCE(%s, extra_bots),
                       extra_seats = COALESCE(%s, extra_seats),
                       extra_machines = COALESCE(%s, extra_machines),
                       monthly_credits = CASE WHEN %s::text IS NULL OR own_key AND plan = %s
                           THEN monthly_credits ELSE %s END,
                       -- Só os extras mudaram: a empresa segue com a chave dela, sem créditos.
                       own_key = own_key AND plan = %s
                   WHERE id = %s""",
                (
                    chosen, extra_bots, extra_seats, extra_machines,
                    plan, chosen, PLANS[plan]["monthly_credits"] if plan else None, chosen, company_id,
                ),
            )
            audit(
                conn,
                actor_id,
                company_id,
                "company.plan_changed",
                f"{name}: plano {chosen}"
                + (f", +{extra_bots} bots" if extra_bots else "")
                + (f", +{extra_seats} assentos" if extra_seats else "")
                + (f", +{extra_machines} máquinas" if extra_machines else ""),
            )


def grant_credits(
    conn: Connection, actor_id: UUID, company_id: UUID, credits: int, note: str
) -> dict[str, Any]:
    with conn.transaction():
        name = company_name(conn, company_id)
        row = conn.execute(
            """INSERT INTO credit_packs (company_id, sku, credits, price_cents, paid_at,
                   expires_at, note)
               VALUES (%s, 'grant', %s, 0, clock_timestamp(),
                   clock_timestamp() + %s * interval '1 day', %s)
               RETURNING id, credits, expires_at""",
            (company_id, credits, PACK_DAYS, note or None),
        ).fetchone()
        assert row is not None
        audit(
            conn,
            actor_id,
            company_id,
            "credits.grant",
            f"{name}: +{credits} créditos" + (f" ({note})" if note else ""),
        )
        return row


def update_user(
    conn: Connection,
    actor_id: UUID,
    user_id: UUID,
    enabled: bool | None,
    role: str | None,
    platform_admin: bool | None,
) -> None:
    with conn.transaction():
        target = conn.execute(
            "SELECT email, company_id FROM users WHERE id = %s AND NOT is_space FOR UPDATE", (user_id,)
        ).fetchone()
        if target is None:
            raise PlatformError(404, "Usuário não encontrado.")
        if user_id == actor_id and (enabled is False or platform_admin is False):
            raise PlatformError(409, "Peça a outro super admin para mudar o seu acesso.")
        company_id, email = target["company_id"], target["email"]
        if enabled is not None:
            conn.execute(
                """UPDATE users SET disabled_at = CASE WHEN %s THEN NULL
                       ELSE coalesce(disabled_at, clock_timestamp()) END WHERE id = %s""",
                (enabled, user_id),
            )
            if not enabled:
                conn.execute("DELETE FROM sessions WHERE user_id = %s", (user_id,))
            audit(conn, actor_id, company_id, "user.enabled" if enabled else "user.disabled", email)
        if role is not None:
            if role == "member":
                admins = conn.execute(
                    """SELECT count(*) AS n FROM users WHERE company_id = %s AND role = 'admin'
                           AND disabled_at IS NULL AND id <> %s""",
                    (company_id, user_id),
                ).fetchone()
                if admins is None or admins["n"] == 0:
                    raise PlatformError(409, "A empresa precisa de pelo menos um admin.")
            conn.execute("UPDATE users SET role = %s WHERE id = %s", (role, user_id))
            audit(conn, actor_id, company_id, "user.role", f"{email}: {role}")
        if platform_admin is not None:
            conn.execute(
                "UPDATE users SET platform_admin = %s WHERE id = %s", (platform_admin, user_id)
            )
            audit(
                conn,
                actor_id,
                company_id,
                "user.platform_admin" if platform_admin else "user.platform_member",
                email,
            )


def history(conn: Connection) -> list[dict[str, Any]]:
    return conn.execute(
        """SELECT a.id, a.action, a.subject, a.created_at, u.name AS actor, c.name AS company
           FROM platform_audit a JOIN users u ON u.id = a.actor_id
           LEFT JOIN companies c ON c.id = a.company_id
           ORDER BY a.id DESC LIMIT 100"""
    ).fetchall()


def promote(conn: Connection, email: str) -> bool:
    with conn.transaction():
        row = conn.execute(
            "UPDATE users SET platform_admin = true WHERE email = %s RETURNING id",
            (email.strip().lower(),),
        ).fetchone()
    return row is not None


def main(argv: list[str]) -> int:
    if len(argv) != 2 or argv[0] not in {"promote", "demote"}:
        print("Uso: python -m app.platform promote|demote pessoa@empresa.com")
        return 2
    with connect() as conn:
        if argv[0] == "promote":
            ok = promote(conn, argv[1])
        else:
            with conn.transaction():
                ok = (
                    conn.execute(
                        "UPDATE users SET platform_admin = false WHERE email = %s RETURNING id",
                        (argv[1].strip().lower(),),
                    ).fetchone()
                    is not None
                )
    print(("Pronto: " if ok else "Usuário não encontrado: ") + argv[1])
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
