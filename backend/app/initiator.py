"""Quem iniciou o trabalho atual (auditoria): pessoa, rotina, vigia, delegação ou sistema.

O padrão é "person" (quem chamou pela API/sessão). Jobs em segundo plano entram
com initiator_scope próprio em jobs.execute — é o que permite filtrar, no registro
da Plataforma, o que rodou com alguém assistindo e o que rodou sozinho.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

KINDS = ("person", "routine", "watch", "delegate", "system")
_current: ContextVar[tuple[str, str | None]] = ContextVar("dot_initiator", default=("person", None))


def current() -> tuple[str, str | None]:
    return _current.get()


@contextmanager
def initiator_scope(kind: str, ident: str | None = None) -> Iterator[None]:
    token = _current.set((kind if kind in KINDS else "person", ident))
    try:
        yield
    finally:
        _current.reset(token)
