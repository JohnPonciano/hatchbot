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


ENTER = """<form id="f"><input aria-label="Telefone, usuário ou e-mail" id="u"><input type="password" id="p"><button>Entrar</button></form><script>
document.getElementById('f').addEventListener('submit', e => { e.preventDefault()
  if (document.getElementById('p').value === 'certa')
    document.body.innerHTML = '<input id="c" autocomplete="one-time-code" inputmode="numeric" placeholder="Código">' })</script>"""


def visit(html, work, url="https://loja.example/conta"):
    """Abre a página servida aqui mesmo e entrega para o teste."""
    async def scenario():
        from playwright.async_api import async_playwright

        async with async_playwright() as playwright:
            options = {"executable_path": CHROMIUM} if Path(CHROMIUM).exists() else {}
            browser = await playwright.chromium.launch(**options)
            page = await browser.new_page()
            await page.route("**/*", lambda route: route.fulfill(body=html, content_type="text/html; charset=utf-8"))
            await page.goto(url)
            result = await work(page)
            await browser.close()
            return result

    return asyncio.run(scenario())


@pytest.mark.parametrize("html, url, site", [
    (ENTER, "https://loja.example/conta", "loja.example"),
    (USER_FIRST, "https://loja.example/login", "loja.example"),
    (USER_FIRST, "https://loja.example/novidades", None),
    (SIGN_UP, "https://loja.example/login", None),
    (LONELY, "https://loja.example/conta", None),
    (ENTER, "http://loja.example/conta", None),
    ("<p>Oi</p>", "https://loja.example/login", None),
])
def test_offers_the_box_only_on_a_login_form(html, url, site):
    assert visit(html, site_login.look, url)["site"] == site


def test_tells_which_field_was_touched_but_never_its_value():
    async def work(page):
        await page.fill("#u", "ana@x.com")
        user = await site_login.look(page)
        await page.fill("#p", "segredo-1")
        return user, await site_login.look(page)

    user, password = visit(ENTER, work)
    assert user["field"] == {"label": "Telefone, usuário ou e-mail", "secret": False, "digits": False}
    assert password["field"]["secret"] is True
    assert "segredo-1" not in str(password) and "ana@x.com" not in str((user, password))


def test_says_if_the_site_took_the_login():
    async def work(page):
        step = {"site": "loja.example", "username": "ana@x.com"}
        wrong = await site_login.person_login(page, {**step, "password": "errada"}, patience=2)
        elsewhere = await site_login.person_login(page, {**step, "site": "golpe.example", "password": "certa"})
        right = await site_login.person_login(page, {**step, "password": "certa"})
        await page.focus("#c")
        return wrong, elsewhere, right, await site_login.look(page)

    wrong, elsewhere, right, code = visit(ENTER, work)
    assert wrong == {"refused": True} and "error" in elsewhere and right == {"code": "loja.example"}
    assert code == {"site": None, "code": True, "field": {"label": "Código", "secret": False, "digits": True}}


def test_viewers_hear_about_the_form_and_the_agent_keeps_quiet():
    async def work(page):
        session = service.Session("b", page.context)
        session.page = page
        queue = asyncio.Queue(maxsize=4)
        session.viewers.add(queue)
        task = asyncio.create_task(session.notice())
        seen = service.json.loads(await asyncio.wait_for(queue.get(), 5))
        session.agent = {"paused": False}
        quiet = service.json.loads(await asyncio.wait_for(queue.get(), 5))
        session.viewers.clear()
        await asyncio.wait_for(task, 5)
        return seen, quiet

    seen, quiet = visit(ENTER, work)
    assert seen["type"] == "form" and seen["site"] == "loja.example" and quiet["site"] is None


CODE = """<form><input id="c" name="verificationCode" aria-label="Código de segurança"><button>Ok</button></form><script>
document.querySelector('form').addEventListener('submit', e => { e.preventDefault()
  if (document.getElementById('c').value === '123456') document.body.innerHTML = '<p>Bem-vindo</p>' })</script>"""
BOXES = """<div id="r">""" + "<input maxlength=1 size=1 aria-label='Dígito do código'>" * 6 + """</div><script>
const all = [...document.querySelectorAll('input')]
all.forEach((el, i) => el.addEventListener('input', () => { if (all[i + 1]) all[i + 1].focus()
  if (all.map(x => x.value).join('') === '123456') document.body.innerHTML = '<p>Bem-vindo</p>' }))</script>"""


NUMBER = CODE.replace('name="verificationCode" aria-label="Código de segurança"', 'type="number" autocomplete="one-time-code"')
# Só a primeira caixinha diz o que é, como em muitos sites.
SPARSE = BOXES.replace("maxlength=1 size=1 aria-label='Dígito do código'>", "maxlength=1 size=1>").replace(
    '<div id="r"><input', "<div id='r'><input aria-label='Código'")


@pytest.mark.parametrize("html", [CODE, NUMBER, BOXES, SPARSE])
def test_types_the_code_only_where_it_was_asked(html):
    async def work(page):
        step = {"site": "loja.example", "code": "123456"}
        elsewhere = await site_login.person_code(page, {**step, "site": "golpe.example"})
        wrong = await site_login.person_code(page, {**step, "code": "000000"})
        return elsewhere, wrong, await site_login.person_code(page, step), await site_login.person_code(page, step)

    elsewhere, wrong, right, gone = visit(html, work, "https://loja.example/login/two_factor")
    assert elsewhere == {"expired": True} == gone
    assert wrong == {"code": "loja.example", "refused": True}
    # A página não mudou de endereço neste teste: a tela diz que pode faltar uma confirmação, em vez de cantar vitória.
    assert right == {"held": True}


def test_a_postal_code_or_coupon_is_not_a_login_code():
    html = "<form><input name='postalCode' aria-label='Código postal'><input aria-label='Código do cupom'></form>"
    assert visit(html, site_login.look)["code"] is False


def test_screenshots_cover_every_box_of_a_wrong_code():
    async def work(page):
        await site_login.person_code(page, {"site": "loja.example", "code": "000000"})
        return await page.evaluate("[...document.querySelectorAll('input')].map(el => [el.value, el.hasAttribute('data-zz-secret')])")

    assert visit(SPARSE, work, "https://loja.example/login/two_factor") == [["0", True]] * 6
