"""Preenche usuário e senha numa página de login. Só no site em que a pessoa autorizou.

Nunca digita a senha numa página sem campo de usuário: "confirme sua senha para apagar a conta" tem um
campo de senha sozinho, e ali quem decide é a pessoa.
"""

import asyncio
import re
from typing import Any
from urllib.parse import urlsplit

from playwright.async_api import ElementHandle, Page
from playwright.async_api import Error as PlaywrightError

PASSWORD = "input[type=password]"
USER = ("input[type=email],input[type=tel],input[type=text],input:not([type]),input[autocomplete~=username]")
# O código pode ser um campo numérico, que nunca é usuário.
CODE = f"{USER},input[type=number]"
LOOKS_LIKE_USER = """el => {
  const said = [el.type, el.name, el.id, el.autocomplete, el.placeholder, el.getAttribute('aria-label'),
    ...[...(el.labels || [])].map(label => label.innerText)].join(' ').toLowerCase()
  return /e-?mail|user|usu[aá]rio|login|cpf|cnpj|telefone|phone|celular|identifier/.test(said)
}"""
SAME_FORM_BEFORE = """(el, password) => el.form === password.form &&
  !!(el.compareDocumentPosition(password) & Node.DOCUMENT_POSITION_FOLLOWING)"""
NOT_FOUND = "Não achei os campos de usuário e senha."
WAIT_STEPS = 24
LOGIN_URL = re.compile(
    r"/(login|signin|sign_in|accounts/login|i/flow/login|checkpoint)\b|//accounts\.google\.com/",
    re.IGNORECASE,
)
# O que a tela mostra agora: um formulário de entrar e o campo em que a pessoa tocou. Nunca o valor de um campo.
LOOK_JS = """loginUrl => {
  const shown = el => {
    const box = el.getBoundingClientRect(), style = getComputedStyle(el)
    return box.width > 1 && box.height > 1 && style.visibility !== 'hidden' && !el.disabled
  }
  const looksLikeUser = __LOOKS_LIKE_USER__
  const before = __SAME_FORM_BEFORE__
  const passwords = [...document.querySelectorAll('__PASSWORD__')].filter(shown)
  const users = [...document.querySelectorAll('__USER__')].filter(shown)
  const said = el => [el.name, el.id, el.autocomplete, el.placeholder, el.getAttribute('aria-label'),
    ...[...(el.labels || [])].map(label => label.innerText)].join(' ').toLowerCase()
  const code = passwords.length ? undefined : [...document.querySelectorAll('__CODE__')].filter(shown).find(el => /one-time-code/.test(el.autocomplete) ||
    /c[oó]digo|\\bcode|verificationcode|\\botp|2fa/.test(said(el)) && !/postal|cep|zip|cupom|promo|desconto|country|pa[ií]s/.test(said(el)))
  if (code) code.setAttribute('data-zz-code', '')
  const login = code ? false : passwords.length === 1
    ? passwords[0].autocomplete !== 'new-password' && users.some(el => before(el, passwords[0]))
    : passwords.length === 0 && loginUrl && users.some(looksLikeUser)
  let at = document.activeElement
  while (at && at.shadowRoot && at.shadowRoot.activeElement) at = at.shadowRoot.activeElement
  let field = null
  const typed = at && at.tagName === 'INPUT' && !/^(button|submit|reset|checkbox|radio|range|color|file|image|hidden)$/.test(at.type)
  if (typed || at && (at.tagName === 'TEXTAREA' || at.isContentEditable || at.tagName === 'IFRAME')) {
    const said = at.getAttribute('aria-label') || at.placeholder || (at.labels && at.labels[0] && at.labels[0].innerText) || at.name || ''
    field = {
      label: at.tagName === 'IFRAME' ? '' : said.replace(/\\s+/g, ' ').trim().slice(0, 60),
      secret: at.type === 'password' || at.hasAttribute('data-zz-secret'),
      digits: /^(numeric|tel|decimal)$/.test(at.inputMode || '') || at.type === 'number' || at.type === 'tel',
    }
  }
  return { login, field, code: !!code }
}""".replace("__LOOKS_LIKE_USER__", LOOKS_LIKE_USER).replace("__SAME_FORM_BEFORE__", SAME_FORM_BEFORE) \
    .replace("__PASSWORD__", PASSWORD).replace("__USER__", USER) \
    .replace("__CODE__", CODE)
NOTHING: dict[str, Any] = {"site": None, "field": None, "code": False}
# O site segurou o login: captcha, aprovar em outro aparelho, confirmar que é você.
HELD_URL = re.compile(r"challenge|checkpoint|captcha|two_?factor|verif", re.IGNORECASE)


async def visible(page: Page, selector: str) -> list[ElementHandle]:
    return [field for field in await page.query_selector_all(selector) if await field.is_visible()]


async def screenshot(page: Page, **options: Any) -> bytes:
    """Captura para a IA ou para a conversa, com as senhas cobertas mesmo que o site as mostre."""
    masks = [frame.locator(f"{PASSWORD}, [data-zz-secret]") for frame in page.frames]
    return await page.screenshot(mask=masks, mask_color="#000000", **options)


async def look(page: Page) -> dict[str, Any]:
    """`site` só vem quando há um formulário de entrar em HTTPS: é o endereço exato que o login vai exigir."""
    try:
        seen = await asyncio.wait_for(page.evaluate(LOOK_JS, bool(LOGIN_URL.search(page.url))), 1.5)
        parts = urlsplit(page.url)
    except (PlaywrightError, TimeoutError, ValueError):
        return NOTHING
    return {"site": parts.hostname if seen["login"] and parts.scheme == "https" else None, "field": seen["field"],
            "code": seen["code"]}


async def outcome(page: Page, patience: float) -> dict[str, Any]:
    """O que o site respondeu depois do envio: recusou, pediu código, pediu outra confirmação ou deixou entrar."""
    calm = 0.0
    waited = 0.0
    while waited < patience:
        await asyncio.sleep(0.7)
        waited += 0.7
        seen = await look(page)
        if seen["code"]:
            return {"code": urlsplit(page.url).hostname or ""}
        # Fora da tela de login por um tempo: no meio da troca de página o formulário some por um instante.
        calm = 0 if seen["site"] else calm + 0.7
        if calm >= 2.8:
            return {"held": bool(HELD_URL.search(page.url) or LOGIN_URL.search(page.url))}
    return {"refused": True}


async def person_login(page: Page, step: dict[str, Any], patience: float = 14) -> dict[str, Any]:
    """O login que a pessoa preencheu no cartão do chat."""
    try:
        if problem := await login(page, step):
            return {"error": problem}
    except PlaywrightError:
        return {"error": "A página não deixou preencher. Tente de novo ou entre pelo navegador."}
    return await outcome(page, patience)


async def person_code(page: Page, step: dict[str, Any], patience: float = 14) -> dict[str, Any]:
    """O código que o site mandou para a pessoa. Só na página que o pediu; não é guardado em lugar nenhum."""
    parts = urlsplit(page.url)
    if parts.scheme != "https" or parts.hostname != step.get("site") or not (await look(page))["code"]:
        return {"expired": True}
    try:
        field = (await visible(page, "[data-zz-code]"))[0]
        # Uma caixinha por número: todas ficam cobertas nas capturas, e a tentativa anterior sai de todas.
        for box in await visible(page, CODE):
            await box.evaluate("el => el.setAttribute('data-zz-secret', '')")
            if await box.evaluate("el => !!el.value && (el.maxLength === 1 || el.hasAttribute('data-zz-code'))"):
                await box.fill("")
        await field.click()
        # Teclado, e não `fill`: há site com uma caixinha para cada número.
        await page.keyboard.type(str(step["code"]), delay=40)
        await page.keyboard.press("Enter")
    except (PlaywrightError, IndexError):
        return {"expired": True}
    await asyncio.sleep(1.5)
    result = await outcome(page, patience)
    if result.get("code"):
        return {**result, "refused": True}
    return {"expired": True} if result.get("refused") else result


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
