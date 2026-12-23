"""Roteador por mensagem: decide o nível do modelo e se vale ligar o raciocínio.

Só regras fixas, sem outra chamada de IA: não atrasa nem gasta, e a mesma mensagem dá sempre no mesmo
nível. Cumprimento e pergunta que a ficha responde vão no Rápido. Análise e documento para criar pedem
o Avançado. O resto fica no nível do bot. Uma resposta curta a uma pergunta do bot ("sim", "pode ser")
continua o pedido anterior, então nunca desce.

Aqui só se diz o nível desejado. Quem aplica é credits.TurnBilling: subir só acontece com o bot no
Automático e dentro do teto do mês.
"""

import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

# Com nome depois: "oi Lia, tudo bem?". Verbo não é nome: "valeu, manda" é um pedido.
GREETING = re.compile(
    r"(oi+|ola|opa|e ai|eai|bom dia|boa tarde|boa noite|tudo bem|tudo bom|valeu|vlw|"
    r"obrigad[oa]|brigad[oa]|obg|tchau|ate mais|falou)( (?!mand|envi|pode|faz|faca|segue|confirm|aprov)\w+)?( (tudo bem|obrigad[oa]|valeu))?"
)
# Também pode ser o "sim" de uma pergunta. Já "ok, manda" é um pedido.
AGREED = re.compile(
    r"(ok|okay|certo|blz|beleza|show|top|massa|perfeito|otimo|legal|entendi|kk+|haha+|rs+|tmj)"
    r"( (zaizai|obrigad[oa]|valeu))?"
)
# Pergunta curta sobre a própria empresa ou o relógio. Molde fechado: na dúvida, fica no nível do bot.
FACT = re.compile(
    r"((oi|ola|bom dia|boa tarde|boa noite) )?("
    r"que (horas sao|dia e hoje)( agora)?"
    r"|(qual|quais) (e |sao |eh )?(o |a |os |as )?(nosso |nossa |nossos |nossas )?"
    r"(horarios?( de (atendimento|funcionamento))?|endereco|telefone|site|instagram|cnpj|cep|"
    r"formas? de pagamento|chave pix|taxa de entrega|prazo de entrega|(regra|politica|prazo) de trocas?)"
    r"( (da|de|do) (loja|empresa|clinica|salao|escritorio|entrega))?"
    r"|(que horas|quando) (a gente |a loja |a empresa )?(abre|fecha)( hoje)?( a loja)?"
    r"|onde (fica|e) (a |o )?(nossa )?(loja|empresa|clinica|salao|escritorio))"
)
HARD = re.compile(
    r"\b(analis\w*|compar\w*|estrateg\w*|planej\w*|calcul\w*|projec\w*|previs\w*|por ?que|"
    r"explic\w*|passo a passo|codigo|programa\w*|debug\w*|bug|otimiz\w*|relatorio\w*|"
    r"diagnost\w*|resolv\w*|prov[ae]|demonstr\w*|matematic\w*|equac\w*|logic\w*|raciocin\w*|"
    r"pens[ea] bem|detalhad\w*|aprofund\w*|avali\w*|revis[ae]\w*|cenari\w*|precific\w*|"
    r"orcament\w*|planilha\w*|funil|roi|margem|tributa\w*)\b"
)
TASK = re.compile(
    r"\b(agend\w*|rotina|vigi\w*|monitor\w*|todo dia|todos os dias|toda (semana|segunda|terca|quarta|quinta|sexta)|"
    r"a cada|daqui a|semanalmente|diariamente|me avis[ea]|rechec\w*)\b"
)
# Trabalho de pensar: o modelo mais forte muda o resultado.
THINK = re.compile(
    r"\b(analis(e|a|ar)|compar(e|a|ar)|diagnosti(que|ca|car)|avali(e|a|ar)|precifi(que|ca|car)|"
    r"otimiz(e|a|ar)|projet(e|a|ar)|planej(e|a|ar)|estrategias?|viabilidade|cenarios?|fluxo de caixa|"
    r"debug\w*|corrij[ae] (o|este|esse) codigo|vale (mais )?a pena)\b"
)
# Criar um documento, e não achar ou mandar um que já existe.
WRITE = re.compile(
    r"\b(cri[ae]r?|fa[zc]a?|fazer|escrev[ae]r?|mont[ae]r?|elabor[ae]r?|redij[ao]|redigir|prepar[ae]r?|desenvolv[ae]r?|ger[ae]r?)\b"
    r".{0,40}\b(contratos?|proposta comercial|plano|planejamento|relatorio|estudo|manual|politica|"
    r"treinamento|campanha|apresentacao|programa|script|codigo|sistema)\b"
)
ANSWER_MAX = 60
LONG = 1200


@dataclass(frozen=True)
class Route:
    tier: str | None  # None: o nível do bot
    think: bool
    reason: str


def plain(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.lower())
    text = "".join(char for char in text if not unicodedata.combining(char))
    return " ".join(re.sub(r"[^\w ]", " ", text).split())


def asked(previous: str) -> bool:
    """O bot terminou perguntando ou pedindo um OK?"""
    return "?" in previous[-300:] or re.search(r"\b(confirme|confirma|me diga|escolha)\b", previous[-300:].lower()) is not None


def route(message: str, files: int = 0, images: int = 0, previous: str = "", request: str = "") -> Route:
    """previous: a última fala do bot. request: o que a pessoa tinha pedido antes dela."""
    text = plain(message)
    alone = not files and not images
    cheap = "trivial" if not text or GREETING.fullmatch(text) else "consulta simples" if FACT.fullmatch(text) else None
    if alone and cheap is None and len(text) <= ANSWER_MAX and asked(previous):
        # "Sim" para "posso montar o contrato?" é o contrato, e não um "sim".
        before = route(request) if request else None
        if before is not None and before.tier == "avancado":
            return Route("avancado", True, "continuação")
        if not HARD.search(text) and not THINK.search(text) and not TASK.search(text):
            return Route(None, before is not None and before.think, "continuação")
    if alone and (cheap or AGREED.fullmatch(text)):
        return Route("rapido", False, cheap or "trivial")
    task = TASK.search(text) is not None
    hits = len({match.group()[:6] for match in HARD.finditer(text)})
    if not task and len(text) > 25 and (
        THINK.search(text) or WRITE.search(text) or hits >= 3 or hits and len(message) > LONG
    ):
        return Route("avancado", True, "trabalho difícil")
    if len(message) > 500 or files > 1 or hits and len(text) > 25 or message.count("?") >= 3 or task:
        return Route(None, True, "difícil")
    return Route(None, False, "normal")


def route_turn(message: str, history: Sequence[dict[str, Any]], files: int, images: int) -> Route:
    """history: da mensagem mais nova para a mais antiga, como o chat lê do banco."""
    previous = history[0]["content"] if history and history[0]["role"] == "assistant" else ""
    request = next((row["content"] for row in history if row["role"] == "user"), "")
    return route(message, files, images, previous=previous, request=request)
