import os
import re
from pathlib import Path

import psycopg
from psycopg import sql
from psycopg.rows import DictRow, dict_row

Connection = psycopg.Connection[DictRow]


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
