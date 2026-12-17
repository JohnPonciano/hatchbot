"""Cursor visível: overlay injetado segue os mousemove reais do agente e da pessoa."""

import asyncio

import service


class FakePage:
    def __init__(self):
        self.scripts = []

    async def evaluate(self, script):
        self.scripts.append(script)


def test_adopt_legacy_profile_copies_only_into_empty_profile(tmp_path, monkeypatch):
    legacy_root = tmp_path / "legacy"
    legacy = legacy_root / "bot-1"
    legacy.mkdir(parents=True)
    (legacy / "Cookies").write_text("login")
    profile = tmp_path / "profiles" / "bot-1"
    monkeypatch.setattr(service, "LEGACY_PROFILE_ROOT", legacy_root)

    service.adopt_legacy_profile(profile)
    assert (profile / "Cookies").read_text() == "login"

    # Perfil já preenchido nunca é sobrescrito pela cópia legada.
    (profile / "Cookies").write_text("novo")
    service.adopt_legacy_profile(profile)
    assert (profile / "Cookies").read_text() == "novo"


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
