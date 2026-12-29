"""O bot só diz que fez quando algo rodou.

"E-mail enviado!" sem nenhuma ferramenta ter rodado é a pior invenção: a pessoa para de cuidar do assunto. Quando
ela pede uma ação e a resposta afirma que aconteceu sem resultado de alteração neste pedido, a resposta volta uma
vez. Se o bot insistir, a frase sai. Vale para todo bot. Na dúvida, deixa passar: texto para copiar, pergunta e
relato do que já foi feito antes não são promessa.
"""

import re
from typing import TYPE_CHECKING

from .text import normalize

if TYPE_CHECKING:
    from .providers import ChatContext

# Só consultam: não provam que algo foi feito.
_CONSULTS = {"web_search", "web_search_image", "image_search", "x_search", "deep_research", "web_ler_pagina", "subagents"}
_CODE = "code_interpreter"
MARK = "nenhuma ação rodou neste pedido"
NOTHING = "Ainda não fiz isso: nenhuma ação rodou neste pedido. Posso tentar de novo?"
_EVENT = r"(?:evento|reuniao|compromisso|horario|consulta|visita|atendimento|agendamento)"
_FILE = r"(?:arquivo|pdf|docx?|word|excel|xlsx|csv|pptx?|powerpoint|contrato|documento|relatorio|slides?|apresentacao|planilha)"
_PLACE = r"(?:planilha|documento|drive|google docs|arquivo)"
_ASKS = r"(?:pode|consegue|poderia|quero que voce|preciso que voce) "
# (o que a pessoa pediu, o que a resposta afirma). As duas precisam falar da mesma ação, menos em _FIRST.
_ACTIONS = tuple((re.compile(asked), re.compile(said)) for asked, said in (
    (rf"(?<!me )\b(?:envi[ae]|mand[ae]|encaminh[ae]|dispar[ae]|respond[ae]|{_ASKS}(?:enviar|mandar|encaminhar|responder)|e manda\w*|e envia\w*)\b",
     r"\b(?:enviei|mandei|encaminhei|disparei|respondi (?:a|o|os|as|todo\w*|para)|(?:e-?mails?|mensage(?:m|ns)|formulario|resposta) (?:ja )?(?:foi |foram )?enviad[oa]s?)\b"),
    (rf"\b(?:cri|marc|agend|remarc|reagend|desmarc|cancel)(?:a|e|ar|ue|uem)\b.{{0,40}}\b{_EVENT}\b|\b(?:remarc|desmarc|agend)(?:a|ar|ue)\b"
     r"|\b(?:marc|coloc|bot|anot|poe|cri)\w*\b.{0,60}\bna (?:minha )?agenda\b",
     rf"\b(?:criei|marquei|agendei|remarquei|reagendei|desmarquei|cancelei|coloquei na (?:sua )?agenda)\b|\b{_EVENT} criad[oa]\b"
     rf"|\b(?:pronto|feito|perfeito)\b[,!.:]? .{{0,40}}\b(?:marcad|agendad|remarcad|cancelad)[oa]\b"),
    (rf"\b(?:atualiz|edit|adicion|acrescent|coloc|escrev|preench|corrig|salv)(?:a|e|ar|er|ir)\b.{{0,60}}\b{_PLACE}\b",
     rf"\b(?:atualizei|editei|adicionei|acrescentei|salvei|corrigi|preenchi)\b|\b{_PLACE} (?:foi )?(?:atualizad|salv|editad)[oa]\b"),
    (rf"\b(?:ger|cri|mont|faz|fac|escrev|prepar|export|mand)\w*\b.{{0,60}}\b{_FILE}\b",
     r"\b(?:segue\w*|esta|vai|vao|mandei|enviei)\b.{0,40}\b(?:em|no) anexo\b|\banexei\b|\b(?:gerei|exportei) (?:o|a|os|um|uma)\b"
     rf"|\b{_FILE} (?:foi )?(?:gerad|exportad|anexad)[oa]\b"),
    (r"\bmetas?\b", r"\b(?:criei|registrei|cadastrei) (?:a|sua|as|uma) (?:nova )?meta\b|\bmeta (?:foi )?(?:criada|registrada|cadastrada)\b"),
    (r"\b(?:arquiv|apag|exclu|delet)(?:a|e|ar|ir|i)\b", r"\b(?:arquivei|apaguei|exclui|deletei)\b|\b(?:arquivad|apagad|excluid)[oa]s? com sucesso\b"),
    (r"\b(?:public|post)(?:a|ar|ue)\b|\bpag(?:a|ue|ar) (?:o|a|os|as|esse|essa|meu|minha)\b",
     r"\b(?:publiquei|postei|paguei)\b|\b(?:post|publicacao|pagamento|boleto|pix) (?:foi )?(?:publicad|pag|feit|realizad)[oa]\b"),
))
# Em primeira pessoa vale para qualquer ação pedida: "criei o contrato e enviei para o João".
_FIRST = re.compile(r"\b(?:enviei|mandei|encaminhei|marquei|agendei|paguei|publiquei|postei|apaguei|cancelei)\b")
_CONFIRMS = re.compile(r"(?:(?:sim|pode|isso|claro|vai|manda|envia|faz|faca|tenta|tente|marca|confirmo|confirmado|de novo|mandar|enviar|marcar|fazer|tentar|ver|por favor)[\s,.!]*)+")
# "Mandei em anexo" fala do arquivo; "mandei para o João em anexo", de um envio.
_FILE_DONE = re.compile(rf"\b(?:mandei|enviei)\b(?:(?! (?:para|pra|pro|aos?) ).){{0,40}}\b(?:em|no) anexo\b|\banexo\b|\banexei\b|\b(?:gerei|exportei)\b|\b{_FILE} (?:foi )?(?:gerad|exportad|anexad|atualizad|salv)[oa]\b")
# "Você já mandou?" pergunta de algo de antes: a resposta relata, não promete.
_PAST = re.compile(r"\b(?:mandou|enviou|respondeu|marcou|agendou|criou|atualizou|gerou|publicou|pagou|cancelou|remarcou)\b")
# Pedir um texto pronto não é pedir a ação: "enviei o orçamento" dentro do rascunho é fala da pessoa.
_DRAFT = re.compile(r"\b(?:rascunh\w+|redij\w+|(?:escrev|cri|mont|sugir|suger|faz|fac|prepar)\w* (?:um|uma|o|a)(?: \w+)? (?:mensagem|texto|resposta|legenda|modelo|e-?mail))\b")
_THEN_SEND = re.compile(r"\be (?:ja )?(?:manda|envia|mande|envie|dispara)\w*\b")
_QUOTED = re.compile(r"“[^”]*”|\"[^\"]*\"|```.*?```|(?m:^>.*$)", re.DOTALL)
_SENTENCE = re.compile(r"(?<=[.!?])\s+|\n+")
_READY = re.compile(r"(?:pronto|prontinho|feito|perfeito)\W*")
_NOT_YET = re.compile(r"\b(?:nao|nem|nunca|ainda|quando|assim que|depois que|se|caso)\b")


def _asked(message: str) -> list[re.Pattern[str]]:
    message = normalize(message)
    if _PAST.search(message):
        return []
    if _DRAFT.search(message) and not _THEN_SEND.search(message):
        return []
    found = [said for asked, said in _ACTIONS if asked.search(message)]
    return [*found, _FIRST] if found else []


def claims_action(message: str, text: str) -> list[str]:
    """As frases que dão como feita a ação pedida."""
    patterns = _asked(message)
    return [part for part in _SENTENCE.split(_QUOTED.sub(" ", text)) if part.strip() and not part.rstrip().endswith("?")
            for plain in (normalize(part),)
            if any((found := said.search(plain)) and not _NOT_YET.search(plain[:found.start()]) for said in patterns)]


def _request(context: "ChatContext") -> str:
    """O pedido em vigor: "sim" ou "pode mandar" confirma o que a pessoa pediu antes."""
    if _CONFIRMS.fullmatch(normalize(context.message).strip()):
        for item in reversed(context.history):
            if item.role == "user" and not _CONFIRMS.fullmatch(normalize(item.content).strip()):
                return item.content
    return context.message


def expected(context: "ChatContext") -> bool:
    """O pedido é uma ação: a resposta espera a conferência em vez de aparecer ao vivo."""
    return bool(_asked(_request(context))) and not _ran(context)


def remember_reads(context: "ChatContext") -> None:
    context.read_tools |= {(tool.server, tool.name) for tool in context.tools if tool.read_only}


def _ran(context: "ChatContext") -> bool:
    """Alguma alteração, arquivo ou navegação deu certo neste pedido, por este bot ou por um colega."""
    from .google_plugins import SERVER, TOOL_PRODUCTS, WRITE_TOOLS

    remember_reads(context)
    # Turno retomado já na última etapa não viu as ferramentas; as leituras do Google a gente conhece pelo nome.
    reads = context.read_tools | {
        (SERVER, name) for name in TOOL_PRODUCTS if name not in WRITE_TOOLS}
    if any(not item.error and item.tool not in _CONSULTS | {_CODE} and (item.server, item.tool) not in reads
           for item in context.tool_results):
        return True
    # A resposta do colega já passou por aqui.
    return any(claims_action(_request(context), reply.content) for reply in context.teammate_replies)


def false_claims(context: "ChatContext", text: str) -> list[str]:
    if _ran(context):
        return []
    # O código gera arquivo, mas não envia, não marca e não paga.
    coded = any(item.tool == _CODE and not item.error for item in context.tool_results)
    request = _request(context)
    return [part for part in claims_action(request, text)
            if not coded or claims_action(request, _FILE_DONE.sub(" ", normalize(part)))]


def corrected(context: "ChatContext") -> bool:
    return any(MARK in item.result for item in context.tool_results)


def correction(found: list[str]) -> str:
    return (f"Sua resposta diz que algo foi feito, mas {MARK}: “{found[0][:160]}”. Use a ferramenta certa agora. "
            "Se não houver, diga que ainda não fez e o que falta.")


def without(context: "ChatContext", text: str) -> str:
    """Tira a afirmação e o que vem depois dela no parágrafo, que costuma ser consequência ("o protocolo chega...")."""
    message = _request(context)
    lines = []
    for line in text.splitlines():
        kept = []
        for part in _SENTENCE.split(line):
            if claims_action(message, part):
                break
            if not _READY.fullmatch(normalize(part).strip()):
                kept.append(part)
        lines.append(" ".join(kept))
    rest = "\n".join(lines).strip()
    return NOTHING if not rest or claims_action(message, rest) else f"{NOTHING}\n\n{rest}"
