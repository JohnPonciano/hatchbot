import secrets
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, StringConstraints

from .auth import demo_mode, hash_password, token_hash
from .db import Connection

Role = Literal["admin", "member"]
Email = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        to_lower=True,
        max_length=254,
        pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$",
    ),
]


class EnterpriseInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class InviteInput(EnterpriseInput):
    email: Email
    role: Role = "member"


class InviteToken(EnterpriseInput):
    token: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{43}$")]


class InviteAcceptance(InviteToken):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
    password: Annotated[str, StringConstraints(min_length=12, max_length=256)]


class AccessInput(EnterpriseInput):
    enabled: bool


class PolicyInput(EnterpriseInput):
    allow_external_ai: bool


class InvitePreview(BaseModel):
    company: str
    email: str
    role: Role
    expires_at: datetime


class NewInvite(BaseModel):
    token: str
    expires_at: datetime
    emailed: bool = False


class WorkspaceError(Exception):
    def __init__(self, status_code: int, detail: str):
        super().__init__(detail)
        self.status_code = status_code


def audit(
    conn: Connection, company_id: UUID, actor_id: UUID | None, action: str, subject: str
) -> None:
    from .initiator import current

    kind, ident = current()
    conn.execute(
        """INSERT INTO workspace_audit (company_id, actor_id, action, subject,
               initiator_kind, initiator_id)
           VALUES (%s, %s, %s, %s, %s, %s)""",
        (company_id, actor_id, action, subject, kind, ident),
    )


PlanId = Literal["personal", "starter", "equipe", "essencial", "profissional", "escala"]
PLANS = {
    # Os três à venda têm os mesmos limites de xunseen.com (planos.js). Mudou lá, mude aqui.
    "personal": {
        "label": "Personal", "monthly_credits": 1_000, "bots": 3, "users": 1, "machines": 1,
    },
    "starter": {
        "label": "Starter", "monthly_credits": 3_000, "bots": 3, "users": 2, "machines": 1,
    },
    "equipe": {
        "label": "Equipe", "monthly_credits": 10_000, "bots": 3, "users": 10, "machines": 1,
    },
    # Combinados antes da página de vendas. Só a Plataforma coloca uma empresa neles.
    "essencial": {
        "label": "Essencial", "monthly_credits": 2_000, "bots": 10, "users": 5, "machines": 2,
    },
    "profissional": {
        "label": "Profissional", "monthly_credits": 20_000, "bots": 50, "users": 25, "machines": 5,
    },
    "escala": {
        "label": "Escala", "monthly_credits": 200_000, "bots": 500, "users": 0, "machines": 15,
    },
}
TRIAL_PLAN = "profissional"


def base_plan(row: dict) -> dict:
    """O plano da empresa sem extras: um dos fixos ou o sob medida. users=0 é sem teto."""
    if row.get("plan") == "custom":
        terms = row["custom_plan"]
        return {key: terms[key] or 0 for key in ("label", "monthly_credits", "bots", "users", "machines")}
    return PLANS.get(str(row.get("plan") or "essencial"), PLANS["essencial"])


def plan_limits(row: dict) -> dict:
    """Limites efetivos da empresa: plano + extras liberados. users=0 no plano = sem teto (None)."""
    base = base_plan(row)
    # Plano sob medida vale também no teste: foi combinado com esta empresa.
    if row.get("plan_status") == "trial" and row.get("plan") != "custom":
        # O teste mostra o plano maior, mas a franquia de créditos continua a da empresa.
        base = {**PLANS[TRIAL_PLAN], "label": f"{PLANS[TRIAL_PLAN]['label']} (teste)",
                "monthly_credits": int(row.get("monthly_credits") or 0)}
    users = base["users"]
    return {
        "plan": str(row.get("plan") or "essencial"),
        "label": base["label"],
        "monthly_credits": base["monthly_credits"],
        "bots": base["bots"] + int(row.get("extra_bots") or 0),
        "users": None if users == 0 else users + int(row.get("extra_seats") or 0),
        "machines": base["machines"] + int(row.get("extra_machines") or 0),
        "extra_bots": int(row.get("extra_bots") or 0),
        "extra_seats": int(row.get("extra_seats") or 0),
        "extra_machines": int(row.get("extra_machines") or 0),
    }


def company_limits(conn: Connection, company_id: UUID) -> dict:
    row = conn.execute(
        """SELECT plan, custom_plan, own_key, plan_status, extra_bots, extra_seats, extra_machines, monthly_credits
           FROM companies WHERE id = %s""",
        (company_id,),
    ).fetchone()
    limits = plan_limits(dict(row) if row else {})
    if row:
        limits["monthly_credits"] = int(row["monthly_credits"])
        if row["own_key"] and row["plan_status"] != "trial":
            limits["label"] += " com chave própria"
    return limits


def assert_seat_available(conn: Connection, company_id: UUID) -> None:
    limits = company_limits(conn, company_id)
    if limits["users"] is None:
        return
    active = conn.execute(
        "SELECT count(*) AS n FROM users WHERE company_id = %s AND disabled_at IS NULL AND NOT is_space",
        (company_id,),
    ).fetchone()["n"]
    if active >= limits["users"]:
        raise WorkspaceError(
            403,
            f"Limite de {limits['users']} usuários do plano {limits['label']} atingido. "
            "Peça assentos extras ao administrador da plataforma.",
        )


def create_workspace(conn: Connection, name: str) -> UUID:
    # Empresa nova já nasce usando a IA do servidor (sem chave própria, usa o provedor da
    # plataforma em vez do mock); desligar é escolha explícita nas configurações.
    row = conn.execute(
        """INSERT INTO companies (id, name, allow_external_ai)
           VALUES (gen_random_uuid(), %s, true) RETURNING id""",
        (name,),
    ).fetchone()
    assert row is not None
    return row["id"]


def lock_workspace_admin(conn: Connection, company_id: UUID, actor_id: UUID) -> None:
    conn.execute("SELECT 1 FROM companies WHERE id = %s FOR UPDATE", (company_id,))
    row = conn.execute(
        """SELECT 1 FROM users WHERE company_id = %s AND id = %s
           AND role = 'admin' AND disabled_at IS NULL""",
        (company_id, actor_id),
    ).fetchone()
    if row is None:
        raise WorkspaceError(403, "Esta ação exige acesso de administrador.")


def issue_invite(
    conn: Connection, company_id: UUID, actor_id: UUID | None, payload: InviteInput
) -> NewInvite:
    member = conn.execute(
        "SELECT 1 FROM users WHERE company_id = %s AND lower(email) = %s",
        (company_id, payload.email),
    ).fetchone()
    if member:
        raise WorkspaceError(409, "Este e-mail já é membro do workspace.")
    assert_seat_available(conn, company_id)
    conn.execute(
        """UPDATE workspace_invites SET revoked_at = clock_timestamp()
           WHERE company_id = %s AND email = %s AND accepted_at IS NULL
             AND revoked_at IS NULL AND expires_at > clock_timestamp()""",
        (company_id, payload.email),
    )
    token = secrets.token_urlsafe(32)
    row = conn.execute(
        """INSERT INTO workspace_invites (company_id, email, role, token_hash, expires_at)
           VALUES (%s, %s, %s, %s, clock_timestamp() + interval '72 hours')
           RETURNING expires_at""",
        (company_id, payload.email, payload.role, token_hash(token)),
    ).fetchone()
    assert row is not None
    audit(conn, company_id, actor_id, "invite_created", payload.email)
    return NewInvite(token=token, expires_at=row["expires_at"])


def find_invite(conn: Connection, token: str, *, lock: bool = False) -> dict:
    query = """SELECT i.id, i.company_id, i.email, i.role, i.expires_at, c.name AS company
               FROM workspace_invites i JOIN companies c ON c.id = i.company_id
               WHERE i.token_hash = %s AND i.accepted_at IS NULL AND i.revoked_at IS NULL
                 AND i.expires_at > clock_timestamp() AND (NOT c.is_demo OR %s)"""
    row = conn.execute(
        query + (" FOR UPDATE OF i" if lock else ""), (token_hash(token), demo_mode())
    ).fetchone()
    if row is None:
        raise WorkspaceError(404, "Este convite expirou, foi cancelado ou já foi usado.")
    return row


def accept_invite(conn: Connection, payload: InviteAcceptance) -> tuple[str, UUID]:
    password_hash = hash_password(payload.password)
    with conn.transaction():
        initial = find_invite(conn, payload.token)
        conn.execute("SELECT 1 FROM companies WHERE id = %s FOR UPDATE", (initial["company_id"],))
        invite = find_invite(conn, payload.token, lock=True)
        # O mesmo e-mail pode ter conta em mais de uma empresa: o login pede a escolha.
        # A unicidade (empresa, e-mail) continua valendo dentro de cada empresa.
        assert_seat_available(conn, invite["company_id"])
        row = conn.execute(
            """INSERT INTO users (id, company_id, email, name, password_hash, role)
               VALUES (gen_random_uuid(), %s, %s, %s, %s, %s) ON CONFLICT DO NOTHING
               RETURNING id""",
            (invite["company_id"], invite["email"], payload.name, password_hash, invite["role"]),
        ).fetchone()
        if row is None:
            raise WorkspaceError(409, "Este convite não pôde ser aceito. Fale com o administrador.")
        conn.execute(
            "UPDATE workspace_invites SET accepted_at = clock_timestamp() WHERE id = %s",
            (invite["id"],),
        )
        audit(conn, invite["company_id"], row["id"], "invite_accepted", invite["email"])
        return invite["email"], invite["company_id"]


def revoke_invite(conn: Connection, company_id: UUID, actor_id: UUID, invite_id: UUID) -> None:
    with conn.transaction():
        lock_workspace_admin(conn, company_id, actor_id)
        row = conn.execute(
            """UPDATE workspace_invites SET revoked_at = clock_timestamp()
               WHERE id = %s AND company_id = %s AND accepted_at IS NULL
                 AND revoked_at IS NULL AND expires_at > clock_timestamp()
               RETURNING email""",
            (invite_id, company_id),
        ).fetchone()
        if row is None:
            raise WorkspaceError(404, "Convite pendente não encontrado.")
        audit(conn, company_id, actor_id, "invite_revoked", row["email"])


def change_access(
    conn: Connection, company_id: UUID, actor_id: UUID, user_id: UUID, enabled: bool
) -> None:
    with conn.transaction():
        lock_workspace_admin(conn, company_id, actor_id)
        if actor_id == user_id:
            raise WorkspaceError(409, "Peça a outro administrador para alterar seu acesso.")
        target = conn.execute(
            "SELECT email, disabled_at FROM users WHERE id = %s AND company_id = %s AND NOT is_space",
            (user_id, company_id),
        ).fetchone()
        if not target:
            raise WorkspaceError(404, "Membro não encontrado.")
        if enabled == (target["disabled_at"] is None):
            return
        conn.execute(
            """UPDATE users SET disabled_at = CASE WHEN %s THEN NULL ELSE clock_timestamp() END
               WHERE id = %s AND company_id = %s""",
            (enabled, user_id, company_id),
        )
        if not enabled:
            conn.execute("DELETE FROM sessions WHERE user_id = %s", (user_id,))
            conn.execute(
                "UPDATE tasks SET status = 'cancelled' WHERE company_id = %s AND user_id = %s AND status = 'pending'",
                (company_id, user_id),
            )
            conn.execute(
                """UPDATE routines r SET active = false FROM conversations c
                   WHERE r.conversation_id = c.id AND c.company_id = %s AND c.user_id = %s AND r.active""",
                (company_id, user_id),
            )
        audit(
            conn,
            company_id,
            actor_id,
            "member_enabled" if enabled else "member_disabled",
            target["email"],
        )


def workspace_overview(conn: Connection, company_id: UUID) -> dict:
    company = conn.execute(
        """SELECT name, allow_external_ai, plan, custom_plan, plan_status, extra_bots, extra_seats, extra_machines,
                  monthly_credits
           FROM companies WHERE id = %s""",
        (company_id,),
    ).fetchone()
    assert company is not None
    members = conn.execute(
        """SELECT id, name, email, role, disabled_at IS NULL AS enabled
           FROM users WHERE company_id = %s AND NOT is_space ORDER BY lower(name), id""",
        (company_id,),
    ).fetchall()
    invitations = conn.execute(
        """SELECT id, email, role, expires_at,
               CASE WHEN accepted_at IS NOT NULL THEN 'accepted'
                    WHEN revoked_at IS NOT NULL THEN 'revoked'
                    WHEN expires_at <= clock_timestamp() THEN 'expired'
                    ELSE 'pending' END AS status
           FROM workspace_invites WHERE company_id = %s ORDER BY created_at DESC, id DESC LIMIT 50""",
        (company_id,),
    ).fetchall()
    history = conn.execute(
        """SELECT a.id, a.action, a.subject, u.email AS actor, a.created_at
           FROM workspace_audit a LEFT JOIN users u ON u.company_id = a.company_id AND u.id = a.actor_id
           WHERE a.company_id = %s ORDER BY a.id DESC LIMIT 50""",
        (company_id,),
    ).fetchall()
    bots_count = conn.execute(
        "SELECT count(*) AS n FROM bots WHERE company_id = %s", (company_id,),
    ).fetchone()["n"]
    limits = plan_limits(dict(company))
    return {
        **{key: value for key, value in company.items() if key != "custom_plan"},
        "plan_limits": limits,
        "usage": {
            "users": sum(1 for member in members if member["enabled"]),
            "bots": int(bots_count),
        },
        "members": members, "invitations": invitations, "audit": history,
    }


def change_ai_policy(conn: Connection, company_id: UUID, actor_id: UUID, allowed: bool) -> None:
    with conn.transaction():
        lock_workspace_admin(conn, company_id, actor_id)
        row = conn.execute(
            """UPDATE companies SET allow_external_ai = %s
               WHERE id = %s AND allow_external_ai IS DISTINCT FROM %s RETURNING name""",
            (allowed, company_id, allowed),
        ).fetchone()
        if row:
            audit(
                conn,
                company_id,
                actor_id,
                "external_ai_enabled" if allowed else "external_ai_disabled",
                row["name"],
            )
