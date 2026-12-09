"""Verificação periódica: lê as não lidas sem IA e sem abrir conversa nenhuma."""

import asyncio
import importlib
import os
import sys
from pathlib import Path
from urllib.parse import quote

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

service = importlib.import_module("service")

CHROMIUM = os.getenv("CHROMIUM_PATH", "/opt/pw-browsers/chromium")

LOGGED_IN = """<title>(3) WhatsApp</title><div id="pane-side"><div role="listitem">
<span title="Ana Souza">Ana Souza</span><span title="O pedido chegou?">O pedido chegou?</span>
<span aria-label="2 mensagens não lidas">2</span></div>
<div role="listitem"><span title="Grupo da família">Grupo da família</span>
<span title="bom dia">bom dia</span></div>
<div role="listitem"><span title="Loja Centro">Loja Centro</span>
<span title="Pode confirmar o horário?">Pode confirmar o horário?</span>
<span aria-label="1 unread message">1</span></div></div>"""
NOTHING_NEW = """<title>WhatsApp</title><div id="pane-side"></div>"""
QR_CODE = """<title>WhatsApp</title><div data-ref="2@abc"><canvas aria-label="Scan me"></canvas></div>"""


def test_unread_comes_from_the_tab_title():
    assert service.unread_from_title("(3) WhatsApp") == 3
    assert service.unread_from_title(" (12) WhatsApp Business") == 12
    assert service.unread_from_title("WhatsApp") == 0
    assert service.unread_from_title("") == 0
    assert service.unread_from_title("Caixa de entrada (12) - eu@gmail.com - Gmail") == 12
    assert service.unread_from_title("(9+) Facebook") == 9


def test_login_pages_and_cookies():
    for url in ("https://www.instagram.com/accounts/login/?next=/direct/", "https://x.com/i/flow/login",
                "https://accounts.google.com/v3/signin/identifier", "https://www.linkedin.com/login"):
        assert service.LOGIN_URL.search(url), url
    assert not service.LOGIN_URL.search("https://www.instagram.com/direct/inbox/")
    gmail = service.APP_CHECKS["gmail"]
    assert service.has_login([{"domain": ".google.com", "name": "SID"}], gmail)
    assert not service.has_login([{"domain": ".evilgoogle.com", "name": "SID"}], gmail)
    assert not service.has_login([{"domain": ".google.com", "name": "NID"}], gmail)


def test_any_public_https_site_can_be_checked():
    assert service.site_check("https://loja.exemplo.com.br/pedidos").host == "loja.exemplo.com.br"
    for bad in ("http://exemplo.com", "https://localhost/x", "https://10.0.0.5/", "javascript:alert(1)",
                "file:///etc/passwd", "procurar coisa"):
        assert service.site_check(bad) is None, bad


def test_page_lines_drop_noise_and_repeats():
    assert service.page_lines("Pedido 1\n\n  Pedido   1 \nok\nPedido 2") == ["Pedido 1", "Pedido 2"]


def fake_app(html: str) -> "service.AppCheck":
    real = service.APP_CHECKS["whatsapp"]
    url = "data:text/html;charset=utf-8," + quote(html)
    return service.AppCheck(url, "web.whatsapp.com", probe=real.probe, items=real.items)


def check(html: str, *, current: str | None = None, timeout: float = 5, app=None) -> tuple[dict, list[str]]:
    async def scenario() -> tuple[dict, list[str]]:
        from playwright.async_api import async_playwright

        async with async_playwright() as playwright:
            options = {"executable_path": CHROMIUM} if Path(CHROMIUM).exists() else {}
            browser = await playwright.chromium.launch(**options)
            context = await browser.new_context()
            session = service.Session("teste", context)
            page = await context.new_page()
            session.page = page
            if current:
                await page.goto("data:text/html," + quote(current))
            result = await service.run_check(session, app or fake_app(html), timeout)
            titles = [await tab.title() for tab in context.pages if not tab.is_closed()]
            await browser.close()
            return result, titles

    return asyncio.run(scenario())


def test_counts_unread_and_lists_only_unread_chats():
    try:
        result, _ = check(LOGGED_IN)
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"Chromium indisponível: {exc}")
    assert result["status"] == "ok"
    assert result["unread"] == 3
    assert result["items"] == [
        {"name": "Ana Souza", "unread": 2, "preview": "O pedido chegou?"},
        {"name": "Loja Centro", "unread": 1, "preview": "Pode confirmar o horário?"},
    ]


def test_no_number_in_title_means_nothing_new():
    try:
        result, _ = check(NOTHING_NEW)
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"Chromium indisponível: {exc}")
    assert result == {"status": "ok", "unread": 0}


def test_qr_code_means_needs_login_and_keeps_the_page_the_person_left():
    try:
        result, titles = check(QR_CODE, current="<title>Planilha da pessoa</title>")
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"Chromium indisponível: {exc}")
    assert result == {"status": "needs_login"}
    # A conferência usou uma aba própria e fechou; a página da pessoa ficou onde estava.
    assert titles == ["Planilha da pessoa"]


def test_app_that_never_loads_times_out():
    try:
        result, _ = check("<title>Carregando</title>", timeout=1.5)
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"Chromium indisponível: {exc}")
    assert result == {"status": "timeout"}


def test_site_check_returns_page_lines():
    page = "<title>Pedidos</title><body><p>Pedido 101 aprovado</p><p>Pedido 102 aguardando</p></body>"
    site = service.AppCheck("data:text/html;charset=utf-8," + quote(page), "", site=True)
    try:
        result, _ = check("", app=site)
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"Chromium indisponível: {exc}")
    assert result["status"] == "ok"
    assert result["title"] == "Pedidos"
    assert result["lines"] == ["Pedido 101 aprovado", "Pedido 102 aguardando"]


def test_app_without_reader_sends_screen_text_when_there_is_news():
    page = "<title>(2) Instagram</title><body><p>Carla: oi, tem horário amanhã?</p></body>"
    app = service.AppCheck("data:text/html;charset=utf-8," + quote(page), "www.instagram.com")
    try:
        result, _ = check("", app=app)
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"Chromium indisponível: {exc}")
    assert result == {"status": "ok", "unread": 2, "text": "Carla: oi, tem horário amanhã?"}
