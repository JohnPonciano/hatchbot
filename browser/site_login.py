"""Preenche usuário e senha numa página de login. Só no site em que a pessoa autorizou.

Nunca digita a senha numa página sem campo de usuário: "confirme sua senha para apagar a conta" tem um
campo de senha sozinho, e ali quem decide é a pessoa.
"""

import asyncio
from typing import Any
from urllib.parse import urlsplit

from playwright.async_api import ElementHandle, Page

PASSWORD = "input[type=password]"
USER = ("input[type=email],input[type=tel],input[type=text],input:not([type]),input[autocomplete~=username]")
LOOKS_LIKE_USER = """el => {
  const said = [el.type, el.name, el.id, el.autocomplete, el.placeholder, el.getAttribute('aria-label'),
    ...[...(el.labels || [])].map(label => label.innerText)].join(' ').toLowerCase()
  return /e-?mail|user|usu[aá]rio|login|cpf|cnpj|telefone|phone|celular|identifier/.test(said)
}"""
SAME_FORM_BEFORE = """(el, password) => el.form === password.form &&
  !!(el.compareDocumentPosition(password) & Node.DOCUMENT_POSITION_FOLLOWING)"""
NOT_FOUND = "Não achei os campos de usuário e senha."
WAIT_STEPS = 24


async def visible(page: Page, selector: str) -> list[ElementHandle]:
    return [field for field in await page.query_selector_all(selector) if await field.is_visible()]


async def screenshot(page: Page, **options: Any) -> bytes:
    """Captura para a IA ou para a conversa, com as senhas cobertas mesmo que o site as mostre."""
    masks = [frame.locator(f"{PASSWORD}, [data-zz-secret]") for frame in page.frames]
    return await page.screenshot(mask=masks, mask_color="#000000", **options)


async def fill_password(field: ElementHandle, password: str) -> None:
    # A marca esconde o valor do bot mesmo se o site trocar o campo para texto ("mostrar senha").
    await field.evaluate("el => el.setAttribute('data-zz-secret', '')")
    await field.fill(password)
    await field.press("Enter")


async def login(page: Page, step: dict[str, Any]) -> str | None:
    """None quando enviou o formulário; senão, o que impediu. O erro nunca leva o que foi digitado."""
    site, username, password = (str(step.get(key) or "") for key in ("site", "username", "password"))

    def same_site() -> bool:
        parts = urlsplit(page.url)
        return bool(site) and parts.scheme == "https" and parts.hostname == site

    if not same_site():
        return "A página mudou de endereço antes do login."
    passwords = await visible(page, PASSWORD)
    if len(passwords) > 1:
        return NOT_FOUND
    fields = await visible(page, USER)
    if passwords:
        before = [field for field in fields if await field.evaluate(SAME_FORM_BEFORE, passwords[0])]
        user = before[-1] if before else None
    else:
        named = [field for field in fields if await field.evaluate(LOOKS_LIKE_USER)]
        user = named[0] if named else None
    if user is None:
        return NOT_FOUND
    await user.fill(username)
    if passwords:
        await fill_password(passwords[0], password)
        return None
    # Usuário primeiro, senha na tela seguinte.
    await user.press("Enter")
    for _ in range(WAIT_STEPS):
        await asyncio.sleep(0.35)
        if not same_site():
            return "O site pediu a senha em outro endereço."
        passwords = await visible(page, PASSWORD)
        if len(passwords) == 1:
            await fill_password(passwords[0], password)
            return None
    return NOT_FOUND
