from typing import Annotated, get_args
from uuid import UUID, uuid4

import pytest
from fastapi.routing import APIRoute
from pydantic import ConfigDict, TypeAdapter

from app import memory
from app.api import Payload, app
from tests.test_flow import client, database, login, pytestmark  # noqa: F401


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


def owner_of(conn):
    user = conn.execute("SELECT id, company_id FROM users WHERE email = 'ana@demo.local'").fetchone()
    return user["company_id"], user["id"]


def texts(conn, owner):
    return [item.text for item in memory.load(conn, *owner)]


def test_corrected_fact_replaces_the_old_one(database):  # noqa: F811
    with database() as conn:
        owner = owner_of(conn)
        memory.remember(conn, *owner, "Teste", "A loja abre às 9h")
        memory.remember(conn, *owner, "Teste", "O corte custa R$ 50")
        old = next(item for item in memory.load(conn, *owner) if "corte" in item.text)
        text, pending_id, _ = memory.remember(conn, *owner, "Teste", "O corte custa R$ 60", replaces=old)
        assert pending_id is None and "R$ 50" in text and "R$ 60" in text
        assert texts(conn, owner) == ["O corte custa R$ 60", "A loja abre às 9h"]
        # Item que já saiu: o fato novo entra do mesmo jeito, sem apagar outra coisa.
        memory.remember(conn, *owner, "Teste", "A escova custa R$ 40", replaces=old)
        assert len(texts(conn, owner)) == 3
        # O fato certo já existia: só o antigo sai.
        wrong = next(item for item in memory.load(conn, *owner) if "escova" in item.text)
        memory.remember(conn, *owner, "Teste", "a loja abre às 9H", replaces=wrong)
        assert texts(conn, owner) == ["O corte custa R$ 60", "A loja abre às 9h"]


def test_pending_correction_keeps_the_old_fact_until_approved(database):  # noqa: F811
    with database() as conn:
        owner = owner_of(conn)
        memory.remember(conn, *owner, "Teste", "O corte custa R$ 50")
        old = memory.load(conn, *owner)[0]
        refused = memory.remember(conn, *owner, "Teste", "O corte custa R$ 90", pending=True, replaces=old)[1]
        assert texts(conn, owner) == ["O corte custa R$ 50"]
        memory.review(conn, *owner, UUID(refused), approve=False)
        assert texts(conn, owner) == ["O corte custa R$ 50"]
        accepted = memory.remember(conn, *owner, "Teste", "O corte custa R$ 60", pending=True, replaces=old)[1]
        assert memory.review(conn, uuid4(), owner[1], UUID(accepted), approve=True) is None
        memory.review(conn, *owner, UUID(accepted), approve=True)
        assert texts(conn, owner) == ["O corte custa R$ 60"]


def test_correction_never_touches_another_person(database):  # noqa: F811
    with database() as conn:
        owner = owner_of(conn)
        other = conn.execute(
            "SELECT company_id, id FROM users WHERE id <> %s LIMIT 1", (owner[1],)
        ).fetchone()
        theirs = other["company_id"], other["id"]
        memory.remember(conn, *theirs, "Teste", "O corte custa R$ 50")
        old = memory.load(conn, *theirs)[0]
        memory.remember(conn, *owner, "Teste", "O corte custa R$ 60", replaces=old)
        assert "O corte custa R$ 50" in texts(conn, theirs)


@pytest.mark.parametrize("approve, left", [(True, "O corte custa R$ 60"), (False, "O corte custa R$ 50")])
def test_memory_card_buttons_work_from_the_browser(database, approve, left):  # noqa: F811
    with database() as conn:
        owner = owner_of(conn)
        memory.remember(conn, *owner, "Teste", "O corte custa R$ 50")
        old = memory.load(conn, *owner)[0]
        pending = memory.remember(conn, *owner, "Teste", "O corte custa R$ 60", pending=True, replaces=old)[1]
    with client() as browser:
        login(browser)
        answer = browser.post("/api/chat/memory-review", json={"memory_id": pending, "approve": approve})
        assert answer.status_code == 200, answer.text
    with database() as conn:
        assert texts(conn, owner) == [left]


def test_every_request_accepts_ids_as_text():
    """O navegador só manda texto: um UUID estrito recusa o pedido inteiro com 422."""
    def leaves(kind):
        parts = [part for part in get_args(kind) if isinstance(part, type) or get_args(part)]
        return {kind} if not parts else set().union(*map(leaves, parts))

    bodies = {
        param.type_ for route in app.routes if isinstance(route, APIRoute) for param in route.dependant.body_params
        if isinstance(param.type_, type) and issubclass(param.type_, Payload)
    }
    checked = 0
    for body in bodies:
        for name, field in body.model_fields.items():
            if UUID not in leaves(field.annotation):
                continue
            kind = field.annotation
            for extra in field.metadata:
                kind = Annotated[kind, extra]
            value = str(uuid4())
            many = getattr(field.annotation, "__origin__", None) is list
            TypeAdapter(kind, config=ConfigDict(strict=True)).validate_python([value] if many else value)
            checked += 1
    assert checked > 20
