"""O bot só age no alvo que leu, e escrever nunca envia sozinho."""

import asyncio
import importlib
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
service = importlib.import_module("service")
targets = importlib.import_module("targets")

CHROMIUM = "/opt/pw-browsers/chromium"
WHATSAPP = (Path(__file__).parent / "fixtures" / "whatsapp.html").read_text()
NEWS = """() => {
  chats.unshift({name: 'Cobrança Fulano', time: '10:59', last: 'nova'})
  const maria = chats.find(chat => chat.name === 'Maria Silva')
  maria.last = 'chegou outra'
  render()
}"""


def drive(scenario, html=WHATSAPP):
    async def run():
        from playwright.async_api import async_playwright

        async with async_playwright() as playwright:
            options = {"executable_path": CHROMIUM} if Path(CHROMIUM).exists() else {}
            browser = await playwright.chromium.launch(**options)
            page = await browser.new_page(viewport=service.VIEWPORT)
            await page.route("**/*", lambda route: route.fulfill(body=html, content_type="text/html"))
            await page.goto("https://web.whatsapp.com/" if html is WHATSAPP else "https://loja.example/")
            session = SimpleNamespace(page=page, last_elements=[], want_look=False, mouse=(640, 400))
            try:
                return await scenario(page, session)
            finally:
                await browser.close()

    return asyncio.run(run())


async def index(session, label):
    page = await service.snapshot(session)
    assert all("within" not in item for item in page["elements"])
    return next(item["index"] for item in page["elements"] if label in item["label"])


async def open_chat(page, session):
    assert await service.act(session, {"do": "click", "index": await index(session, "Maria Silva")}) is None
    assert await page.evaluate("opened") == "Maria Silva"


def test_new_message_before_the_click_never_opens_someone_else():
    async def scenario(page, session):
        maria = await index(session, "Maria Silva")
        await page.evaluate(NEWS)
        assert await service.act(session, {"do": "click", "index": maria}) == targets.CHANGED
        assert await page.evaluate("opened") is None
        # Relendo a página, acha a pessoa certa.
        await open_chat(page, session)

    drive(scenario)


def test_list_that_moves_while_the_mouse_travels_is_noticed():
    async def scenario(page, session):
        maria = await index(session, "Maria Silva")

        async def move(x, y):
            await page.evaluate(NEWS)

        assert await targets.aim(session, page, maria, move) == targets.CHANGED

    drive(scenario)


def test_line_breaks_never_send_and_the_text_arrives_whole():
    text = "Oi Maria!\nSeu pedido chegou 😀\nPode retirar hoje."

    async def scenario(page, session):
        await open_chat(page, session)
        for replace in (False, True):
            box = await index(session, "Digite uma mensagem")
            await page.evaluate("document.getElementById('box').textContent = ''")
            step = {"do": "type", "index": box, "text": text, "submit": False, "replace": replace}
            assert await service.act(session, step) is None
            assert await page.evaluate("sent") == []
            assert await page.evaluate("document.getElementById('box').innerText") == text
        box = await index(session, "Digite uma mensagem")
        assert await service.act(session, {**step, "index": box, "submit": True}) is None
        assert await page.evaluate("sent") == [{"to": "Maria Silva", "text": text}]

    drive(scenario)


def test_forgotten_draft_does_not_go_with_the_approved_text():
    async def scenario(page, session):
        await open_chat(page, session)
        await page.evaluate("document.getElementById('box').textContent = 'rascunho antigo'")
        box = await index(session, "Digite uma mensagem")
        await service.act(session, {"do": "type", "index": box, "text": "Oi!", "submit": True, "replace": True})
        assert [item["text"] for item in await page.evaluate("sent")] == ["Oi!"]

    drive(scenario)


def test_field_that_refuses_part_of_the_text_does_not_send():
    async def scenario(page, session):
        await open_chat(page, session)
        await page.evaluate("""() => { const box = document.getElementById('box')
          box.oninput = () => { if (box.innerText.length > 5) box.textContent = box.innerText.slice(0, 5) } }""")
        box = await index(session, "Digite uma mensagem")
        step = {"do": "type", "index": box, "text": "Seu pedido chegou", "submit": True, "replace": True}
        assert await service.act(session, step) == targets.INCOMPLETE
        assert await page.evaluate("sent") == []

    drive(scenario)


def test_price_that_loses_the_dot_does_not_send():
    async def scenario(page, session):
        await open_chat(page, session)
        await page.evaluate("""() => { const box = document.getElementById('box')
          box.oninput = () => { if (/[.]/.test(box.innerText)) box.textContent = box.innerText.replace(/[.]/g, '') } }""")
        box = await index(session, "Digite uma mensagem")
        step = {"do": "type", "index": box, "text": "Total: 10.00", "submit": True, "replace": True}
        assert await service.act(session, step) == targets.INCOMPLETE
        assert await page.evaluate("sent") == []

    drive(scenario)


def test_only_emoji_and_spacing_may_differ():
    same, text = targets.content, "Oi, João! 😀\nR$ 1.234,56 às 10:30 👍🏽"
    assert same("Oi, João!\u00a0\n\nR$ 1.234,56 às 10:30") == same(text)
    for other in ("Oi João!\nR$ 1.234,56 às 10:30", "Oi, João!\nR$ 123456 às 10:30", "Oi, Joao!\nR$ 1.234,56 às 10:30",
                  "Oi, João!\nR$ 1.234,56 às 1030", "Oi, João!\n1.234,56 às 10:30"):
        assert same(other) != same(text)


def test_equal_buttons_are_told_apart_by_their_row():
    html = """<ul><li>Ana <button>Abrir</button></li><li>Bia <button>Abrir</button></li></ul>
      <script>window.hit = null; const wire = () => document.querySelectorAll('button').forEach(
        button => button.onclick = () => { hit = button.parentElement.firstChild.data.trim() }); wire()</script>"""

    async def scenario(page, session):
        await service.snapshot(session)
        # Redesenhou tudo em outra ordem: o botão da Bia continua sendo o da Bia.
        await page.evaluate("""() => { document.querySelector('ul').innerHTML =
          '<li>Bia <button>Abrir</button></li><li>Ana <button>Abrir</button></li>'; wire() }""")
        bia = next(item["index"] for item in session.last_elements
                   if item["tag"] == "button" and item["within"].startswith("Bia"))
        assert await service.act(session, {"do": "click", "index": bia}) is None
        assert await page.evaluate("hit") == "Bia"

    drive(scenario, html)


def test_input_textarea_and_password_still_accept_text():
    html = """<form onsubmit="window.gone = true; return false"><input aria-label="Nome">
      <textarea aria-label="Recado"></textarea><input type="password"></form>"""

    async def scenario(page, session):
        for label, text, expected in (("Nome", "Ana\nMaria", "Ana Maria"), ("Recado", "a\nb", "a\nb"),
                                      ("senha", "x1", "x1")):
            step = {"do": "type", "index": await index(session, label), "text": text}
            assert await service.act(session, step) is None
            assert expected in await page.evaluate("[...document.querySelectorAll('input,textarea')].map(e => e.value)")
        assert not await page.evaluate("window.gone")

    drive(scenario, html)
