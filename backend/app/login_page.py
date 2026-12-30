"""Quando o agente está diante de uma página de entrar na conta: aí quem resolve é o cartão de login."""

import re

from .providers import AskUser, BrowseStep, Finish, Login, PageSnapshot, TypeText, normalize

ACCOUNT_WORDS = re.compile(r"\b(login|logar|senha|conta|entrar|entre|acesso|usuario|credenciais)\b")


LOGIN_URL = re.compile(r"/(login|signin|sign_in|i/flow/login)\b|//accounts\.google\.com/", re.IGNORECASE)
USER_FIELD = re.compile(r"\b(e-?mail|usuario|user(name)?|login|cpf|cnpj|telefone|phone|celular)\b")


def needs_login(step: BrowseStep, page: PageSnapshot) -> bool:
    """O bot quer entrar numa conta, mesmo quando a IA tenta escrever o usuário ou a senha, ou pergunta por eles.

    Numa página de entrar, desistir também conta: a pessoa resolve no cartão em vez de ler que faltou login.
    """
    secret = {element.index for element in page.elements if element.kind == "password"}
    typed = next((element.label for element in page.elements if element.index == step.index), "") \
        if isinstance(step, TypeText) else ""
    if LOGIN_URL.search(page.url) and (
            USER_FIELD.search(normalize(typed))
            or isinstance(step, Finish) and secret and ACCOUNT_WORDS.search(normalize(step.summary))):
        return True
    return (isinstance(step, Login) or isinstance(step, TypeText) and step.index in secret
            or isinstance(step, AskUser) and bool(secret) and bool(ACCOUNT_WORDS.search(normalize(step.question))))
