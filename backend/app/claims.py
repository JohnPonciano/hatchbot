"""Preço, desconto, parcela e horário que o bot escreveu precisam ter vindo de algum lugar.

As skills já pedem isso em texto. Aqui o código confere: o que não aparece nas instruções, na ficha,
no que a pessoa escreveu ou numa consulta volta uma vez para o modelo, com a lista do que tirar.
O que o próprio bot disse antes não vale como fonte: senão, uma invenção antiga viraria preço.
"""

import re
from collections.abc import Callable, Iterable
from typing import TYPE_CHECKING

from .skill_library import LIBRARY
from .text import normalize

if TYPE_CHECKING:
    from .providers import Alert, ChatContext, Draft, DraftContext, TriageContext

# As skills em que um número errado vira promessa ao cliente.
COMMERCIAL = frozenset(skill.id for skill in LIBRARY if skill.sourced)
MARK = "sem fonte nesta conversa"

_NUMBER = r"\d+(?:\.\d{3})*(?:,\d{1,2})?"
_MONEY = re.compile(rf"r\$ ?({_NUMBER})|({_NUMBER}) reais\b")
_ANY_NUMBER = re.compile(_NUMBER)
_PERCENT = re.compile(r"(\d+(?:,\d+)?) ?(?:%|por cento)")
_PARTS = re.compile(r"\b(\d{1,2}) ?(?:x\b|vezes\b|parcelas\b)")
_TIME = re.compile(r"\b(\d{1,2})(?::(\d{2})|h(\d{2})?\b| ?horas\b)")
# "das 9 às 18": na fonte, a hora pode vir sem o h.
_BARE_TIME = re.compile(r"\b(?:as|das|ate as) (\d{1,2})\b(?![:h%]|[.,]?\d)")


def _amount(text: str) -> float:
    return float(text.replace(".", "").replace(",", "."))


def _times(text: str) -> dict[tuple[int, int], str]:
    return {(int(found[1]), int(found[2] or found[3] or 0)): found[0] for found in _TIME.finditer(text)}


def unsourced(text: str, sources: Iterable[str]) -> list[str]:
    """Os valores, percentuais, parcelas e horários do texto que nenhuma fonte traz."""
    said, known = normalize(text), normalize("\n".join(source for source in sources if source))
    numbers = {_amount(found) for found in _ANY_NUMBER.findall(known)}
    percents, parts = set(_PERCENT.findall(known)), set(_PARTS.findall(known))
    times = set(_times(known)) | {(int(hour), 0) for hour in _BARE_TIME.findall(known)}
    missing = [found[0] for found in _MONEY.finditer(said) if _amount(found[1] or found[2]) not in numbers]
    missing += [found[0] for found in _PERCENT.finditer(said) if found[1] not in percents]
    missing += [found[0] for found in _PARTS.finditer(said) if found[1] not in parts]
    missing += [label for time, label in _times(said).items() if time not in times]
    return list(dict.fromkeys(item.strip() for item in missing))


def _correction(missing: list[str]) -> str:
    return (
        f"Sua resposta cita algo {MARK}: {', '.join(missing[:6])}. Reescreva sem isso e diga que vai confirmar com o "
        "responsável. Mantenha só se for conta feita com valores que têm fonte.")


def _commercial(context: "ChatContext") -> bool:
    instructions = context.bot.instructions if context.bot else ""
    return any(skill in context.skill_guides or f"({skill})" in instructions for skill in COMMERCIAL)


def require_sources[T](context: "ChatContext", decision: T) -> T:
    """No chat: resposta comercial com número sem fonte volta uma vez para o modelo refazer."""
    from .providers import Misstep, Reply

    if not isinstance(decision, Reply) or context.last_step or context.images or not _commercial(context):
        return decision
    if any(MARK in result.result for result in context.tool_results):
        return decision
    sources = [
        context.bot.instructions if context.bot else "", context.message, context.memory_doc, context.agent_doc,
        *(memory.text for memory in context.memories),
        *(item.content for item in context.history if item.role == "user"),
        *(item.text or "" for item in (*context.attachments, *context.recent_files)),
        *(result.result for result in context.tool_results),
    ]
    if missing := unsourced(decision.text, sources):
        raise Misstep(_correction(missing))
    return decision


def checked[Written: (Draft, Alert)](context: "DraftContext | TriageContext", write: Callable[[str], Written]) -> Written:
    """Nos rascunhos: a mesma conferência. write recebe o que acrescentar ao pedido."""
    written = write("")
    event = getattr(context, "event", None)
    seen = (event.subject, event.body) if event else (context.text, context.note, context.title)
    missing = unsourced(written.draft, [context.bot.instructions, context.company, *seen])
    return write("\n\n" + _correction(missing)) if missing else written
