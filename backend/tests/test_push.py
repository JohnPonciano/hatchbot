"""Notificação rica: prévia legível da resposta e ícone do agente."""

from app.push import preview_text
from tests.test_agent import new_bot
from tests.test_flow import client, database, login  # noqa: F401
from tests.test_flow import pytestmark as needs_database

pytestmark = needs_database


def test_preview_text_strips_markdown_and_caps():
    assert preview_text("## Olá **mundo**\n\n- item `codigo` [link](https://x.dev)") == (
        "Olá mundo item codigo link"
    )
    long = preview_text("palavra " * 60)
    assert len(long) == 140 and long.endswith("…")


@needs_database
def test_bot_icon_endpoint_renders_png(database):  # noqa: F811
    ana = login(client())
    bot_id = new_bot(ana, "Ícone Teste")
    response = ana.get(f"/api/bots/{bot_id}/icon.png")
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png"
    assert response.content[:8] == b"\x89PNG\r\n\x1a\n"
    missing = ana.get("/api/bots/00000000-0000-4000-8000-0000000000ff/icon.png")
    assert missing.status_code == 404
