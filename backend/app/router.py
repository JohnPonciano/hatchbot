"""Roteador por mensagem: decide o nível do modelo e se vale ligar o raciocínio.

Mensagens triviais (oi, valeu, ok) descem para o nível rápido e saem mais baratas. Pedidos difíceis
(análise, cálculo, código, planejamento, textos longos ou vários arquivos) ficam no nível do bot
com raciocínio (thinking) ligado. O resto usa o nível do bot, como sempre. O nível do bot é o
teto: o roteador nunca sobe acima dele.
"""

import re
import unicodedata
from dataclasses import dataclass

TRIVIAL = re.compile(
    r"(oi+|ola|opa|e ai|eai|bom dia|boa tarde|boa noite|tudo bem|tudo bom|blz|beleza|valeu|vlw|"
    r"obrigad[oa]|brigad[oa]|obg|ok|okay|certo|show|top|massa|perfeito|otimo|legal|entendi|"
    r"tchau|ate mais|falou|kk+|haha+|rs+|sim|nao|isso|pode ser|bora|fechou|tmj)"
    r"( (zaizai|\w+))?( (tudo bem|obrigad[oa]|valeu))?"
)
HARD = re.compile(
    r"\b(analis\w*|compar\w*|estrateg\w*|planej\w*|calcul\w*|projec\w*|previs\w*|por ?que|"
    r"explic\w*|passo a passo|codigo|programa\w*|debug\w*|bug|otimiz\w*|relatorio\w*|"
    r"diagnost\w*|resolv\w*|prov[ae]|demonstr\w*|matematic\w*|equac\w*|logic\w*|raciocin\w*|"
    r"pens[ea] bem|detalhad\w*|aprofund\w*|avali\w*|revis[ae]\w*|cenari\w*|precific\w*|"
    r"orcament\w*|planilha\w*|funil|roi|margem|tributa\w*)\b"
)
TASK = re.compile(
    r"\b(agend\w*|rotina|vigi\w*|monitor\w*|todo dia|todos os dias|a cada|"
    r"daqui a|semanalmente|diariamente|me avis[ea]|rechec\w*)\b"
)


@dataclass(frozen=True)
class Route:
    tier: str | None  # None: o nível do bot
    think: bool
    reason: str


def plain(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.lower())
    text = "".join(char for char in text if not unicodedata.combining(char))
    return " ".join(re.sub(r"[^\w ]", " ", text).split())


def route(message: str, files: int = 0, images: int = 0, routine: bool = False) -> Route:
    text = plain(message)
    if routine:
        # Rotinas rodam sozinhas e entregam um trabalho pronto: vale pensar antes.
        return Route(None, True, "rotina")
    if not files and not images and (not text or (len(text) <= 40 and TRIVIAL.fullmatch(text))):
        return Route("rapido", False, "trivial")
    hard = (
        len(message) > 500
        or files > 1
        or len(HARD.findall(text)) >= 1 and len(text) > 25
        or message.count("?") >= 3
        or TASK.search(text) is not None
    )
    if hard:
        return Route(None, True, "difícil")
    return Route(None, False, "normal")
