"""Período de teste e modo leitura.

Empresa que se cadastra ou é aprovada começa em teste. Quando ele acaba, nada é apagado: as pessoas
entram, leem e baixam o que é delas, e os bots param até a Plataforma liberar o plano.
"""

import os
import re
from datetime import datetime
from typing import TYPE_CHECKING, Any
from uuid import UUID

from fastapi import HTTPException, Request
from psycopg.types.json import Jsonb

from .db import Connection

if TYPE_CHECKING:
    from .api import User

CLOSED = "O período de teste acabou. Suas conversas continuam aqui; para os bots voltarem, ative o plano."
READS = frozenset({"GET", "HEAD", "OPTIONS"})
# Mesmo em modo leitura: escolher o plano para voltar, a conta da pessoa, o acesso da equipe e marcar como lido. Apagar e
# cancelar também valem, por DELETE ou por POST, porque ninguém fica preso a um dado ou a uma conta conectada.
ALWAYS = re.compile(
    r"/api/(logout|me/.+|chat/read|notifications/[^/]+/read|spaces/open|push/.+|workspace/(members|invitations)/.+"
    r"|plans/orders|platform/.+|impersonation/end|company-access/end|bots/[^/]+/browser/reset"
    r"|.+/(delete|unpublish|cancel|clear))$")


def days() -> int:
    """Duração do teste. 0 desliga: a empresa já nasce ativa."""
    raw = os.getenv("TRIAL_DAYS", "").strip()
    return min(int(raw), 365) if raw.isdigit() else 14


def guard(user: "User", request: Request) -> None:
    # O super admin dentro da empresa continua podendo ajudar.
    if not user.closed or user.company_access or request.method in READS or request.method == "DELETE":
        return
    if not ALWAYS.match(request.url.path):
        raise HTTPException(402, CLOSED)


def emit(conn: Connection, company_id: UUID, kind: str, **payload: Any) -> None:
    conn.execute("INSERT INTO product_events (company_id, type, payload) VALUES (%s, %s, %s)",
                 (company_id, kind, Jsonb(payload)))


def start(conn: Connection, company_id: UUID) -> None:
    if not (length := days()):
        return
    conn.execute(
        """UPDATE companies SET plan_status = 'trial', trial_ends_at = clock_timestamp() + %s * interval '1 day'
           WHERE id = %s""", (length, company_id))
    emit(conn, company_id, "trial_started", days=length)


def change(conn: Connection, company_id: UUID, status: str, ends_at: datetime | None, link: str) -> str:
    """A Plataforma muda a situação da empresa. Devolve o nome dela, para o registro."""
    before = conn.execute(
        "SELECT name, plan_status, trial_ends_at FROM companies WHERE id = %s FOR UPDATE", (company_id,)).fetchone()
    if before is None:
        raise HTTPException(404, "Empresa não encontrada.")
    # Guarda quando o teste acabou mesmo depois de ativar: é o que mede a conversão.
    ends_at = ends_at if status == "trial" else before["trial_ends_at"]
    if status == "trial" and ends_at is None:
        raise HTTPException(422, "Diga até quando vai o teste.")
    conn.execute("UPDATE companies SET plan_status = %s, trial_ends_at = %s, payment_link = %s WHERE id = %s",
                 (status, ends_at, link, company_id))
    seen = {row["type"] for row in conn.execute(
        "SELECT type FROM product_events WHERE company_id = %s AND type IN ('trial_started', 'trial_converted')",
        (company_id,)).fetchall()}
    if status == "trial" and "trial_started" not in seen:
        emit(conn, company_id, "trial_started")
    if status == "active" and "trial_started" in seen and "trial_converted" not in seen:
        emit(conn, company_id, "trial_converted")
    return before["name"]
