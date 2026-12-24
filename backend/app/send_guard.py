"""O que uma aprovação libera num app de mensagem: o texto ou o passo que a pessoa viu, uma vez.

Nos outros sites, "Permitir nesta tarefa" vale até o fim do pedido, e o cartão diz isso. Num app de
mensagem cada texto chega a alguém, então um texto diferente ou um segundo envio pede outro cartão.
"""

import re
from typing import Any
from urllib.parse import urlsplit

from .browser import SEND_LOCKED_HOSTS
from .providers import BrowseStep, Click, Element, Look, PageSnapshot, Press, Scroll, TypeText, Wait

MESSAGE_HOSTS = (*SEND_LOCKED_HOSTS, "mail.google.com", "linkedin.com", "x.com", "tiktok.com")
SEARCH = re.compile(r"\b(pesquis\w*|busca\w*|procurar|search)\b", re.IGNORECASE)
# "Digite uma mensagem para Busca Imóveis" é o campo de mensagem, não a busca.
MESSAGE = re.compile(r"mensage|message|coment|comment|respo|reply|assunto|subject", re.IGNORECASE)
SEND_BUTTON = re.compile(r"^(enviar|send)\b", re.IGNORECASE)


def messaging(url: str) -> bool:
    try:
        host = (urlsplit(url).hostname or "").lower()
    except ValueError:
        return False
    return any(host == domain or host.endswith("." + domain) for domain in MESSAGE_HOSTS)


def element_of(step: Click | TypeText, page: PageSnapshot) -> Element | None:
    return next((element for element in page.elements if element.index == step.index), None)


def searching(step: BrowseStep, page: PageSnapshot) -> bool:
    """Procurar uma conversa é leitura: nada sai da conta."""
    if not isinstance(step, TypeText) or not messaging(page.url):
        return False
    element = element_of(step, page)
    return element is not None and bool(SEARCH.search(element.label)) and not MESSAGE.search(element.label)


class Guard:
    def __init__(self, text: dict[str, Any] | None, step: str | None) -> None:
        self.text = text
        self.step = step
        # O texto aprovado está no campo: falta o único envio que a aprovação cobre.
        self.typed = False

    def allows(self, step: BrowseStep, page: PageSnapshot, label: str) -> bool:
        if isinstance(step, TypeText):
            element = element_of(step, page)
            return bool(self.text) and element is not None and self.text == {
                "text": step.text, "field": element.label}
        return self.typed and self.sends(step, page) or self.step is not None and label == self.step

    @staticmethod
    def sends(step: BrowseStep, page: PageSnapshot) -> bool:
        if isinstance(step, Press):
            return step.key in {"Enter", "NumpadEnter"}
        element = element_of(step, page) if isinstance(step, Click) else None
        return element is not None and (element.tag == "button" or element.kind == "button") \
            and bool(SEND_BUTTON.search(element.label))

    def done(self, step: BrowseStep, external: bool, worked: bool) -> None:
        """Depois do passo: o que foi usado não vale de novo, nem quando falhou no meio."""
        if isinstance(step, (Wait, Scroll, Look)):
            return
        # Qualquer outra ação pode ter trocado de conversa: o envio volta a pedir.
        self.typed = external and worked and isinstance(step, TypeText) and not step.submit
        if external:
            self.text = self.step = None
