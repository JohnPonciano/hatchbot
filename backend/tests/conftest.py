from functools import wraps

import pytest
from psycopg import Connection
from psycopg.pq import TransactionStatus

from tests.test_flow import database  # noqa: F401  (fixture compartilhada)


@pytest.fixture(autouse=True)
def transacao_fechada(monkeypatch):
    """Nenhum job nem turno de chat pode terminar com transação aberta.

    Um SELECT fora de `with conn.transaction()` abre uma transação implícita. Dali em diante
    cada bloco vira savepoint, nada é commitado e as travas ficam presas.
    """
    from app import api, chat, jobs, worker

    def guard(module, name):
        original = getattr(module, name)

        @wraps(original)
        def checked(conn, *args, **kwargs):
            if not isinstance(conn, Connection):
                return original(conn, *args, **kwargs)  # banco falso dos evals
            idle = conn.info.transaction_status == TransactionStatus.IDLE
            result = original(conn, *args, **kwargs)
            if idle and not conn.autocommit:
                assert conn.info.transaction_status == TransactionStatus.IDLE, (
                    f"{module.__name__}.{name} terminou com transação aberta. "
                    "Ponha o SELECT solto dentro de `with conn.transaction():`."
                )
            return result

        monkeypatch.setattr(module, name, checked)

    for module in (api, chat, jobs):
        guard(module, "run_turn")
    guard(jobs, "process_one")
    guard(jobs, "execute")
    guard(worker, "process_one")
    guard(worker, "process_routine")
