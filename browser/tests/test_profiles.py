"""Perfis dos bots: não somem por trava velha e nunca saem do volume."""

import importlib
import sys
from pathlib import Path
from uuid import uuid4

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


@pytest.fixture
def service(tmp_path, monkeypatch):
    monkeypatch.setenv("PROFILE_DIR", str(tmp_path))
    module = importlib.import_module("service")
    monkeypatch.setattr(module, "PROFILE_DIR", tmp_path)
    return module


def test_stale_locks_are_cleared_but_logins_stay(service):
    profile = service.profile_path(str(uuid4()))
    (profile / "Default").mkdir(parents=True)
    (profile / "Default" / "Cookies").write_text("login")
    (profile / "SingletonLock").symlink_to("outro-host-12345")
    (profile / "SingletonCookie").write_text("x")
    service.clear_stale_locks(profile)
    assert not (profile / "SingletonLock").is_symlink()
    assert not (profile / "SingletonCookie").exists()
    assert (profile / "Default" / "Cookies").read_text() == "login"


def test_profile_key_must_be_uuid(service):
    for bad in ("../outro", ".retired", ".trash", "a/b", ""):
        with pytest.raises(ValueError):
            service.profile_path(bad)


def test_discard_removes_only_that_bot(service, tmp_path):
    mine, other = str(uuid4()), str(uuid4())
    for key in (mine, other):
        (service.profile_path(key) / "Default").mkdir(parents=True)
    service.discard_profile(mine)
    assert not service.profile_path(mine).exists()
    assert service.profile_path(other).is_dir()
    assert not any((tmp_path / ".trash").iterdir())


def test_leftover_trash_is_never_reopened(service, tmp_path):
    (tmp_path / ".trash" / "meio-apagado").mkdir(parents=True)
    service.empty_trash()
    assert not any((tmp_path / ".trash").iterdir())


def test_only_web_addresses_open(service):
    for url in ("file:///profiles/x/Default/Cookies", "chrome://settings", "view-source:https://a.com",
                "http://localhost:8000", "https://api/x"):
        assert service.normalize_url(url) is None
    # Sem "://" vira busca, nunca um script.
    assert service.normalize_url("javascript:alert(1)").startswith("https://www.google.com/search?q=")
    assert service.normalize_url("exemplo.com.br") == "https://exemplo.com.br"
