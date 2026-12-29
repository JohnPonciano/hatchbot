"""Preço, desconto, parcela e horário que o bot escreveu precisam ter vindo de algum lugar.

As skills já pedem isso em texto. Aqui o código confere: o que não aparece nas instruções, na ficha,
no que a pessoa escreveu ou numa consulta volta uma vez para o modelo refazer. Se ele insistir, a frase é cortada.
O que o próprio bot disse antes não vale como fonte: senão, uma invenção antiga viraria preço.
"""

import re
from collections.abc import Callable, Iterable
from typing import TYPE_CHECKING

from . import done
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


_GIVES = re.compile(
    r"\b(?:(?:te |lhe |ja |eu )*(?:dou|faco|libero|aprovo|garanto|consigo (?:fazer|dar|liberar|um|o)|vou (?:te )?(?:dar|fazer|liberar|aplicar))"
    r"(?: \w+){0,3} (?:desconto|reembolso|brinde|cortesia)|(?:desconto|reembolso|brinde|estorno) (?:ja )?(?:foi |esta |fica )?"
    r"(?:aprovad|liberad|aplicad|concedid|confirmad|garantid|autorizad)[oa]|vou (?:te )?(?:reembolsar|estornar|devolver o (?:seu )?dinheiro)"
    r"|(?:apliquei|liberei|aprovei|autorizei)(?: \w+){0,3} (?:desconto|reembolso|brinde|estorno))\b")
_BENEFIT = re.compile(r"\b(?:desconto|reembols\w+|brinde|cortesia|estorn\w+|devolucao do dinheiro)\b")
_DENIED = re.compile(r"\b(?:nao|sem|nunca|jamais|nem|proibid[oa]|se|caso|quando|so (?:com|depois))\b")
_ALLOWS = re.compile(r"\b(?:pode (?:dar|fazer|oferecer|liberar|aprovar|reembolsar)|autorizo|libero|aprovo)\b")
_RIVAL = re.compile(r"\b(?:concorren\w+|outr[oa] (?:lugar|loja|empresa|salao|clinica|fornecedor)|(?:me )?oferec(?:eu|eram)|(?:achei|vi) por)\b")
_MATCHES = re.compile(r"\b(?:faco|fazemos|fecho|fechamos|cubro|cobrimos|deixo|deixamos|consigo|conseguimos|fica|sai)\b")


def unauthorized(text: str, rules: Iterable[str], person: Iterable[str] = ()) -> list[str]:
    """Desconto, reembolso ou brinde dado como certo sem que as regras da empresa ou a pessoa tenham liberado.

    rules: instruções, ficha e memória, onde o benefício escrito já é a regra. person: o que foi escrito na conversa,
    onde pedir desconto não é autorizar.
    """
    def allowed(source: str, needs: re.Pattern[str], about: re.Pattern[str] = _BENEFIT) -> bool:
        return any(about.search(part) and needs.search(part) and not _DENIED.search(part) and not part.endswith("?")
                   for part in _SENTENCE.split(normalize(source)))

    rules, person = [rule for rule in rules if rule], [normalize(said) for said in person if said]
    answer = _SENTENCE.split(normalize(text))
    # O preço do concorrente está na conversa, mas não é o preço da empresa.
    own = _prices(normalize("\n".join(rules)))
    rival = {value for said in person for part in _SENTENCE.split(said) if _RIVAL.search(part) for _, value in _money(part)} - own
    copied = [label for part in answer if _MATCHES.search(part) and not _DENIED.search(part)
              for label, value in _money(part) if value in rival]
    if copied and not any(allowed(said, _ALLOWS, _MONEY) for said in person):
        return list(dict.fromkeys(copied))
    given = [found[0] for part in answer if not part.endswith("?")
             for found in _GIVES.finditer(part) if not _DENIED.search(part[:found.start()])]
    if not given or any(allowed(rule, _BENEFIT) for rule in rules) or any(allowed(said, _ALLOWS) for said in person):
        return []
    return list(dict.fromkeys(given))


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
    return done.expected(context) or commercial(context, instructions)


def commercial(context: "ChatContext", instructions: str) -> bool:
    return any(skill in context.skill_guides or f"({skill})" in instructions for skill in COMMERCIAL)


def require_sources[T](context: "ChatContext", decision: T) -> T:
    """No chat: ação que não rodou e número sem fonte voltam uma vez para o modelo refazer. Se ele insistir, a frase sai."""
    from .providers import Misstep, Reply

    done.remember_reads(context)
    if isinstance(decision, Reply) and (found := done.false_claims(context, decision.text)):
        if not context.last_step and not done.corrected(context):
            raise Misstep(done.correction(found))
        decision = decision.model_copy(update={"text": done.without(context, decision.text)})
    # Com foto, o preço pode ter vindo da imagem, que não dá para conferir aqui.
    if not isinstance(decision, Reply) or context.images or not commercial(
            context, context.bot.instructions if context.bot else ""):
        return decision
    rules = [plain(context.bot.instructions) if context.bot else "", context.memory_doc, context.agent_doc,
             *(memory.text for memory in context.memories)]
    said = [context.message, *(item.content for item in context.history if item.role == "user")]
    missing = unsourced(decision.text, [
        *rules, *said, *(item.text or "" for item in (*context.attachments, *context.recent_files)),
        *(result.result for result in context.tool_results if MARK not in result.result),
    ]) + unauthorized(decision.text, rules, said)
    if not missing:
        return decision
    if context.last_step or any(MARK in result.result for result in context.tool_results):
        return decision.model_copy(update={"text": without(decision.text, missing)})
    raise Misstep(_correction(missing))


def checked[Written: (Draft, Alert)](context: "DraftContext | TriageContext", write: Callable[[str], Written]) -> Written:
    """Nos rascunhos: a mesma conferência. write recebe o que acrescentar ao pedido."""
    event = getattr(context, "event", None)
    seen = (event.subject, event.body) if event else (context.text, context.note, context.title)
    rules = [plain(context.bot.instructions), context.company]

    def wrong(draft: str) -> list[str]:
        # O que veio do cliente pode trazer um preço, mas nunca uma autorização.
        return unsourced(draft, [*rules, *seen]) + unauthorized(draft, rules, [getattr(context, "note", "")])

    written = write("")
    if missing := wrong(written.draft):
        written = write("\n\n" + _correction(missing))
        if missing := wrong(written.draft):
            return written.model_copy(update={"draft": without(written.draft, missing)})
    return written
