"""Alvo certo e texto inteiro: como o bot acha o elemento do passo e escreve nele.

Entre a leitura da página e o clique passam alguns segundos, e listas virtualizadas reaproveitam o
mesmo nó para outra pessoa. Por isso o alvo só vale se ainda for o que o bot leu. Se mudou, o passo
falha e ele lê a página de novo, em vez de clicar em quem ficou no lugar.
"""

import asyncio
import contextlib
import random
import re
import unicodedata
from collections.abc import Awaitable, Callable
from typing import Any

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Locator, Page

CHANGED = "A página mudou e o alvo não é mais o mesmo. Nada foi feito: escolha de novo na leitura atual."
UNFOCUSED = "O campo não aceitou o foco e nada foi escrito."
INCOMPLETE = "O texto não entrou inteiro no campo e não foi enviado."
# Quanto o alvo pode se mexer enquanto o mouse chega nele, em pixels.
DRIFT = 3
# Espera por um campo que sumiu da página, em milissegundos.
GONE = 2_000
# Acima disto o texto entra de uma vez, como colar.
TYPED_LIMIT = 300

# O nome acessível e a linha de lista em volta precisam ser iguais aos da leitura (`SNAPSHOT_JS`).
FIND_JS = """(target) => {
  const norm = (value) => String(value || '').replace(/\\s+/g, ' ').trim()
  const matches = (el) => {
    const box = el.getBoundingClientRect()
    const style = getComputedStyle(el)
    if (box.width < 2 || box.height < 2 || style.visibility === 'hidden' || style.display === 'none' || el.disabled) return false
    const type = (el.getAttribute('type') || '').toLowerCase()
    const secret = type === 'password' || el.hasAttribute('data-zz-secret')
    const raw = el.getAttribute('aria-label') || (secret ? '' : el.innerText || el.value) ||
      el.getAttribute('placeholder') || el.getAttribute('title') || el.getAttribute('alt') ||
      el.getAttribute('name') || (secret ? 'senha' : '')
    const row = el.closest('[role=row],[role=listitem],[role=option],[role=article],[role=treeitem],li,tr')
    return el.tagName.toLowerCase() === target.tag && (type || el.getAttribute('role') || '') === target.kind &&
      norm(raw).slice(0, 80) === target.label &&
      (row && row !== el ? norm(row.innerText).slice(0, 120) : '') === target.within
  }
  const marked = []
  const found = []
  const collect = (root) => {
    for (const el of root.querySelectorAll('*')) {
      if (el.shadowRoot) collect(el.shadowRoot)
      if (el.getAttribute('data-zz') === String(target.index)) marked.push(el)
      if (el.tagName.toLowerCase() === target.tag && matches(el)) found.push(el)
    }
  }
  collect(document)
  if (marked.length === 1 && found.includes(marked[0])) return true
  // Redesenhado em outro nó: só serve se houver um único igual.
  if (found.length !== 1) return false
  for (const old of marked) old.removeAttribute('data-zz')
  found[0].setAttribute('data-zz', String(target.index))
  return true
}"""

FOCUS_JS = """(el) => {
  const inside = () => {
    const active = el.getRootNode().activeElement
    return !!active && (active === el || el.contains(active))
  }
  if (!inside()) el.focus()
  return inside()
}"""

CONTENT_JS = "(el) => 'value' in el && el.value !== undefined ? String(el.value) : el.innerText"


# O que a roda do mouse move: o painel no centro da tela ou, se ali nada rola (WhatsApp sem conversa
# aberta), a maior lista visível.
SCROLLER_JS = """() => {
  const rolls = el => /^(auto|scroll)$/.test(getComputedStyle(el).overflowY) && el.scrollHeight > el.clientHeight
  const root = document.scrollingElement || document.documentElement
  let target = document.elementFromPoint(innerWidth / 2, innerHeight / 2)
  while (target && target !== root && !rolls(target)) target = target.parentElement
  if (target && target !== root || root.scrollHeight > root.clientHeight + 1) return target || root
  let best = root, size = 0
  for (const el of document.querySelectorAll('div, main, section, ul, nav, aside')) {
    if (el.clientHeight < 150 || el.clientWidth < 100 || el.scrollHeight <= el.clientHeight + 1 || !rolls(el)) continue
    const area = el.clientHeight * el.clientWidth
    if (area > size) { best = el; size = area }
  }
  return best
}"""
# Onde pôr o mouse, em pixels.
WHEEL_JS = f"""() => {{
  const el = ({SCROLLER_JS})()
  if (el === (document.scrollingElement || document.documentElement)) return null
  const box = el.getBoundingClientRect(), x = innerWidth / 2, y = innerHeight / 2
  if (x > box.left && x < box.right && y > box.top && y < box.bottom) return null
  return [(Math.max(0, box.left) + Math.min(innerWidth, box.right)) / 2,
          (Math.max(0, box.top) + Math.min(innerHeight, box.bottom)) / 2]
}}"""


async def find(session: Any, page: Page, index: int) -> Locator | None:
    """O elemento do passo, ou None quando ele sumiu, mudou ou ficou ambíguo."""
    expected = next((item for item in session.last_elements if item.get("index") == index), None)
    if expected is None:
        return None
    same = await page.evaluate(FIND_JS, {
        "index": index, "tag": str(expected.get("tag") or ""), "kind": str(expected.get("kind") or ""),
        "label": str(expected.get("label") or ""), "within": str(expected.get("within") or ""),
    })
    return page.locator(f'[data-zz="{index}"]').first if same else None


async def visible_box(locator: Locator) -> dict[str, float] | None:
    """Auto-wait à la Playwright: espera o elemento ficar visível/estável antes de agir."""
    for _ in range(4):
        with contextlib.suppress(PlaywrightError, TimeoutError):
            await locator.scroll_into_view_if_needed(timeout=1_500)
        with contextlib.suppress(PlaywrightError, TimeoutError):
            box = await locator.bounding_box(timeout=1_500)
            if box is not None and box["width"] >= 2 and box["height"] >= 2:
                return dict(box)
        await asyncio.sleep(0.3)
    return None


async def aim(
    session: Any, page: Page, index: int, move: Callable[[float, float], Awaitable[None]],
) -> Locator | str:
    """Leva o mouse até o alvo e confere de novo antes do clique. Texto quando não dá para clicar."""
    for _ in range(3):
        target = await find(session, page, index)
        if target is None:
            return CHANGED
        box = await visible_box(target)
        if box is None:
            return "O elemento não está visível."
        await move(box["x"] + box["width"] / 2 + random.uniform(-2, 2),
                   box["y"] + box["height"] / 2 + random.uniform(-2, 2))
        target = await find(session, page, index)
        if target is None:
            return CHANGED
        after = await target.bounding_box(timeout=1_500)
        if after and all(abs(after[side] - box[side]) <= DRIFT for side in ("x", "y")):
            return target
    return "O elemento não parou no lugar. Espere a página terminar de mudar."


# Símbolos desenhados, tons de pele e os caracteres invisíveis que juntam um emoji.
EMOJI = re.compile("[\u200d\ufe0e\ufe0f\u20e3\u2190-\u21ff\u2300-\u27bf\u2900-\u297f\u2b00-\u2bff\U0001f000-\U0001faff]")


def content(text: str) -> str:
    """O texto como a pessoa lê. O editor pode trocar emoji por imagem e mexer em espaços, e mais nada:
    "10.00" não pode virar "1000"."""
    return " ".join(EMOJI.sub(" ", unicodedata.normalize("NFC", text)).split())


async def write(page: Page, target: Locator, text: str, *, replace: bool) -> str | None:
    """Escreve sem apertar Enter. Com `replace`, troca o que havia no campo e confere o resultado."""
    if not await target.evaluate(FOCUS_JS, timeout=GONE):
        return UNFOCUSED
    if replace:
        await page.keyboard.press("ControlOrMeta+A")
        await page.keyboard.press("Backspace")
    tag = await target.evaluate("(el) => el.tagName.toLowerCase()", timeout=GONE)
    lines = text.replace("\r\n", "\n").replace("\r", "\n").replace("\t", " ").split("\n")
    if tag == "input":
        lines = [" ".join(line for line in lines if line)]
    for number, line in enumerate(lines):
        if number:
            # Enter envia em app de mensagem: a quebra de linha nunca passa por ele.
            if tag == "textarea":
                await page.keyboard.insert_text("\n")
            else:
                await page.keyboard.press("Shift+Enter")
        if replace or len(text) > TYPED_LIMIT:
            await page.keyboard.insert_text(line)
        else:
            await page.keyboard.type(line, delay=random.uniform(45, 95))
    if not replace:
        return None
    for _ in range(5):
        if content(str(await target.evaluate(CONTENT_JS, timeout=GONE))) == content(text):
            return None
        await asyncio.sleep(0.2)
    return INCOMPLETE
