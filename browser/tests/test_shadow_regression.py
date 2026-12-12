"""Regressão: data-zz velho em shadow root colidia e clicava no elemento errado.

Antes a limpeza usava document.querySelectorAll (não entra em shadow) mas o coletor atribui
índice lá dentro; após rolar/remover item, o índice reiniciava em 1 e colidia. Agora a limpeza
é recursiva (clearZz) e os índices são sempre 1..N do snapshot atual.
"""

import importlib
import sys
from pathlib import Path
from urllib.parse import quote


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
service = importlib.import_module("service")

CHROMIUM = "/opt/pw-browsers/chromium"

HTML = """<title>Lista</title>
<a href="https://example.com/a" id="light">Link claro</a>
<div id="host"></div>
<script>
  const host = document.getElementById('host');
  const root = host.attachShadow({mode: 'open'});
  root.innerHTML = '<div role="list" id="list">' +
    '<div role="listitem" class="row">Ana</div>' +
    '<div role="listitem" class="row">Bruno</div>' +
    '<div role="listitem" class="row">Carla</div></div>';
</script>"""


def _run(html: str, mutate: str | None = None):
    async def scenario():
        from playwright.async_api import async_playwright

        async with async_playwright() as playwright:
            options = {"executable_path": CHROMIUM} if Path(CHROMIUM).exists() else {}
            browser = await playwright.chromium.launch(**options)
            page = await browser.new_page()
            await page.goto("data:text/html," + quote(html))
            first = await page.evaluate(service.SNAPSHOT_JS)
            if mutate:
                await page.evaluate(mutate)
            second = await page.evaluate(service.SNAPSHOT_JS)
            # Quantos nós carregam data-zz agora (em document + shadow)?
            marked = await page.evaluate(
                "() => { const n = [document.querySelectorAll('[data-zz]').length];"
                " const walk = (r) => { for (const e of r.querySelectorAll('*'))"
                " if (e.shadowRoot) { n.push(e.shadowRoot.querySelectorAll('[data-zz]').length); walk(e.shadowRoot); } };"
                " walk(document); return n.reduce((a, b) => a + b, 0); }"
            )
            first_text = await page.locator('[data-zz="1"]').first.text_content()
            await browser.close()
            return first, second, marked, first_text

    import asyncio

    return asyncio.run(scenario())


def test_regression_shadow_indices_are_fresh_and_contiguous():
    first, second, marked, first_text = _run(HTML)
    # Shadow listitems entram no snapshot (perfuração) junto com o link claro.
    assert len(first["elements"]) >= 4
    # Após remover o primeiro item de shadow, os índices são 1..N sem sobra de data-zz velho.
    _, second, marked, first_text = _run(
        HTML, mutate="() => document.getElementById('host').shadowRoot.querySelector('.row').remove()"
    )
    indices = [e["index"] for e in second["elements"]]
    assert indices == list(range(1, len(indices) + 1))
    assert marked == len(second["elements"])
    # O índice 1 resolve para o elemento ATUAL, não para o removido.
    assert "Ana" not in (first_text or "")


def test_regression_shadow_listitem_is_clickable_target():
    first, _, _, _ = _run(HTML)
    tags = {(e["tag"], e["kind"]) for e in first["elements"]}
    assert ("div", "listitem") in tags