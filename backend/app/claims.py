"""Preço, desconto, parcela e horário que o bot escreveu precisam ter vindo de algum lugar.

As skills já pedem isso em texto. Aqui o código confere: o que não aparece nas instruções, na ficha,
no que a pessoa escreveu ou numa consulta volta uma vez para o modelo refazer. Se ele insistir, a frase é cortada.
O que o próprio bot disse antes não vale como fonte: senão, uma invenção antiga viraria preço.
"""

import re
from collections.abc import Callable, Iterable
from typing import TYPE_CHECKING

from .bot_skills import plain
from .skill_library import LIBRARY
from .text import normalize

if TYPE_CHECKING:
    from .providers import Alert, ChatContext, Draft, DraftContext, TriageContext

# As skills em que um número errado vira promessa ao cliente.
COMMERCIAL = frozenset(skill.id for skill in LIBRARY if skill.sourced)
MARK = "sem fonte nesta conversa"

_NUMBER = r"\d+(?:\.\d{3})*(?:,\d{1,2})?"
_MONEY = re.compile(rf"r\$ ?({_NUMBER})|\b({_NUMBER}) reais\b")
# Preço sem "R$" ("Escova 50", "porta: 1200 cada"). Fora ficam o número com nome ("pedido 149"), a contagem
# ("3 portas"), a data e o passo numerado: nada disso é preço.
_BARE = re.compile(
    rf"(?<![\d.,/:#$-])\b({_NUMBER})(?![\d%/:-]|[.,]\d)(?= ?(?:$|[.,;)|]|\n|(?:cada|por|a unidade|o par|no|na|mensa\w+|a vista)\b))")
_NAMED = re.compile(
    r"\b(?:pedido|protocolo|nota|nf|cpf|cnpj|cep|telefone|fone|whatsapp|numero|num|n|no|sala|casa|passo|item|"
    r"dia|lote|codigo|ate|as|das|ano|janeiro|fevereiro|marco|abril|maio|junho|julho|agosto|setembro|outubro|novembro|"
    r"dezembro)\b[ .:#]*(?:e |de )?$|\b(?:rua|av|avenida|travessa|alameda)\b[^.;\n]*$")
_STEP = re.compile(r"(?:^|\n|[.!?] )[ -]*$")
_PERCENT = re.compile(r"(\d+(?:,\d+)?) ?(?:%|por cento)")
_PARTS = re.compile(r"\b(\d{1,2}) ?(?:x\b|vezes\b|parcelas\b)")
_COUNT = re.compile(r"(?<![\d.,$/:])\b(\d{1,3})\b(?![\d%/:]|[.,]\d)")
_TIME = re.compile(r"\b(\d{1,2})(?::(\d{2})|h(\d{2})?\b| ?horas\b)")
# "das 9 às 18": na fonte, a hora pode vir sem o h.
_BARE_TIME = re.compile(r"\b(?:as|das|ate as) (\d{1,2})\b(?![:h%]|[.,]?\d)")
_SENTENCE = re.compile(r"(?<=[.!?])\s+|\n+")
PENDING = "Esse ponto eu confirmo com o responsável e te retorno."


def _amount(text: str) -> float:
    return float(text.replace(".", "").replace(",", "."))


def _money(text: str) -> list[tuple[str, float]]:
    return [(found[0].strip(), _amount(found[1] or found[2])) for found in _MONEY.finditer(text)]


def _prices(known: str) -> set[float]:
    bare = {_amount(found[1]) for found in _BARE.finditer(known)
            # Abaixo de 10, sem "R$", quase sempre é item de lista ou quantidade.
            if _amount(found[1]) >= 10 and not _NAMED.search(before := known[max(found.start() - 40, 0):found.start()])
            and not (_STEP.search(before) and known[found.end():found.end() + 1] in {".", ")"})}
    return {value for _, value in _money(known)} | bare


def _times(text: str) -> dict[tuple[int, int], str]:
    return {(int(found[1]), int(found[2] or found[3] or 0)): found[0] for found in _TIME.finditer(text)}


def _calculated(said: str, known: str, prices: set[float]) -> set[float]:
    """Contas com preço que tem fonte: quantidade, parcela ou percentual informados e a soma dos itens."""
    counts = {int(value) for value in _COUNT.findall(known)}
    parts = {int(value) for value in _PARTS.findall(known)} - {0}
    rates = {_amount(value) / 100 for value in _PERCENT.findall(known)}
    factors = {1.0 + sign * rate for rate in rates for sign in (1, -1)} | {1.0}
    factors = {factor / part for factor in factors for part in parts | {1}} - {0.0}
    counts |= {1}

    def adds_up(value: float) -> bool:
        # Parte do valor dito, e não de todas as combinações: a fonte pode ser uma planilha inteira.
        return any(round(times) in counts and abs(round(times) * price * factor - value) < 0.006
                   for price in prices if price for factor in factors for times in (value / (price * factor),))

    items = [value for _, value in _money(said) if adds_up(value)][:12]
    totals = {0.0}
    for item in items:
        totals |= {round(total + item, 2) for total in totals}
    return {round(item, 2) for item in items} | totals - {0.0}


def unsourced(text: str, sources: Iterable[str]) -> list[str]:
    """Os valores, percentuais, parcelas e horários do texto que nenhuma fonte traz."""
    said, known = normalize(text), normalize("\n".join(source for source in sources if source))
    good = _calculated(said, known, _prices(known))
    percents, parts = set(_PERCENT.findall(known)), set(_PARTS.findall(known))
    times = set(_times(known)) | {(int(hour), 0) for hour in _BARE_TIME.findall(known)}
    missing = [label for label, value in _money(said) if round(value, 2) not in good]
    missing += [found[0] for found in _PERCENT.finditer(said) if found[1] not in percents]
    missing += [found[0] for found in _PARTS.finditer(said) if found[1] not in parts]
    missing += [label for time, label in _times(said).items() if time not in times]
    return list(dict.fromkeys(item.strip() for item in missing))


def without(text: str, missing: list[str]) -> str:
    """O texto sem as frases que citam algo sem fonte, com o aviso de que o ponto será confirmado."""
    kept = [part for part in _SENTENCE.split(text)
            if part.strip() and not any(label in normalize(part) for label in missing)]
    return " ".join([*kept, PENDING])


def _correction(missing: list[str]) -> str:
    return (
        f"Sua resposta cita algo {MARK}: {', '.join(missing[:6])}. Reescreva sem isso e diga que vai confirmar com o "
        "responsável.")


def guarded(context: "ChatContext") -> bool:
    """Resposta que passa pela conferência. Ela não aparece ao vivo: o cliente veria o preço antes de ser corrigido."""
    instructions = context.bot.instructions if context.bot else ""
    return any(skill in context.skill_guides or f"({skill})" in instructions for skill in COMMERCIAL)


def require_sources[T](context: "ChatContext", decision: T) -> T:
    """No chat: número sem fonte volta uma vez para o modelo refazer. Se ele insistir, a frase sai da resposta."""
    from .providers import Misstep, Reply

    # Com foto, o preço pode ter vindo da imagem, que não dá para conferir aqui.
    if not isinstance(decision, Reply) or context.images or not guarded(context):
        return decision
    missing = unsourced(decision.text, [
        plain(context.bot.instructions) if context.bot else "", context.message, context.memory_doc, context.agent_doc,
        *(memory.text for memory in context.memories),
        *(item.content for item in context.history if item.role == "user"),
        *(item.text or "" for item in (*context.attachments, *context.recent_files)),
        *(result.result for result in context.tool_results if MARK not in result.result),
    ])
    if not missing:
        return decision
    if context.last_step or any(MARK in result.result for result in context.tool_results):
        return decision.model_copy(update={"text": without(decision.text, missing)})
    raise Misstep(_correction(missing))


def checked[Written: (Draft, Alert)](context: "DraftContext | TriageContext", write: Callable[[str], Written]) -> Written:
    """Nos rascunhos: a mesma conferência. write recebe o que acrescentar ao pedido."""
    event = getattr(context, "event", None)
    seen = (event.subject, event.body) if event else (context.text, context.note, context.title)
    sources = [plain(context.bot.instructions), context.company, *seen]
    written = write("")
    if missing := unsourced(written.draft, sources):
        written = write("\n\n" + _correction(missing))
        if missing := unsourced(written.draft, sources):
            return written.model_copy(update={"draft": without(written.draft, missing)})
    return written
