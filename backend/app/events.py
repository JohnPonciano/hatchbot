"""Eventos do produto: o que aconteceu, nunca o que foi escrito.

Rascunhos e alertas são registrados por gatilho no banco (migração 077), porque são criados e
decididos em vários lugares. Aqui ficam os que têm um lugar só.
"""

from typing import Any
from uuid import UUID

from psycopg.types.json import Jsonb

from .db import Connection


def emit(conn: Connection, company_id: UUID, user_id: UUID, kind: str, bot_id: UUID | None = None,
         **payload: Any) -> None:
    conn.execute(
        "INSERT INTO product_events (company_id, user_id, bot_id, type, payload) VALUES (%s, %s, %s, %s, %s)",
        (company_id, user_id, bot_id, kind, Jsonb(payload)),
    )
