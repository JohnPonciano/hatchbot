"""O rastro de cada resposta: quanto custou, quanto demorou e de onde saiu a informação.

O gasto cobrado desde a última mensagem vai para a mensagem seguinte. Assim nenhum crédito fica sem dono: a
soma dos rastros de uma conversa é a soma do extrato dela.
"""

import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from decimal import Decimal
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .providers import ToolResult

MAX_SOURCES = 8


@dataclass
class Trail:
    since: float
    credits: Decimal = Decimal(0)
    # De onde saiu o crédito: franquia, pacote, modo econômico ou chave própria.
    paid_by: str | None = None
    sources: list[str] = field(default_factory=list)


_trail: ContextVar[Trail | None] = ContextVar("reply_trail", default=None)


@contextmanager
def following() -> Iterator[None]:
    token = _trail.set(Trail(time.monotonic()))
    try:
        yield
    finally:
        _trail.reset(token)


def follow(work: Callable[..., Any], *args: Any) -> Any:
    with following():
        return work(*args)


def spent(credits: Decimal, paid_by: str) -> None:
    if (trail := _trail.get()) is not None:
        trail.credits += credits
        trail.paid_by = paid_by


def seen(result: "ToolResult") -> "ToolResult":
    if (trail := _trail.get()) is not None and not result.error:
        trail.sources = list(dict.fromkeys([*trail.sources, *result.sources]))[-MAX_SOURCES:]
    return result


def stamp(kind: str, payload: dict[str, Any] | None) -> dict[str, Any] | None:
    """Põe o rastro na mensagem que fecha um passo da conversa. Avisos no meio do caminho ficam de fora."""
    trail = _trail.get()
    if trail is None or kind in {"status", "mcp"} or (payload or {}).get("step") is True:
        return payload
    now = time.monotonic()
    mark: dict[str, Any] = {"credits": float(trail.credits), "seconds": round(now - trail.since, 1)}
    if trail.paid_by:
        mark["paid_by"] = trail.paid_by
    if trail.sources:
        mark["sources"] = trail.sources
    _trail.set(Trail(now))
    return {**(payload or {}), "trace": mark}
