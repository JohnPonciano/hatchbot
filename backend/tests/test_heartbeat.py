"""Healthcheck dos workers: a marca só fica recente com o banco respondendo."""

import time

from app import heartbeat


def test_heartbeat_marks_only_when_the_database_answers(database, monkeypatch, tmp_path):  # noqa: F811
    monkeypatch.setattr(heartbeat, "FILE", tmp_path / "beat")
    assert not heartbeat.healthy()
    assert heartbeat.beat_once() and heartbeat.healthy()
    (tmp_path / "beat").write_text(str(time.time() - 300))
    assert not heartbeat.healthy()
    monkeypatch.setenv("DATABASE_URL", "postgresql://ninguem@127.0.0.1:1/nada?connect_timeout=1")
    assert not heartbeat.beat_once() and not heartbeat.healthy()
