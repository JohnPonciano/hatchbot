"""Leitura de e-mail e agenda, e o resumo da manhã sem JSON cru."""

import base64
import json
from uuid import uuid4

import httpx

from app import briefing, google_plugins, google_reads
from app.providers import ToolResult


def reader(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_calendar_period_and_search():
    seen = {}

    def handler(request):
        seen.update(request.url.params)
        return httpx.Response(200, json={"items": [
            {"summary": "Dentista", "start": {"dateTime": "2026-12-22T09:30:00-03:00"},
             "end": {"dateTime": "2026-12-22T10:00:00-03:00"}, "location": "Centro", "htmlLink": "https://x"},
            {"start": {"date": "2026-12-22"}, "end": {"date": "2026-12-23"}},
        ]})

    text = google_reads.read(reader(handler), {}, "agenda_consultar",
                             {"inicio": "2026-12-22", "fim": "2026-12-22", "busca": "dent"})
    assert seen["timeMin"] == "2026-12-22T00:00:00-03:00" and seen["timeMax"] == "2026-12-23T00:00:00-03:00"
    assert seen["q"] == "dent"
    assert google_reads.agenda_lines(text) == ["- 09:30: Dentista (Centro)", "- Dia todo: (sem título)"]


def test_mail_search_and_full_body():
    encoded = base64.urlsafe_b64encode("<p>Olá</p><style>x{}</style><div>Segue&nbsp;o boleto</div>".encode())
    searched = []

    def handler(request):
        if request.url.path.endswith("/messages"):
            searched.append(request.url.params["q"])
            return httpx.Response(200, json={"messages": [{"id": "m1"}]})
        return httpx.Response(200, json={"snippet": "Ol&#225;", "payload": {
            "headers": [{"name": "Subject", "value": "Boleto"}, {"name": "From", "value": "a@b.c"}],
            "mimeType": "multipart/mixed", "parts": [
                {"mimeType": "text/html", "body": {"data": encoded.decode().rstrip("=")}},
                {"mimeType": "application/pdf", "filename": "boleto.pdf", "body": {}}]}})

    found = json.loads(google_reads.read(reader(handler), {}, "email_consultar", {"busca": "from:ana"}))
    assert searched == ["from:ana"] and found[0]["snippet"] == "Olá"
    mail = json.loads(google_reads.read(reader(handler), {}, "email_ler", {"message_id": "m1"}))
    assert mail["body"] == "Olá\nSegue o boleto" and mail["attachments"] == ["boleto.pdf"]


def test_long_lists_stay_valid_json():
    def handler(_request):
        return httpx.Response(200, json={"items": [
            {"summary": "R" * 900, "start": {"date": "2026-12-22"}, "end": {}} for _ in range(25)]})

    text = google_reads.read(reader(handler), {}, "agenda_consultar", {})
    assert len(text) <= 7000 and 0 < len(json.loads(text)) < 25


def test_arguments():
    ok = google_plugins.drive_arguments
    assert ok("agenda_consultar", {}) and ok("email_consultar", {"busca": "is:unread"})
    assert ok("agenda_consultar", {"inicio": "2026-01-01", "fim": "2026-12-31"})
    for bad in ({"inicio": "ontem"}, {"inicio": "2026-02-02", "fim": "2026-02-01"}, {"outro": 1},
                {"inicio": "2020-01-01", "fim": "2026-01-01"}, {"busca": 3}):
        assert not ok("agenda_consultar", bad)
    assert not ok("email_ler", {}) and not ok("email_ler", {"message_id": "../x"})


def test_briefing_never_shows_raw_json(monkeypatch):
    answers = {
        "agenda_consultar": json.dumps([{"title": "Dentista", "start": "2026-12-22T09:30:00-03:00"}]),
        "tarefas_listar": json.dumps({"tasks": [
            {"id": "1", "title": f"Tarefa {n}", "scheduledDate": "2026-12-24"} for n in range(10)]}),
    }
    monkeypatch.setattr(briefing, "_first_bot_with", lambda *_args: uuid4())
    monkeypatch.setattr(briefing, "_unread_email_count", lambda *_args: 3)
    monkeypatch.setattr(briefing, "_overnight", lambda *_args: "")
    monkeypatch.setattr(google_plugins, "run", lambda _conn, _company, _user, _bot, name, arguments: ToolResult(
        server="", tool=name, arguments=arguments, result=answers[name]))
    text = briefing.compose(None, {"company_id": uuid4(), "id": uuid4()})
    assert "- 09:30: Dentista" in text and "- Tarefa 0 (até 24/12)" in text and "- e mais 2" in text
    assert "{" not in text and "[" not in text
