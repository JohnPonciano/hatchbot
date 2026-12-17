"""Cursor visível: overlay injetado segue os mousemove reais do agente e da pessoa."""

import asyncio

import service


class FakePage:
    def __init__(self):
        self.scripts = []

    async def evaluate(self, script):
        self.scripts.append(script)


def test_ensure_cursor_injects_shadow_overlay_once_per_page():
    page = FakePage()
    asyncio.run(service.ensure_cursor(page))
    assert len(page.scripts) == 1
    script = page.scripts[0]
    assert "zaizai-cursor-host" in script
    assert "attachShadow" in script
    assert "mousemove" in script
    # Idempotente: a guarda por id impede duplicar em cada passo do agente.
    assert "getElementById('zaizai-cursor-host')" in script
