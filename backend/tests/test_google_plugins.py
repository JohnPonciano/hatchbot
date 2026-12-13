from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import httpx
import pytest

from app import google_plugins


def test_google_oauth_requires_complete_safe_configuration(monkeypatch):
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "client")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "secret")
    monkeypatch.setenv("GOOGLE_REDIRECT_URI", "http://example.org/api/plugins/google/callback")
    assert google_plugins.configuration() is None
    monkeypatch.setenv("GOOGLE_REDIRECT_URI", "https://example.org/elsewhere")
    assert google_plugins.configuration() is None
    monkeypatch.setenv("GOOGLE_REDIRECT_URI", "https://example.org/api/plugins/google/callback")
    assert google_plugins.configuration() == (
        "client", "secret", "https://example.org/api/plugins/google/callback",
    )


def test_google_start_uses_owner_state_and_read_only_scopes(monkeypatch):
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "client")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "secret")
    monkeypatch.setenv("GOOGLE_REDIRECT_URI", "https://example.org/api/plugins/google/callback")
    company, user = uuid4(), uuid4()

    class Connection:
        def execute(self, sql, args):
            assert "google_oauth_states" in sql
            assert args[1:] == (company, user)
            assert len(args[0]) == 64  # Hash, não o state bruto.

    url = google_plugins.start(Connection(), company, user)
    params = parse_qs(urlsplit(url).query)
    assert params["scope"][0].split() == list(google_plugins.SCOPES)
    assert params["access_type"] == ["offline"]
    assert params["redirect_uri"] == ["https://example.org/api/plugins/google/callback"]
    assert len(params["state"][0]) > 20


def test_google_callback_rejects_unknown_or_other_users_state(monkeypatch):
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "client")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "secret")
    monkeypatch.setenv("GOOGLE_REDIRECT_URI", "https://example.org/api/plugins/google/callback")

    class Connection:
        def execute(self, sql, args):
            assert "DELETE FROM google_oauth_states" in sql
            assert len(args) == 3
            return self

        def fetchone(self):
            return None

    with pytest.raises(google_plugins.GooglePluginError, match="expirada"):
        google_plugins.finish(Connection(), uuid4(), uuid4(), "unknown", "code")


def test_drive_search_is_bounded_and_escapes_the_user_query():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json={"files": [{"id": "abc123", "name": "Plano"}],
                                          "nextPageToken": "more"})

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        found = google_plugins._drive_search(client, {"Authorization": "Bearer token"}, "O'Neil\\ plan")
    assert "abc123" in found and '"has_more": true' in found
    params = parse_qs(seen[0].url.query.decode())
    assert params["q"] == ["trashed = false and (name contains 'O\\'Neil\\\\ plan' "
                           "or fullText contains 'O\\'Neil\\\\ plan')"]
    assert params["pageSize"] == ["20"]


def test_drive_reads_google_doc_as_text_and_rejects_oversized_file():
    def handler(request):
        if request.url.path.endswith("/export"):
            assert request.url.params["mimeType"] == "text/plain"
            return httpx.Response(200, content="Ata da reunião".encode())
        return httpx.Response(200, json={
            "id": "file123", "name": "Ata", "trashed": False,
            "mimeType": "application/vnd.google-apps.document",
            "webViewLink": "https://drive.google.com/file/d/file123/view",
        })

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        result = google_plugins._drive_read(client, {"Authorization": "Bearer token"}, "file123")
    assert "Ata da reunião" in result
    assert "drive.google.com" in result

    def large(request):
        return httpx.Response(200, json={"mimeType": "application/pdf", "size": 7_000_000})

    with httpx.Client(transport=httpx.MockTransport(large)) as client:
        with pytest.raises(google_plugins.GooglePluginError, match="6 MB"):
            google_plugins._drive_read(client, {}, "file123")


def test_drive_rejects_unlisted_ids_and_old_oauth_scopes(monkeypatch):
    assert not google_plugins.drive_arguments("drive_ler", {"file_id": "../../outside"})
    assert not google_plugins.drive_arguments("drive_buscar", {"query": "x", "extra": 1})
    assert google_plugins.DRIVE_SCOPE in google_plugins.SCOPES

    class Connection:
        def __init__(self):
            self.calls = 0

        def execute(self, sql, args):
            self.calls += 1
            return self

        def fetchone(self):
            return {"ok": True} if self.calls == 1 else {"drive_enabled": False}

    tools = google_plugins.specs(Connection(), uuid4(), uuid4(), uuid4())
    assert {tool.name for tool in tools} == {"agenda_consultar", "email_consultar"}
