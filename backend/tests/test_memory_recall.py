from uuid import UUID, uuid4

from app import memory
from tests.test_flow import database, pytestmark  # noqa: F401


def test_asked_to_remember_detects_explicit_requests():
    assert memory.asked_to_remember("Lembra que a loja abre às 9h")
    assert memory.asked_to_remember("anota aí: meu aniversário é em março")
    assert memory.asked_to_remember("Não esquece que o cliente é o Café Aurora")
    assert not memory.asked_to_remember("O cliente do Café Aurora pediu desconto")
    assert not memory.asked_to_remember("Pesquise as notícias de hoje")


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


def test_pending_memory_waits_for_review(database):  # noqa: F811
    with database() as conn:
        user = conn.execute(
            "SELECT id, company_id FROM users WHERE email = 'ana@demo.local'"
        ).fetchone()
        owner = user["company_id"], user["id"]
        text, pending_id, fact = memory.remember(
            conn, *owner, "Teste", "Prefere café sem açúcar", pending=True,
        )
        assert pending_id is not None and "confirmar" in text
        remembered = memory.load(conn, *owner, query="cafe sem acucar")
        assert all(item.text != fact for item in remembered)

        # Duplicado pendente não cria outro cartão nem entra na memória.
        again_text, again_id, _ = memory.remember(
            conn, *owner, "Teste", "Prefere café sem açúcar", pending=True,
        )
        assert again_id is None and "aguardando" in again_text

        reviewed = memory.review(conn, *owner, UUID(pending_id), approve=True)
        assert reviewed is not None and reviewed[0] == "confirmed" and reviewed[1] is None
        assert any(item.text == fact for item in memory.load(conn, *owner, query="cafe"))
        # Já revisado não revisa de novo; outra empresa também não.
        assert memory.review(conn, *owner, UUID(pending_id), approve=True) is None
        assert memory.review(conn, uuid4(), owner[1], UUID(pending_id), approve=False) is None

        _, rejected_id, rejected_fact = memory.remember(
            conn, *owner, "Teste", "Assinar com caneta azul", pending=True,
        )
        assert rejected_id is not None
        reviewed = memory.review(conn, *owner, UUID(rejected_id), approve=False)
        assert reviewed is not None and reviewed[0] == "rejected"
        assert all(item.text != rejected_fact for item in memory.load(conn, *owner))
