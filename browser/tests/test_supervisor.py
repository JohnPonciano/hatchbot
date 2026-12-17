"""Supervisor de máquinas: um container isolado por bot, sob demanda, com teto e despejo."""

import time
from urllib.parse import urlsplit

import pytest
from fastapi.testclient import TestClient

import supervisor


class FakeDocker:
    def __init__(self):
        self.containers = {}  # name -> {Id, Labels, Env, Binds, State.Running}
        self.volumes = set()
        self.starts = 0
        self.stops = 0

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
                "Binds": body["HostConfig"]["Binds"], "Running": False,
            }
            self.containers[name] = container
            return 201, {"Id": container["Id"]}
        if method == "GET" and len(parts) == 3 and parts[0] == "containers" and parts[2] == "json":
            key = parts[1]
            found = self.containers.get(key) or next(
                (c for c in self.containers.values() if c["Id"] == key), None)
            if found is None:
                return 404, {}
            return 200, {"Id": found["Id"], "State": {"Running": found["Running"]}}
        if method == "POST" and len(parts) == 3 and parts[0] == "containers" and parts[2] == "start":
            self.starts += 1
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


@pytest.fixture
def fake(monkeypatch):
    docker = FakeDocker()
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
