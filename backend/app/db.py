import os
from pathlib import Path

import psycopg
from psycopg.rows import DictRow, dict_row

Connection = psycopg.Connection[DictRow]


def connect(database_url: str | None = None) -> Connection:
    url = database_url or os.environ.get("DATABASE_URL") or ""
    return psycopg.connect(url, row_factory=dict_row)


def migrate(conn: Connection) -> None:
    migrations = Path(__file__).with_name("migrations")
    with conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(814061220)")
        conn.execute("CREATE TABLE IF NOT EXISTS schema_migrations (version text PRIMARY KEY)")
        for migration in sorted(migrations.glob("*.sql")):
            if conn.execute(
                "SELECT 1 FROM schema_migrations WHERE version = %s", (migration.name,)
            ).fetchone():
                continue
            conn.execute(migration.read_text(), prepare=False)
            conn.execute("INSERT INTO schema_migrations VALUES (%s)", (migration.name,))
