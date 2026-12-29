"""WhatsApp Web passo a passo: a IA decide para quem e o quê, este código faz o como.

deslogado → carregando → lista → conversa → campo → escrito → enviado → confirmado

Cada passagem é conferida na página. Sem certeza de quem é o destinatário, para e devolve os nomes
parecidos. O envio acontece uma única vez: sem ver o balão na conversa, o resultado é "incerto".
Os marcadores vêm do código público do WhatsApp Web, nunca de classe gerada nem de posição na tela.
"""

import asyncio
import base64
import contextlib
import re
import time
import unicodedata
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

import site_login
import targets
from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Locator, Page

HOST = "web.whatsapp.com"
STEPS = {"open_chat", "send_chat"}
# O servidor espera 60 s pela resposta. Depois de FIT não começa um envio que não daria para conferir.
BUDGET = 52.0
FIT = 34.0
READY = 22.0
CONFIRM = 15.0
PEEK = 6.0
SCREENS = 15

LIB = """
  const shown = el => {
    const box = el.getBoundingClientRect(), style = getComputedStyle(el)
    return box.width > 1 && box.height > 1 && style.visibility !== 'hidden' && style.display !== 'none'
  }
  // Emoji costuma ser imagem: o texto dela é o alt.
  const read = node => {
    if (node.nodeType === 3) return node.nodeValue
    if (node.nodeType !== 1) return ''
    if (node.tagName === 'IMG') return node.alt || ''
    if (node.tagName === 'BR') return '\\n'
    const inner = [...node.childNodes].map(read).join('')
    return /^(DIV|P|LI|BLOCKQUOTE|PRE)$/.test(node.tagName) ? '\\n' + inner + '\\n' : inner
  }
  const first = (...selectors) => {
    for (const selector of selectors) for (const el of document.querySelectorAll(selector)) if (shown(el)) return el
    return null
  }
  const FIELD = '[contenteditable="true"], input, textarea'
  const editable = el => !el ? null : el.matches(FIELD) ? el : [...el.querySelectorAll(FIELD)].find(shown) || null
  const pane = document.querySelector('#pane-side')
  const nameOf = el => {
    const full = el.matches('[title]') ? el : el.querySelector('[title]')
    return ((full && full.getAttribute('title')) || read(el).trim().split('\\n')[0]).replace(/\\s+/g, ' ').trim()
  }
  const parts = {
    search: () => editable(first('[data-testid="chat-list-search-container"]', '#side [data-testid*="search"]')) ||
      [...document.querySelectorAll('#side [contenteditable="true"], #side input')].find(el => shown(el) && !pane?.contains(el)),
    title: () => first('#main [data-testid="conversation-info-header-chat-title"]', '#main header span[title]'),
    box: () => editable(first('#main [data-testid="conversation-compose-box-input"]', '#main footer [contenteditable="true"]')),
    send: () => first('#main [data-testid="compose-btn-send"]', '#main footer button[aria-label="Enviar"]', '#main footer button[aria-label="Send"]'),
    dialog: () => first('[data-testid="confirm-popup"]', '[role="dialog"]', '[aria-modal="true"]'),
  }
"""

STATE_JS = "() => {" + LIB + """
  const dialog = parts.dialog(), title = parts.title(), box = parts.box()
  return {
    list: !!pane && shown(pane),
    login: !pane && !!first('[data-testid="link-device-qr-code"]', '[data-ref] canvas', 'canvas[aria-label]', '[data-testid="qrcode"]'),
    dialog: dialog ? read(dialog).replace(/\\s+/g, ' ').trim().slice(0, 160) : '',
    title: title ? nameOf(title) : '',
    box: !!box,
    draft: box ? ('value' in box && box.value !== undefined ? box.value : read(box)) : '',
  }
}"""

MARK_JS = "part => {" + LIB + """
  for (const old of document.querySelectorAll('[data-zw]')) old.removeAttribute('data-zw')
  const el = parts[part]()
  if (el) el.setAttribute('data-zw', part)
  return !!el
}"""

ROWS_JS = "() => {" + LIB + """
  const top = pane.getBoundingClientRect().top - pane.scrollTop
  const at = el => Math.round(el.getBoundingClientRect().top - top)
  let titles = [...pane.querySelectorAll('[data-testid="cell-frame-title"]')]
  if (!titles.length) titles = [...pane.querySelectorAll('[role="row"], [role="listitem"]')]
    .map(row => row.querySelector('span[title]')).filter(Boolean)
  const rowOf = el => el.closest('[role="row"], [role="listitem"]') || el.closest('[data-testid^="cell-frame-container"]') || el
  return {
    rows: titles.filter(shown).map(el => ({name: nameOf(el), at: at(rowOf(el))})).filter(row => row.name),
    sections: [...pane.querySelectorAll('[data-testid="section-header"]')].filter(shown)
      .map(el => ({name: read(el).trim(), at: at(el)})),
    none: !!first('#pane-side [data-testid^="search-no-chats-or-contacts"]'),
    text: read(pane).trim().length,
    end: pane.scrollTop + pane.clientHeight >= pane.scrollHeight - 2,
    height: pane.clientHeight,
  }
}"""

SCROLL_JS = "top => { const pane = document.querySelector('#pane-side'); if (pane) pane.scrollTop = top }"

# A linha só é marcada se ainda mostrar o mesmo nome no mesmo lugar da lista.
ROW_JS = "target => {" + LIB + """
  for (const old of document.querySelectorAll('[data-zw]')) old.removeAttribute('data-zw')
  const top = pane.getBoundingClientRect().top - pane.scrollTop
  for (const el of pane.querySelectorAll('[data-testid="cell-frame-title"], span[title]')) {
    const row = el.closest('[role="row"], [role="listitem"]') || el.closest('[data-testid^="cell-frame-container"]')
    if (!row || !shown(row) || nameOf(el) !== target.name) continue
    if (Math.abs(row.getBoundingClientRect().top - top - target.at) > 2) continue
    row.setAttribute('data-zw', 'row')
    return true
  }
  return false
}"""

BUBBLES_JS = "() => {" + LIB + """
  const BUBBLE = '[data-testid^="conv-msg-"], [data-id]'
  const area = document.querySelector('[data-testid="conversation-panel-messages"]') || document.querySelector('#main')
  if (!area) return []
  return [...area.querySelectorAll(BUBBLE)].filter(el => !el.parentElement.closest(BUBBLE)).slice(-60).map(el => {
    const text = el.querySelector('[data-testid~="selectable-text"], .selectable-text')
    const test = el.getAttribute('data-testid') || ''
    return {
      // "true_" é mensagem nossa e "false_" é recebida.
      id: test.startsWith('conv-msg-') ? test.slice(9) : el.getAttribute('data-id'),
      text: read(text || el),
      waiting: !!el.querySelector('[data-icon="wds-ic-status-pending"], [data-testid="wds-ic-status-pending"], [data-icon="msg-time"], [data-testid="msg-time"]'),
      failed: !!el.querySelector('[data-icon="msg-error"], [data-testid="msg-error"]'),
    }
  })
}"""

OTHER_WINDOW = re.compile(r"usar nesta janela|usar aqui|use here", re.IGNORECASE)
MESSAGES = re.compile(r"^(mensagens|messages|mensajes)$", re.IGNORECASE)
READ_MORE = re.compile(r"(…|\.\.\.)?\s*(ler mais|read more)\s*$", re.IGNORECASE)
MARKERS = re.compile(r"^\s*(?:[-*>•]|\d+[.)])\s+", re.MULTILINE)


class Stuck(Exception):
    """Parou antes de enviar. `status` diz por quê."""

    def __init__(self, status: str, message: str, names: list[str] | None = None) -> None:
        super().__init__(message)
        self.status = status
        self.names = names or []


class Interrupted(Exception):
    """A pessoa pausou ou parou o bot no meio do caminho."""


@dataclass
class Flow:
    session: Any
    page: Page
    started: float = field(default_factory=time.monotonic)
    state: str = "carregando"
    # Verdadeiro a partir do instante em que o envio pode ter saído.
    fired: bool = False
    chat: str = ""
    exact: bool = True

    def elapsed(self) -> float:
        return time.monotonic() - self.started

    def check(self) -> None:
        agent = getattr(self.session, "agent", None) or {}
        if agent.get("stopped"):
            raise Interrupted("stopped")
        if agent.get("paused"):
            raise Interrupted("paused")

    async def look(self) -> dict[str, Any]:
        return dict(await self.page.evaluate(STATE_JS))

    async def part(self, name: str, what: str) -> Locator:
        for _ in range(10):
            if await self.page.evaluate(MARK_JS, name):
                return self.page.locator(f'[data-zw="{name}"]').first
            await asyncio.sleep(0.3)
        raise Stuck("broken", f"O WhatsApp Web mudou e não achei {what}. Nada foi enviado.")


def key(name: str) -> str:
    """Quem é a pessoa. O emoji conta: "Maria 🔴" e "Maria 🟢" são duas. Só o seletor invisível de estilo sai."""
    return " ".join(re.sub("[\ufe0e\ufe0f]", "", unicodedata.normalize("NFC", name)).split()).casefold()


def words(name: str) -> list[str]:
    plain = "".join(c for c in unicodedata.normalize("NFD", name) if not unicodedata.combining(c))
    return re.findall(r"\w+", plain.casefold())


def choose(to: str, rows: list[dict[str, Any]]) -> tuple[dict[str, Any], bool]:
    """A conversa pedida e se o nome é idêntico. Mais de uma possível, ou nenhuma, para."""
    same = [row for row in rows if key(row["name"]) == key(to)]
    if len(same) == 1:
        return same[0], True
    digits = re.sub(r"\D", "", to)
    if same:
        found = same
    elif len(digits) >= 8 and not re.search(r"[^\W\d_]", to):
        found = rows
    else:
        wanted = words(to)
        found = [row for row in rows if wanted and all(
            any(word.startswith(part) for word in words(row["name"])) for part in wanted)]
    if len(found) == 1:
        return found[0], False
    names = [row["name"] for row in found][:8]
    if found:
        raise Stuck("ambiguous", f"Achei {len(found)} conversas para “{to}” e não escolhi nenhuma.", names)
    raise Stuck("not_found", f"Não achei nenhuma conversa com “{to}”.")


async def ready(flow: Flow) -> dict[str, Any]:
    escaped = False
    while True:
        flow.check()
        now = await flow.look()
        if now["dialog"]:
            if OTHER_WINDOW.search(now["dialog"]):
                raise Stuck("other_window", "O WhatsApp está aberto em outra janela deste navegador.")
            if escaped:
                raise Stuck("dialog", f"Um aviso do WhatsApp está na frente: “{now['dialog']}”.")
            escaped = True
            await flow.page.keyboard.press("Escape")
        elif now["login"]:
            flow.state = "deslogado"
            raise Stuck("login", "O WhatsApp está desconectado. Leia o QR code para eu continuar.")
        elif now["list"]:
            flow.state = "conversa" if now["title"] else "lista"
            return now
        if flow.elapsed() > READY:
            raise Stuck("loading", "O WhatsApp ainda está carregando.")
        await asyncio.sleep(0.5)


async def results(flow: Flow) -> list[dict[str, Any]]:
    """Conversas e contatos da busca, de cima até o fim, sem a parte de mensagens."""
    page = flow.page
    await page.evaluate(SCROLL_JS, 0)
    # A lista muda enquanto a busca roda: espera ela ficar igual duas vezes.
    started, before = time.monotonic(), None
    while True:
        await asyncio.sleep(0.5)
        view = await page.evaluate(ROWS_JS)
        waited = time.monotonic() - started
        if waited >= 1.4 and view == before and (view["rows"] or view["none"] or waited >= 4) or waited >= 8:
            break
        before = view
    if not view["rows"] and not view["none"] and view["text"] > 80:
        raise Stuck("broken", "O WhatsApp Web mudou e não consegui ler o resultado da busca.")
    rows: dict[int, dict[str, Any]] = {}
    top = 0
    for _ in range(SCREENS):
        flow.check()
        limit = min((item["at"] for item in view["sections"] if MESSAGES.match(item["name"])), default=None)
        rows.update({row["at"]: row for row in view["rows"] if limit is None or row["at"] < limit})
        if view["end"] or limit is not None:
            return [rows[at] for at in sorted(rows)]
        top += max(100, int(view["height"] * 0.8))
        await page.evaluate(SCROLL_JS, top)
        await asyncio.sleep(0.3)
        view = await page.evaluate(ROWS_JS)
    raise Stuck("ambiguous", "A busca trouxe conversas demais. Preciso do nome completo.",
                [rows[at]["name"] for at in sorted(rows)][:8])


async def open_chat(flow: Flow, to: str) -> None:
    """Abre pela busca e só termina quando o cabeçalho mostra a pessoa certa."""
    now = await ready(flow)
    if not to:
        if not now["title"]:
            raise Stuck("no_chat", "Nenhuma conversa está aberta.")
        flow.chat = now["title"]
        return
    search = await flow.part("search", "o campo de busca")
    if problem := await targets.write(flow.page, search, to, replace=True):
        raise Stuck("broken", f"Não consegui usar a busca do WhatsApp. {problem}")
    try:
        row, flow.exact = choose(to, await results(flow))
        await flow.page.evaluate(SCROLL_JS, max(0, row["at"] - 150))
        await asyncio.sleep(0.3)
        flow.check()
        if not await flow.page.evaluate(ROW_JS, row):
            raise Stuck("changed", "A lista mudou antes de eu abrir a conversa.")
        await flow.page.locator('[data-zw="row"]').first.click(timeout=4_000)
        for _ in range(16):
            await asyncio.sleep(0.5)
            now = await flow.look()
            if now["title"] and key(now["title"]) == key(row["name"]):
                flow.chat, flow.state = now["title"], "conversa"
                await clear(flow)
                return
        if not now["title"]:
            raise Stuck("broken", "Abri a conversa, mas não achei o nome dela no topo.")
        raise Stuck("changed", f"Abriu “{now['title']}” em vez de “{row['name']}”. Nada foi enviado.")
    except Stuck:
        await clear(flow)
        raise


async def peek(flow: Flow) -> dict[str, Any] | None:
    """O que basta para saber se o cliente respondeu. None: não deu para ter certeza de quem escreveu o quê."""
    bubbles: list[dict[str, Any]] = []
    before, started = None, time.monotonic()
    # As mensagens chegam depois do nome no topo: espera a conversa ficar igual duas vezes.
    while time.monotonic() - started < PEEK:
        flow.check()
        await asyncio.sleep(0.5)
        bubbles = await flow.page.evaluate(BUBBLES_JS)
        if bubbles and bubbles == before:
            break
        before = bubbles
    known = [item for item in bubbles if str(item["id"] or "").startswith(("true_", "false_"))]
    if bubbles and not known or key((await flow.look())["title"]) != key(flow.chat):
        return None
    received = [item for item in known if item["id"].startswith("false_")]
    ours = max((number for number, item in enumerate(known) if item["id"].startswith("true_")), default=-1)
    return {"empty": not bubbles, "inbound": received[-1]["id"] if received else "",
            "waiting": [item["text"].strip()[:300] for item in known[ours + 1:]][-5:]}


async def clear(flow: Flow) -> None:
    """Devolve a lista inteira para quem olhar a tela depois."""
    with contextlib.suppress(PlaywrightError, TimeoutError, Stuck):
        await targets.write(flow.page, await flow.part("search", "a busca"), "", replace=True)


def letters(text: str) -> str:
    """Só letras e números: o balão mostra *negrito*, listas e links sem os símbolos digitados."""
    plain = targets.content(MARKERS.sub("", READ_MORE.sub("", text)))
    return "".join(re.findall(r"[^\W_]+", plain)).casefold()


def same_text(bubble: str, text: str) -> bool:
    seen, wanted = letters(bubble), letters(text)
    if seen == wanted:
        return True
    if READ_MORE.search(bubble):
        return len(seen) >= 200 and wanted.startswith(seen)
    # O horário pode vir colado quando o texto não tem marcador próprio.
    return bool(wanted) and seen.startswith(wanted) and re.fullmatch(r"\d{3,4}([ap]m)?", seen[len(wanted):]) is not None


async def confirm(flow: Flow, text: str, known: list[str]) -> tuple[str, str]:
    """Procura o balão novo, abaixo dos que já existiam, com o campo vazio."""
    deadline = time.monotonic() + CONFIRM
    seen, waiting = set(known), False
    while time.monotonic() < deadline and flow.elapsed() < BUDGET - 3:
        await asyncio.sleep(0.4)
        with contextlib.suppress(PlaywrightError):
            now = await flow.look()
            bubbles = await flow.page.evaluate(BUBBLES_JS)
            last = max((number for number, item in enumerate(bubbles) if item["id"] in seen), default=-1)
            mine = next((item for item in bubbles[last + 1:] if not item["id"].startswith("false_")
                         and same_text(item["text"], text)), None)
            if mine is None or targets.content(now["draft"]) or key(now["title"]) != key(flow.chat):
                continue
            if mine["failed"]:
                return "uncertain", "O WhatsApp mostrou um erro no balão."
            if not mine["waiting"]:
                flow.state = "confirmado"
                return "sent", ""
            waiting = True
    if waiting:
        return "pending", "O balão está na conversa, mas o WhatsApp ainda não entregou."
    return "uncertain", "Não vi o balão aparecer na conversa."


async def send(flow: Flow, to: str, text: str) -> tuple[str, str]:
    now = await ready(flow)
    if key(now["title"]) == key(to):
        flow.chat = now["title"]
    else:
        await open_chat(flow, to)
        if not flow.exact:
            raise Stuck("changed", f"Não achei mais uma conversa chamada exatamente “{to}”. Nada foi enviado.")
    if not (await flow.look())["box"]:
        await asyncio.sleep(1)
        if not (await flow.look())["box"]:
            raise Stuck("closed", f"A conversa com {flow.chat} não tem campo de mensagem agora.")
    box = await flow.part("box", "o campo de mensagem")
    flow.state = "campo"
    try:
        problem = await targets.write(flow.page, box, text, replace=True)
    except PlaywrightError as exc:
        raise Stuck("changed", "A conversa mudou enquanto eu escrevia. Nada foi enviado.") from exc
    if problem:
        raise Stuck("unwritten", problem)
    flow.state = "escrito"
    known = [item["id"] for item in await flow.page.evaluate(BUBBLES_JS)]
    button = None
    for _ in range(8):
        if await flow.page.evaluate(MARK_JS, "send"):
            button = flow.page.locator('[data-zw="send"]').first
            if await button.is_enabled(timeout=1_000):
                break
        await asyncio.sleep(0.3)
    # Última conferência, já com tudo pronto: a pessoa pode ter trocado de conversa ou assumido.
    now = await flow.look()
    flow.check()
    if key(now["title"]) != key(to) or targets.content(now["draft"]) != targets.content(text):
        raise Stuck("changed", "A conversa ou o texto mudou antes do envio. Nada foi enviado.")
    if flow.elapsed() > FIT:
        raise Stuck("slow", "O WhatsApp está lento demais agora. Nada foi enviado.")
    flow.fired = True
    flow.state = "enviado"
    if button is not None:
        await button.click(timeout=4_000)
    else:
        await box.press("Enter", timeout=4_000)
    return await confirm(flow, text, known)


async def run(session: Any, step: dict[str, Any]) -> dict[str, Any]:
    """Resposta de `agent/act`: {ok, error, status, state, chat, exact, names, screenshot}."""
    page = session.page
    if page is None or page.is_closed() or urlsplit(page.url).hostname != HOST:
        return {"ok": False, "status": "elsewhere", "error": "O WhatsApp Web não está aberto nesta aba."}
    flow = Flow(session, page)
    to = " ".join(str(step.get("to") or "").split())[:120]
    text = str(step.get("text") or "")
    names: list[str] = []
    seen: dict[str, Any] | None = None
    try:
        async with asyncio.timeout(BUDGET):
            if step.get("do") == "send_chat":
                if not to or not text.strip():
                    return {"ok": False, "status": "unwritten", "error": "Falta o destinatário ou o texto."}
                status, error = await send(flow, to, text)
            else:
                await open_chat(flow, to)
                status, error = "open", ""
                if step.get("peek"):
                    seen = await peek(flow)
    except Interrupted as exc:
        return {"ok": False, str(exc): True}
    except Stuck as exc:
        status, error, names = exc.status, str(exc), exc.names
    except (PlaywrightError, TimeoutError):
        status, error = ("uncertain", "O WhatsApp parou de responder na hora do envio.") if flow.fired else (
            "slow", "O WhatsApp demorou para responder. Nada foi enviado.")
    result = {"ok": not error, "status": status, "error": error or None, "state": flow.state,
              "chat": flow.chat, "exact": flow.exact, "names": names}
    if step.get("peek"):
        result["seen"] = seen
    if status in {"broken", "dialog", "uncertain"}:
        with contextlib.suppress(PlaywrightError, TimeoutError):
            shot = await site_login.screenshot(page, type="jpeg", quality=55, timeout=4_000)
            result["screenshot"] = base64.b64encode(shot).decode()
    return result
