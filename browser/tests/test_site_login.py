"""O login digitado de verdade num Chromium: só no site certo e só num formulário de entrar."""

import asyncio
import importlib
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
service = importlib.import_module("service")
site_login = importlib.import_module("site_login")

CHROMIUM = "/opt/pw-browsers/chromium"
SENT = "<script>addEventListener('submit', e => { e.preventDefault(); window.sent = true })</script>"
FORM = SENT + """<form><input type="search" name="q"></form>
<form><label>E-mail <input type="email" id="u"></label><input type="password" id="p"><button>Entrar</button></form>"""
USER_FIRST = """<form id="f"><input name="identifier" id="u"></form><script>
document.getElementById('f').addEventListener('submit', e => { e.preventDefault()
  setTimeout(() => { document.body.innerHTML = '<input type="password" id="p">' }, 200) })</script>"""
LONELY = "<p>Confirme sua senha para apagar a conta</p><form><input type='password' id='p'><button>Apagar</button></form>"
SIGN_UP = "<form><input type='email' id='u'><input type='password' id='p'><input type='password'></form>"


def run(html, url="https://loja.example/entrar", site="loja.example"):
    async def scenario():
        from playwright.async_api import async_playwright

        async with async_playwright() as playwright:
            options = {"executable_path": CHROMIUM} if Path(CHROMIUM).exists() else {}
            browser = await playwright.chromium.launch(**options)
            page = await browser.new_page()

            async def serve(route):
                await route.fulfill(body=html, content_type="text/html; charset=utf-8")

            await page.route("**/*", serve)
            await page.goto(url)
            problem = await site_login.login(page, {"site": site, "username": "ana@x.com", "password": "segredo-1"})
            state = await page.evaluate("""() => ({user: document.querySelector('#u')?.value,
                password: document.querySelector('#p')?.value, sent: !!window.sent})""")
            # O site troca o campo para texto quando a pessoa toca em "mostrar senha".
            await page.evaluate("() => { const p = document.querySelector('#p'); if (p) p.type = 'text' }")
            seen = str(await page.evaluate(service.SNAPSHOT_JS))
            await browser.close()
            return problem, state, seen

    return asyncio.run(scenario())


def test_fills_the_login_form_and_hides_the_value():
    problem, state, seen = run(FORM)
    assert problem is None and state == {"user": "ana@x.com", "password": "segredo-1", "sent": True}
    assert "segredo-1" not in seen


def test_password_on_the_next_screen():
    problem, state, seen = run(USER_FIRST)
    assert problem is None and state["password"] == "segredo-1" and "segredo-1" not in seen


def test_screenshots_cover_a_password_the_site_shows():
    async def scenario():
        from playwright.async_api import async_playwright

        async with async_playwright() as playwright:
            options = {"executable_path": CHROMIUM} if Path(CHROMIUM).exists() else {}
            browser = await playwright.chromium.launch(**options)
            page = await browser.new_page()
            shots = []
            for secret in ("segredo-1", "outra-senha"):
                await page.set_content("<input id='p' type='password' style='caret-color:transparent'>")
                await site_login.fill_password(await page.query_selector("#p"), secret)
                await page.evaluate("() => { document.querySelector('#p').type = 'text' }")
                shots.append((await site_login.screenshot(page), await page.screenshot()))
            await browser.close()
            return shots

    (covered, shown), (other_covered, other_shown) = asyncio.run(scenario())
    # Senhas diferentes: a captura comum muda, a coberta não.
    assert shown != other_shown and covered == other_covered


@pytest.mark.parametrize(("html", "url"), [
    (LONELY, "https://loja.example/conta"), (SIGN_UP, "https://loja.example/cadastro"),
    (FORM, "https://loja.example.golpe.net/entrar"), (FORM, "http://loja.example/entrar"),
])
def test_refuses_any_other_page(html, url):
    problem, state, _ = run(html, url)
    assert problem and not state["password"] and "segredo-1" not in problem
