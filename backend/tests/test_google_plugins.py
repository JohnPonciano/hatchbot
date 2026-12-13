from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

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
