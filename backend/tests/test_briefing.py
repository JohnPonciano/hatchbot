"""Briefing matinal: regra de envio, formatação e postagem única por dia."""

from datetime import date, datetime

from app import briefing
from tests.test_flow import database, login, client  # noqa: F401
from tests.test_flow import pytestmark as needs_database

pytestmark = needs_database


def test_due_on_weekday_morning_once_a_day():
    monday = date(2026, 12, 14)  # segunda
    assert briefing.due_on(None, today=monday, hour=8, weekday=0)
    assert briefing.due_on(date(2026, 12, 11), today=monday, hour=9, weekday=0)
    assert not briefing.due_on(monday, today=monday, hour=9, weekday=0)
    assert not briefing.due_on(None, today=monday, hour=7, weekday=0)
    assert not briefing.due_on(None, today=date(2026, 12, 13), hour=9, weekday=6)  # domingo


def test_format_briefing_sections():
    text = briefing.format_briefing(
        agenda="- 09:00 Reunião com a Flora", unread=12,
        tasks="- Pagar boleto", overnight="**Durante a noite:** 2 rotinas.")
    assert text.startswith("☀️ **Bom dia! Seu resumo de hoje**")
    assert "09:00 Reunião com a Flora" in text
    assert "12 não lidos" in text
    assert "Pagar boleto" in text
    empty = briefing.format_briefing(agenda="", unread=None, tasks="", overnight="")
    assert "Nada urgente" in empty


def test_send_due_posts_once_and_marks_the_day(database):  # noqa: F811
    with database() as conn:
        ana = conn.execute(
            "SELECT * FROM users WHERE email = 'ana@demo.local'").fetchone()
        assert ana["briefing_enabled"] is True
        # A empresa do seed é demo (briefing pula demo de propósito): vira real neste teste.
        conn.execute("UPDATE companies SET is_demo = false WHERE id = %s", (ana["company_id"],))
        moment = datetime(2026, 12, 14, 9, 0)  # segunda 9h (hora local tratada como naive aqui)
        sent = briefing.send_due(conn, now=moment)
        assert sent is True
        marked = conn.execute(
            "SELECT last_briefing_on FROM users WHERE id = %s", (ana["id"],)).fetchone()
        assert str(marked["last_briefing_on"]) == "2026-12-14"
        messages = conn.execute(
            """SELECT content FROM messages m JOIN conversations c ON c.id = m.conversation_id
               WHERE c.user_id = %s AND m.content LIKE '%%Bom dia%%'""",
            (ana["id"],),
        ).fetchall()
        assert messages
        # Segunda chamada no mesmo dia: nada novo.
        assert briefing.send_due(conn, now=moment) is False
