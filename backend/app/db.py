import logging
import os
import re
from pathlib import Path

import psycopg
from psycopg import sql
from psycopg.pq import TransactionStatus
from psycopg.rows import DictRow, dict_row

Connection = psycopg.Connection[DictRow]
logger = logging.getLogger(__name__)


def schema() -> str | None:
    """Schema próprio do app em um banco compartilhado (ex.: `zaizai` no Supabase).

    Fora do `public`, as tabelas não ficam expostas pela API de dados do Supabase.
    """
    name = os.getenv("DB_SCHEMA", "").strip()
    if not name:
        return None
    if not re.fullmatch(r"[a-z_][a-z0-9_]{0,62}", name):
        raise ValueError("DB_SCHEMA deve ter só letras minúsculas, números e _.")
    return name


def connect(database_url: str | None = None) -> Connection:
    url = database_url or os.environ.get("DATABASE_URL") or ""
    conn = psycopg.connect(url, row_factory=dict_row)
    name = schema()
    if name:
        # SET (e não o parâmetro `options` da URL) funciona também pelo pooler do Supabase.
        conn.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(name)))
        conn.commit()
    return conn


def close_leftover_transaction(conn: Connection, where: str) -> None:
    """Rede de segurança do loop: nenhuma volta pode terminar com transação implícita
    aberta, senão os `conn.transaction()` seguintes viram savepoints e as travas
    ficam presas para sempre."""
    if conn.info.transaction_status == TransactionStatus.INTRANS:
        logger.warning("%s: transação implícita aberta no fim da volta; commitando.", where)
        conn.commit()


def migrate(conn: Connection) -> None:
    migrations = Path(__file__).with_name("migrations")
    with conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(814061220)")
        name = schema()
        if name:
            conn.execute(sql.SQL("CREATE SCHEMA IF NOT EXISTS {}").format(sql.Identifier(name)))
        conn.execute("CREATE TABLE IF NOT EXISTS schema_migrations (version text PRIMARY KEY)")
        for migration in sorted(migrations.glob("*.sql")):
            if conn.execute(
                "SELECT 1 FROM schema_migrations WHERE version = %s", (migration.name,)
            ).fetchone():
                continue
            conn.execute(migration.read_text(), prepare=False)
            conn.execute("INSERT INTO schema_migrations VALUES (%s)", (migration.name,))
