import os
from uuid import uuid4

import pytest
from psycopg import connect, sql

from app.db import connect as app_connect
from app.db import migrate


def test_migrations_go_to_configured_schema(monkeypatch):
    """Com DB_SCHEMA, as tabelas ficam fora do public (no Supabase, fora da API de dados)."""
    admin_url = os.environ["TEST_DATABASE_URL"]
    name = "dot_schema_" + uuid4().hex[:12]
    monkeypatch.setenv("DATABASE_URL", admin_url)
    monkeypatch.setenv("DB_SCHEMA", name)
    try:
        with app_connect() as conn:
            migrate(conn)
            migrate(conn)
            assert conn.execute("SELECT current_schema() AS s").fetchone() == {"s": name}
            conn.execute("SELECT count(*) FROM users")
        with connect(admin_url) as admin:
            tables = admin.execute(
                "SELECT count(*) FROM information_schema.tables WHERE table_schema = %s", (name,)
            ).fetchone()
            assert tables is not None and tables[0] > 10
    finally:
        with connect(admin_url, autocommit=True) as admin:
            admin.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(name)))


def test_invalid_schema_name_is_rejected(monkeypatch):
    monkeypatch.setenv("DB_SCHEMA", "zaizai; DROP TABLE users")
    with pytest.raises(ValueError):
        app_connect(os.environ["TEST_DATABASE_URL"])
