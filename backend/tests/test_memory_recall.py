from uuid import uuid4

from app import memory
from tests.test_flow import database, pytestmark  # noqa: F401


def test_recall_preserves_numbers_scope_and_context_budget(database):  # noqa: F811
    with database() as conn:
        user = conn.execute(
            "SELECT id, company_id FROM users WHERE email = 'ana@demo.local'"
        ).fetchone()
        owner = user["company_id"], user["id"]
        conn.execute(
            """INSERT INTO bot_memories (company_id, user_id, saved_by, content, created_at)
               SELECT %s, %s, 'Teste',
                   CASE WHEN i = 60 THEN 'Orçamento do Café Aurora'
                        WHEN i = 40 THEN 'Aurora recente'
                        WHEN i > 40 THEN 'Aurora antiga ' || i
                        ELSE 'Nota ' || i END,
                   now() - i * interval '1 minute' FROM generate_series(1,60) AS i""",
            owner,
        )
        recent = memory.load(conn, *owner)
        assert recent == memory.load(conn, *owner, query="O que você lembra sobre mim?")
        query = "Qual o orcamento do cafe AURORA?"
        result = memory.load(conn, *owner, query=query)
        assert [m.n for m in result] == [*range(1, 33), *range(40, 47), 60]
        assert result[32].id == recent[-1].id
        assert memory.load(conn, uuid4(), owner[1], query=query) == []
        assert memory.load(conn, owner[0], uuid4(), query=query) == []
        memory.forget(conn, *owner, result[-1])
        assert all(m.id != result[-1].id for m in memory.load(conn, *owner, query=query))
