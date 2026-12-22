"""Supervisor de máquinas: um container isolado por bot, sob demanda, com teto e despejo."""

import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

import supervisor


class FakeDocker:
    def __init__(self):
        self.containers = {}  # name -> {Id, Labels, Env, Binds, State.Running}
        self.volumes = set()
        self.starts = 0
        self.stops = 0
        self.broken_starts = 0

    def request(self, method, path, body=None):
        route = urlsplit(path).path
        parts = [part for part in route.split("/") if part]
        if method == "GET" and parts[:2] == ["containers", "json"]:
            return 200, [
                {"Id": c["Id"], "Labels": c["Labels"],
                 "State": "running" if c["Running"] else "exited"}
                for c in self.containers.values()
            ]
        if method == "POST" and parts[:2] == ["containers", "create"]:
            name = dict(part.split("=", 1) for part in urlsplit(path).query.split("&") if "=" in part)["name"]
            container = {
                "Id": f"id-{name}", "Labels": body["Labels"], "Env": body["Env"],
                "Binds": body["HostConfig"]["Binds"], "Running": False, "Image": body["Image"],
            }
            self.containers[name] = container
            return 201, {"Id": container["Id"]}
        if method == "GET" and len(parts) == 3 and parts[0] == "containers" and parts[2] == "json":
            key = parts[1]
            found = self.containers.get(key) or next(
                (c for c in self.containers.values() if c["Id"] == key), None)
            if found is None:
                return 404, {}
            return 200, {"Id": found["Id"], "Image": found["Image"], "State": {"Running": found["Running"]}}
        if method == "POST" and len(parts) == 3 and parts[0] == "containers" and parts[2] == "start":
            self.starts += 1
            if self.broken_starts:
                self.broken_starts -= 1
                return 404, {"message": "network not found"}
            self._by_id(parts[1])["Running"] = True
            return 204, {}
        if method == "POST" and len(parts) == 3 and parts[0] == "containers" and parts[2] == "stop":
            self.stops += 1
            self._by_id(parts[1])["Running"] = False
            return 204, {}
        if method == "DELETE" and len(parts) == 2 and parts[0] == "containers":
            self.containers = {n: c for n, c in self.containers.items() if c["Id"] != parts[1]}
            return 204, {}
        if method == "GET" and parts == ["volumes"]:
            return 200, {"Volumes": [{"Name": name} for name in sorted(self.volumes)]}
        if method == "POST" and parts == ["volumes", "create"]:
            self.volumes.add(body["Name"])
            return 201, {"Name": body["Name"]}
        if method == "DELETE" and len(parts) == 2 and parts[0] == "volumes":
            self.volumes.discard(parts[1])
            return 204, {}
        return 404, {}

    def _by_id(self, container_id):
        return next(c for c in self.containers.values() if c["Id"] == container_id)


# Guardada antes de a fixture trocá-la: os contêineres falsos não abrem porta.
wait_ready = supervisor._wait_ready


@pytest.fixture
def fake(monkeypatch):
    docker = FakeDocker()
    monkeypatch.setattr(supervisor, "_wait_ready", lambda name: None)
    monkeypatch.setattr(supervisor, "client", docker)
    monkeypatch.setattr(supervisor, "_image_cache", "img-test")
    monkeypatch.setattr(supervisor, "_network_cache", "proj_browser")
    monkeypatch.setenv("BROWSER_TOKEN", "mestre-seguro")
    supervisor._last_seen.clear()
    return docker


BOT_A = "11111111-1111-4111-8111-111111111111"
BOT_B = "22222222-2222-4222-8222-222222222222"


def test_ensure_creates_isolated_machine_with_derived_token(fake):
    result = supervisor.ensure_machine(BOT_A)
    assert result["url"] == f"http://ai-{BOT_A.replace('-', '')[:12]}:9000"
    assert len(fake.containers) == 1
    container = next(iter(fake.containers.values()))
    assert container["Running"] is True
    assert f"BROWSER_TOKEN={supervisor.machine_token(BOT_A)}" in container["Env"]
    assert container["Binds"] == [f"zaizai-profiles-{BOT_A}:/profiles"]
    assert f"zaizai-profiles-{BOT_A}" in fake.volumes

    # Segunda chamada: mesma máquina, só re-liga/toca — sem criar outra.
    supervisor.ensure_machine(BOT_A)
    assert len(fake.containers) == 1


def test_cap_evicts_oldest_idle_machine(fake, monkeypatch):
    monkeypatch.setattr(supervisor, "MAX_MACHINES", 1)
    supervisor.ensure_machine(BOT_A)
    with pytest.raises(Exception) as caught:
        supervisor.ensure_machine(BOT_B)
    assert caught.value.status_code == 503
    # A máquina A envelhece: vira despejo para a B subir.
    supervisor._last_seen[BOT_A] = time.monotonic() - 3600
    supervisor.ensure_machine(BOT_B)
    states = {name: c["Running"] for name, c in fake.containers.items()}
    assert states[supervisor.machine_name(BOT_B)] is True
    assert states[supervisor.machine_name(BOT_A)] is False


def test_ensure_binds_legacy_profiles_read_only_when_present(fake):
    fake.volumes.add("proj_browser-profiles")
    supervisor.ensure_machine(BOT_A)
    container = next(iter(fake.containers.values()))
    assert "proj_browser-profiles:/legacy-profiles:ro" in container["Binds"]
    assert "LEGACY_PROFILE_ROOT=/legacy-profiles" in container["Env"]


def test_delete_retire_removes_container_and_volume(fake):
    supervisor.ensure_machine(BOT_A)
    supervisor.remove_machine(BOT_A)
    assert not fake.containers
    assert f"zaizai-profiles-{BOT_A}" in fake.volumes
    supervisor.ensure_machine(BOT_A)
    supervisor.remove_machine(BOT_A, retire=True)
    assert f"zaizai-profiles-{BOT_A}" not in fake.volumes


def test_http_auth_and_status(fake):
    client = TestClient(supervisor.app)
    assert client.post(f"/machines/{BOT_A}/ensure").status_code == 401
    headers = {"X-Supervisor-Token": "mestre-seguro"}
    created = client.post(f"/machines/{BOT_A}/ensure", headers=headers)
    assert created.status_code == 200
    status = client.get(f"/machines/{BOT_A}", headers=headers)
    assert status.json()["running"] is True
    health = client.get("/health").json()
    assert health["machines"] == 1 and health["max"] >= 1


def test_ensure_waits_until_the_browser_answers(monkeypatch):
    """O Docker diz "ligado" antes de o serviço abrir a porta; o bot não pode receber a máquina antes."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    monkeypatch.setattr(supervisor, "MACHINE_PORT", port)

    class Health(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()

        def log_message(self, *args):
            pass

    ready = []

    def boot():
        time.sleep(0.8)
        server = HTTPServer(("127.0.0.1", port), Health)
        ready.append(time.monotonic())
        server.handle_request()
        server.server_close()

    thread = threading.Thread(target=boot)
    thread.start()
    wait_ready("127.0.0.1")
    assert ready and time.monotonic() >= ready[0]
    thread.join()

    monkeypatch.setattr(supervisor, "READY_SECONDS", 0.2)
    with pytest.raises(HTTPException) as late:
        wait_ready("127.0.0.1")
    assert late.value.status_code == 504


def test_ensure_waits_even_when_already_marked_running(fake, monkeypatch):
    waited = []
    monkeypatch.setattr(supervisor, "_wait_ready", waited.append)
    supervisor.ensure_machine(BOT_A)
    supervisor.ensure_machine(BOT_A)
    assert waited == [supervisor.machine_name(BOT_A)] * 2 and fake.starts == 1


def test_sleeping_machine_from_an_old_image_is_recreated_with_its_logins(fake, monkeypatch):
    monkeypatch.setattr(supervisor, "_image_cache", "sha256:old")
    supervisor.ensure_machine(BOT_A)
    name = supervisor.machine_name(BOT_A)
    monkeypatch.setattr(supervisor, "_image_cache", "sha256:new")
    # Ligada, segue trabalhando; só troca quando está dormindo.
    supervisor.ensure_machine(BOT_A)
    assert fake.containers[name]["Image"] == "sha256:old"
    fake.containers[name]["Running"] = False
    supervisor.ensure_machine(BOT_A)
    assert fake.containers[name]["Image"] == "sha256:new" and fake.containers[name]["Running"]
    assert f"zaizai-profiles-{BOT_A}:/profiles" in fake.containers[name]["Binds"]
    assert f"zaizai-profiles-{BOT_A}" in fake.volumes


def test_machine_that_does_not_start_is_recreated_once(fake):
    fake.broken_starts = 1
    assert supervisor.ensure_machine(BOT_A)["running"] and fake.starts == 2
    fake.containers.clear()
    fake.broken_starts = 2
    with pytest.raises(HTTPException) as failed:
        supervisor.ensure_machine(BOT_A)
    assert failed.value.status_code == 502


def test_backup_scripts_follow_the_supervisor_names(fake):
    """O backup acha volumes e máquinas pelo nome: mudar aqui sem mudar lá deixaria os logins de fora."""
    supervisor.ensure_machine(BOT_A)
    machine = fake.containers[supervisor.machine_name(BOT_A)]
    prefix = machine["Binds"][0].split(":")[0].removesuffix(BOT_A)
    root = Path(__file__).resolve().parents[2]
    for script in ("deploy/backup-logins.sh", "update.ps1"):
        text = (root / script).read_text(encoding="utf-8-sig")
        assert f"name={prefix}" in text and "label=zaizai.bot" in text, script
    assert "deploy/backup-logins.sh" in (root / "update.sh").read_text()
