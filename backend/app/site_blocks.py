"""Sites que recusam o navegador do bot antes de mostrar qualquer página.

Portais com proteção contra robôs (Akamai, Cloudflare) negam navegadores que rodam em servidor. O
ZaiZai não disfarça o navegador para passar: reconhece a recusa, para de insistir e indica o
caminho que o site aceita, que é o navegador do computador da própria pessoa.
"""

import re

from .providers import PageSnapshot

# (título, trecho do texto): os dois precisam bater, para uma notícia sobre bloqueio não contar.
SIGNS = (
    (r"^access denied$", r"don.t have permission to access|errors\.edgesuite\.net"),
    (r"^attention required! \| cloudflare$", r"you have been blocked|unable to access"),
    (r"^(403 forbidden|403 error|error|the request could not be satisfied)?$", r"request blocked|incapsula incident id"),
)


def refused(page: PageSnapshot) -> bool:
    title, text = page.title.strip(), (page.text or "")[:3000]
    return len(text) < 2500 and any(
        re.search(heading, title, re.IGNORECASE) and re.search(body, text, re.IGNORECASE)
        for heading, body in SIGNS)


def explain(host: str, *, on_computer: bool) -> str:
    if on_computer:
        return (f"{host} recusou o acesso mesmo pelo navegador do seu computador. Abra o site você mesmo "
                "para conferir se ele está no ar e se a sua conta tem permissão.")
    return (f"{host} bloqueia navegadores que rodam em servidor, como o meu, então não adianta eu insistir. "
            "Pelo seu computador costuma funcionar: abra o app ZaiZai no PC, confira nas minhas "
            "configurações, em Permissões, se “Usar o meu computador” está ligado e me peça de novo.")
