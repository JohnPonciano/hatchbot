"""App desktop: pareamento de computador, relay de comandos e status do bot."""

import time
import threading

import pytest
from starlette.websockets import WebSocketDisconnect

from app import browser as browser_module
from tests.test_agent import new_bot as plain_bot
from tests.test_flow import client, database, login  # noqa: F401
from tests.test_flow import pytestmark as needs_database


def new_bot(person, name):
    """Bot que já pode usar o computador: ele nasce desligado e a pessoa liga."""
    bot_id = plain_bot(person, name)
    assert person.post(f"/api/bots/{bot_id}/computer-access", json={"enabled": True}).status_code == 200
    return bot_id

pytestmark = needs_database


def _pair(browser, name="PC de teste"):
    created = browser.post("/api/desktop/machines", json={
        "name": name, "platform": "win32", "app_version": "0.1.0"})
    assert created.status_code == 201, created.text
    return created.json()


def test_active_route_is_shared_between_worker_and_stream(database, monkeypatch):  # noqa: F811
    from uuid import UUID

    ana = login(client())
    bot_id = UUID(new_bot(ana, "Rota compartilhada"))
    machine = _pair(ana)
    monkeypatch.setattr(browser_module, "_desktop_machine_for_bot", lambda _bot: machine["id"])
    browser_module._remember_desktop_agent(bot_id, "")
    browser_module._desktop_agent_machines.clear()  # API não tem o cache do worker.
    assert browser_module.stream_machine(bot_id) is None
    browser_module._forget_desktop_agent(bot_id)
    assert browser_module.stream_machine(bot_id) == machine["id"]
    browser_module._remember_desktop_agent(bot_id, machine["id"])
    browser_module._desktop_agent_machines.clear()
    assert browser_module.stream_machine(bot_id) == machine["id"]
    browser_module._forget_desktop_agent(bot_id)
    with database() as conn:
        assert conn.execute("SELECT count(*) AS n FROM browser_run_routes").fetchone()["n"] == 0


def test_pairing_create_list_revoke_and_limit(database):  # noqa: F811
    ana = login(client())
    first = _pair(ana, "Notebook")
    assert first["token"]
    assert first["online"] is False

    listed = ana.get("/api/desktop/machines")
    assert listed.status_code == 200, listed.text
    machines = listed.json()
    assert [m["name"] for m in machines] == ["Notebook"]
    assert "token" not in machines[0]  # token só aparece na criação

    _pair(ana, "Desktop")
    refused = ana.post("/api/desktop/machines", json={"name": "Terceiro"})
    assert refused.status_code == 409, refused.text  # plano essencial: 2 máquinas

    removed = ana.delete(f"/api/desktop/machines/{first['id']}")
    assert removed.status_code == 204, removed.text
    remaining = ana.get("/api/desktop/machines").json()
    assert [m["name"] for m in remaining] == ["Desktop"]
    assert ana.delete(f"/api/desktop/machines/{first['id']}").status_code == 404


def test_desktop_connect_rejects_bad_token(database):  # noqa: F811
    with pytest.raises(WebSocketDisconnect) as caught:
        with client().websocket_connect(
                "/api/desktop/connect", headers={"x-desktop-token": "errado"}):
            pass
    assert caught.value.code == 1008


def test_desktop_rpc_roundtrip_drives_browser_status(database):  # noqa: F811
    ana = login(client())
    machine = _pair(ana)
    bot_id = new_bot(ana, "Bot Desktop")
    browser_module._desktop_cache.clear()

    def run_in_thread(fn):
        box = {}

        def target():
            try:
                box["value"] = fn()
            except Exception as exc:  # noqa: BLE001 - repassado pela asserção abaixo
                box["error"] = exc

        thread = threading.Thread(target=target, daemon=True)
        thread.start()
        return box, thread

    with ana.websocket_connect(
            "/api/desktop/connect", headers={"x-desktop-token": machine["token"]}) as ws:
        hello = ws.receive_json()
        assert hello["kind"] == "hello" and hello["machine_id"] == machine["id"]

        listed = ana.get("/api/desktop/machines").json()
        assert listed[0]["online"] is True

        box, thread = run_in_thread(lambda: browser_module.status(bot_id))
        request = ws.receive_json()
        assert request["kind"] == "rpc" and request["method"] == "profile_status"
        ws.send_json({
            "kind": "rpc_result", "id": request["id"], "ok": True,
            "result": {"running": True, "has_profile": True,
                       "cookies": [{"name": "SID", "domain": ".google.com"}]},
        })
        thread.join(timeout=15)
        assert "error" not in box, box.get("error")
        status = box["value"]
        assert status.running is True and status.available is True
        google = next(app for app in status.apps if app.id == "google")
        assert google.connected is True

        box, thread = run_in_thread(
            lambda: browser_module.agent_start(bot_id, "Bot Desktop", "conferir e-mails"))
        request = ws.receive_json()
        assert request["method"] == "agent_start"
        assert request["params"]["goal"] == "conferir e-mails"
        ws.send_json({
            "kind": "rpc_result", "id": request["id"], "ok": True,
            "result": {"step": "Começando…"},
        })
        thread.join(timeout=15)
        assert "error" not in box, box.get("error")

        # Erro 409 do computador vira AgentBusy ("já estou usando o navegador").
        def busy_start():
            try:
                browser_module.agent_start(bot_id, "Bot Desktop", "de novo")
            except browser_module.AgentBusy as exc:
                return str(exc)
            return ""

        box, thread = run_in_thread(busy_start)
        request = ws.receive_json()
        ws.send_json({
            "kind": "rpc_result", "id": request["id"], "ok": False,
            "error": {"message": "O bot já está usando o navegador.", "status": 409},
        })
        thread.join(timeout=15)
        assert "error" not in box, box.get("error")
        assert "já estou usando" in box["value"].lower()

    browser_module._desktop_cache.clear()


def test_internal_notify_delivers_to_connected_app(database, monkeypatch):  # noqa: F811
    from uuid import UUID

    from app import desktop as desktop_module

    monkeypatch.setenv("BROWSER_TOKEN", "segredo-interno")
    ana = login(client())
    me = ana.get("/api/me").json()
    machine = _pair(ana)

    with ana.websocket_connect(
            "/api/desktop/connect", headers={"x-desktop-token": machine["token"]}) as ws:
        assert ws.receive_json()["kind"] == "hello"

        refused = client().post("/api/internal/desktop/notify", json={
            "machine_id": machine["id"], "payload": {"title": "x"}},
            headers={"x-browser-token": "errado"})
        assert refused.status_code == 401

        box = {}

        def send_notify():
            box["response"] = client().post("/api/internal/desktop/notify", json={
                "machine_id": machine["id"],
                "payload": {"title": "Hanni pede sua aprovação", "body": "fs_write (Computador)",
                            "url": "/?bot=abc"}}, headers={"x-browser-token": "segredo-interno"})

        thread = threading.Thread(target=send_notify, daemon=True)
        thread.start()
        packet = ws.receive_json()
        thread.join(timeout=15)
        assert packet["kind"] == "notify" and packet["title"] == "Hanni pede sua aprovação"
        assert box["response"].json()["delivered"] is True

        # notify_owner_sync (o caminho do worker) entrega pelo mesmo canal.
        def send_owner():
            box["delivered"] = desktop_module.notify_owner_sync(
                UUID(me["id"]), {"title": "Rotina concluída", "body": "resumo novo", "url": "/"})

        thread = threading.Thread(target=send_owner, daemon=True)
        thread.start()
        packet = ws.receive_json()
        thread.join(timeout=15)
        assert packet["kind"] == "notify" and packet["title"] == "Rotina concluída"
        assert box["delivered"] is True


def test_paused_machine_is_skipped_everywhere(database):  # noqa: F811
    from uuid import UUID

    from app import desktop as desktop_module

    ana = login(client())
    me = ana.get("/api/me").json()
    bot_id = new_bot(ana, "Bot Pausado")
    machine = _pair(ana)

    with ana.websocket_connect(
            "/api/desktop/connect", headers={"x-desktop-token": machine["token"]}) as ws:
        assert ws.receive_json()["kind"] == "hello"
        ws.send_json({"kind": "capabilities", "capabilities": {
            "shell": True, "screen": False, "clipboardRead": False,
            "workspaceCount": 1, "paused": True}})
        # O servidor recebe o aviso em outra thread: espera ele chegar antes de conferir.
        limit = time.monotonic() + 5
        while not desktop_module.hub.capabilities(machine["id"]).get("paused"):
            assert time.monotonic() < limit, "o aviso de pausa não chegou"
            time.sleep(0.01)
        assert desktop_module.machine_for_owner(UUID(me["id"])) is None
        assert desktop_module.machine_for_bot(UUID(bot_id)) is None
        assert desktop_module.specs_for_owner(UUID(me["id"]), UUID(bot_id)) == []


def test_bot_systems_crud_context_and_open_via_desktop(database):  # noqa: F811
    from uuid import UUID

    from app import desktop as desktop_module

    assert desktop_module.is_local_url("http://192.168.0.10:8080/x")
    assert desktop_module.is_local_url("http://localhost:3000")
    assert not desktop_module.is_local_url("https://www.google.com")

    ana = login(client())
    me = ana.get("/api/me").json()
    bot_id = new_bot(ana, "Secretária")

    invalid = ana.post(f"/api/bots/{bot_id}/systems", json={"name": "X", "url": "ftp://host/x"})
    assert invalid.status_code == 422

    created = ana.post(f"/api/bots/{bot_id}/systems", json={
        "name": "Sistema da clínica", "url": "http://192.168.0.10:8080/pacientes"})
    assert created.status_code == 201, created.text
    system = created.json()
    assert system["last_login_at"] is None

    with database() as conn:
        note = desktop_module.augment_instructions(conn, UUID(bot_id), UUID(me["id"]), "Base.")
        assert "Sistema da clínica" in note and "192.168.0.10" in note
        assert "ainda não logado" in note
        desktop_module.mark_system_login(conn, UUID(system["id"]))
        note_after = desktop_module.augment_instructions(conn, UUID(bot_id), UUID(me["id"]), "Base.")
        assert "logado em" in note_after

    # Sem o app aberto, abrir o sistema intranet falha com explicação clara.
    offline = ana.post(f"/api/bots/{bot_id}/systems/{system['id']}/open")
    assert offline.status_code == 409, offline.text

    machine = _pair(ana)
    with ana.websocket_connect(
            "/api/desktop/connect", headers={"x-desktop-token": machine["token"]}) as ws:
        assert ws.receive_json()["kind"] == "hello"
        box = {}

        def open_it():
            try:
                box["response"] = ana.post(f"/api/bots/{bot_id}/systems/{system['id']}/open")
            except Exception as exc:  # noqa: BLE001
                box["error"] = exc

        thread = threading.Thread(target=open_it, daemon=True)
        thread.start()
        request = ws.receive_json()
        assert request["method"] == "open_system"
        assert request["params"]["url"] == "http://192.168.0.10:8080/pacientes"
        ws.send_json({
            "kind": "rpc_result", "id": request["id"], "ok": True,
            "result": {"ok": True, "url": "http://192.168.0.10:8080/login"},
        })
        thread.join(timeout=20)
        assert "error" not in box, box.get("error")
        opened = box["response"]
        assert opened.status_code == 200, opened.text
        assert opened.json()["opened_url"] == "http://192.168.0.10:8080/login"
        assert opened.json()["last_login_at"]

    activity = ana.get("/api/desktop/activity").json()
    assert any(entry["tool"] == "system_open" for entry in activity)

    removed = ana.delete(f"/api/bots/{bot_id}/systems/{system['id']}")
    assert removed.status_code == 204
    assert ana.get(f"/api/bots/{bot_id}/systems").json() == []


@needs_database
def test_new_bot_does_not_use_the_computer_until_someone_turns_it_on(database):  # noqa: F811
    ana = login(client())
    bot_id = plain_bot(ana, "Bot Novo")
    assert next(bot for bot in ana.get("/api/bots").json() if bot["id"] == bot_id)["computer_enabled"] is False


def test_bot_computer_access_gates_specs_routing_and_activity(database):  # noqa: F811
    from uuid import UUID

    from app import desktop as desktop_module

    ana = login(client())
    me = ana.get("/api/me").json()
    bot_id = new_bot(ana, "Bot PC")
    machine = _pair(ana)

    with ana.websocket_connect(
            "/api/desktop/connect", headers={"x-desktop-token": machine["token"]}) as ws:
        assert ws.receive_json()["kind"] == "hello"
        ws.send_json({"kind": "capabilities", "capabilities": {
            "shell": False, "screen": False, "clipboardRead": False, "workspaceCount": 1}})

        assert desktop_module.machine_for_bot(UUID(bot_id)) == machine["id"]
        assert desktop_module.specs_for_owner(UUID(me["id"]), UUID(bot_id))

        turned_off = ana.post(f"/api/bots/{bot_id}/computer-access", json={"enabled": False})
        assert turned_off.status_code == 200, turned_off.text
        assert turned_off.json()["computer_enabled"] is False
        listed = ana.get("/api/bots").json()
        assert next(b for b in listed if b["id"] == bot_id)["computer_enabled"] is False

        # Desligado: sem ferramentas no contexto e sem rota de navegador local.
        assert desktop_module.specs_for_owner(UUID(me["id"]), UUID(bot_id)) == []
        assert desktop_module.machine_for_bot(UUID(bot_id)) is None

        turned_on = ana.post(f"/api/bots/{bot_id}/computer-access", json={"enabled": True})
        assert turned_on.json()["computer_enabled"] is True
        assert desktop_module.specs_for_owner(UUID(me["id"]), UUID(bot_id))

    desktop_module.log_activity_for_bot(UUID(bot_id), "fs_list", "Documentos", "ok")
    activity = ana.get("/api/desktop/activity")
    assert activity.status_code == 200, activity.text
    entries = activity.json()
    assert entries and entries[0]["tool"] == "fs_list"
    assert entries[0]["target"] == "Documentos" and entries[0]["bot_name"] == "Bot PC"


def test_latest_release_endpoint_maps_assets_and_caches(database, monkeypatch):  # noqa: F811
    from app import desktop as desktop_module

    desktop_module._RELEASE_CACHE.clear()
    desktop_module._RELEASE_CACHE_AT = float("-inf")
    monkeypatch.delenv("DESKTOP_DOWNLOAD_URL", raising=False)
    calls = {"n": 0}

    def fake_payload():
        calls["n"] += 1
        return {
            "version": "9.9.9",
            "windows_url": "https://cdn.test/ZaiZai-Setup-9.9.9.exe",
            "linux_url": "https://cdn.test/ZaiZai-9.9.9.AppImage",
            "page_url": "https://github.com/JohnPonciano/zaizai-desktop/releases/tag/v9.9.9",
        }

    monkeypatch.setattr(desktop_module, "_github_latest_payload", fake_payload)
    ana = login(client())
    first = ana.get("/api/desktop/latest-release")
    assert first.status_code == 200, first.text
    assert first.json()["version"] == "9.9.9"
    assert first.json()["windows_url"].endswith(".exe")

    second = ana.get("/api/desktop/latest-release")
    assert second.status_code == 200
    assert calls["n"] == 1  # cache de 10 min: o GitHub é consultado uma vez

    monkeypatch.setenv("DESKTOP_DOWNLOAD_URL", "https://espelho.test/ZaiZai.exe")
    overridden = ana.get("/api/desktop/latest-release")
    assert overridden.json()["windows_url"] == "https://espelho.test/ZaiZai.exe"
    desktop_module._RELEASE_CACHE.clear()
    desktop_module._RELEASE_CACHE_AT = float("-inf")


def test_min_version_rejects_old_app(database, monkeypatch):  # noqa: F811
    from app import desktop as desktop_module

    assert desktop_module.version_at_least("0.2.0", "0.2.0")
    assert desktop_module.version_at_least("0.10.1", "0.2.0")
    assert not desktop_module.version_at_least("0.1.9", "0.2.0")
    assert not desktop_module.version_at_least("", "0.2.0")
    # Build metadata não muda a ordem; pré-release fica abaixo da release.
    assert not desktop_module.version_at_least("0.1.0+build123", "0.1.1")
    assert not desktop_module.version_at_least("0.2.0-rc.1", "0.2.0")
    assert desktop_module.version_at_least("0.2.0", "0.2.0-rc.1")
    assert desktop_module.version_at_least("0.2.0-rc.2", "0.2.0-rc.1")

    ana = login(client())
    machine = _pair(ana)
    monkeypatch.setenv("DESKTOP_MIN_VERSION", "9.9.9")
    # O servidor aceita a conexão e fecha com 1008+motivo em seguida: é o
    # receive que estoura (fechar antes do accept viraria 403 no upgrade).
    with pytest.raises(WebSocketDisconnect) as caught:
        with ana.websocket_connect("/api/desktop/connect", headers={
                "x-desktop-token": machine["token"], "x-desktop-version": "0.1.0"}) as ws:
            ws.receive_json()
    assert caught.value.code == 1008
    assert "Atualize" in (caught.value.reason or "")

    with ana.websocket_connect("/api/desktop/connect", headers={
            "x-desktop-token": machine["token"], "x-desktop-version": "9.9.9"}) as ws:
        assert ws.receive_json()["kind"] == "hello"


def test_session_code_exchange_and_revoke_drops_web_session(database):  # noqa: F811
    ana = login(client())
    machine = _pair(ana)
    token_headers = {"x-desktop-token": machine["token"]}

    refused = client().post("/api/desktop/session-code")
    assert refused.status_code == 401

    issued = client().post("/api/desktop/session-code", headers=token_headers)
    assert issued.status_code == 200, issued.text
    code = issued.json()["code"]
    assert issued.json()["expires_in"] == 60

    app_window = client()
    exchanged = app_window.get(f"/api/desktop/session?code={code}", follow_redirects=False)
    assert exchanged.status_code == 302, exchanged.text
    assert exchanged.headers["location"] == "/"
    web_cookie = exchanged.cookies.get("dot_session")
    assert web_cookie
    me = app_window.get("/api/me")
    assert me.status_code == 200 and me.json()["email"] == "ana@demo.local"

    reused = client().get(f"/api/desktop/session?code={code}", follow_redirects=False)
    assert reused.status_code == 410

    listed = ana.get("/api/desktop/machines").json()
    assert listed[0]["web_session"] is True

    # Sair da conta pelo app: derruba o pareamento e a sessão web dele.
    logged_out = client().delete("/api/desktop/me", headers=token_headers)
    assert logged_out.status_code == 204, logged_out.text
    assert app_window.get("/api/me").status_code == 401
    assert client().post("/api/desktop/session-code", headers=token_headers).status_code == 401
    assert ana.get("/api/desktop/machines").json() == []


def test_device_login_flow_authorize_and_exchange(database):  # noqa: F811
    from app import desktop as desktop_module

    desktop_module._starts.clear()
    started = client().post("/api/desktop/device/start", json={
        "name": "Notebook de teste", "platform": "windows", "app_version": "0.1.0"})
    assert started.status_code == 200, started.text
    payload = started.json()
    assert payload["device_code"] and payload["user_code"]
    assert payload["verification_url"].endswith(f"/desktop-pair?code={payload['user_code']}")

    missing = client().get("/api/desktop/device/info?user_code=ZZZZ-9999")
    assert missing.status_code == 404

    info = client().get(f"/api/desktop/device/info?user_code={payload['user_code']}")
    assert info.status_code == 200, info.text
    assert info.json()["name"] == "Notebook de teste"

    pending = client().get(f"/api/desktop/device/token?device_code={payload['device_code']}")
    assert pending.status_code == 200 and pending.json()["status"] == "pending"

    # Sem login, autorizar não vale.
    refused = client().post("/api/desktop/device/authorize",
                            json={"user_code": payload["user_code"]})
    assert refused.status_code in (401, 403)

    ana = login(client())
    authorized = ana.post("/api/desktop/device/authorize",
                          json={"user_code": payload["user_code"]})
    assert authorized.status_code == 200, authorized.text
    assert authorized.json()["name"] == "Notebook de teste"

    exchanged = client().get(f"/api/desktop/device/token?device_code={payload['device_code']}")
    assert exchanged.status_code == 200, exchanged.text
    exchanged_body = exchanged.json()
    assert exchanged_body["status"] == "authorized" and exchanged_body["token"]

    # Troca é de uma vez só.
    again = client().get(f"/api/desktop/device/token?device_code={payload['device_code']}")
    assert again.status_code == 404

    # E o token trocado conecta de verdade.
    with ana.websocket_connect(
            "/api/desktop/connect",
            headers={"x-desktop-token": exchanged_body["token"]}) as ws:
        assert ws.receive_json()["kind"] == "hello"

    # Código expirado: nem autoriza nem troca.
    second = client().post("/api/desktop/device/start", json={"name": "PC velho"})
    assert second.status_code == 200, second.text
    second_body = second.json()
    with database() as conn:
        with conn.transaction():
            conn.execute(
                """UPDATE desktop_device_codes SET expires_at = clock_timestamp() - interval '1 minute'
                   WHERE user_code = %s""",
                (second_body["user_code"].replace("-", ""),))
    expired = client().get(f"/api/desktop/device/token?device_code={second_body['device_code']}")
    assert expired.status_code == 410


def test_computer_tools_specs_and_rpc(database):  # noqa: F811
    from uuid import UUID

    from app import desktop as desktop_module

    ana = login(client())
    me = ana.get("/api/me").json()
    machine = _pair(ana)

    with ana.websocket_connect(
            "/api/desktop/connect", headers={"x-desktop-token": machine["token"]}) as ws:
        assert ws.receive_json()["kind"] == "hello"
        ws.send_json({"kind": "capabilities", "capabilities": {
            "shell": True, "screen": False, "clipboardRead": False, "workspaceCount": 1}})

        # O servidor lê a mensagem em outra thread: espera ela chegar antes de conferir.
        deadline = time.monotonic() + 5
        while True:
            specs = desktop_module.specs_for_owner(UUID(me["id"]))
            names = {spec.name for spec in specs}
            if "shell_exec" in names or time.monotonic() > deadline:
                break
            time.sleep(0.02)
        assert names >= {"fs_list", "fs_read", "fs_write", "shell_exec", "computer_info"}
        assert "clipboard_read" not in names  # permissão desligada no app
        assert all(spec.server == desktop_module.SERVER for spec in specs)
        by_name = {spec.name: spec for spec in specs}
        assert by_name["fs_read"].read_only is True
        assert by_name["shell_exec"].read_only is False

        box = {}

        def run_tool():
            try:
                box["text"] = desktop_module.run_tool_sync(
                    machine["id"], "fs_list", {"path": "Documentos"})
            except Exception as exc:  # noqa: BLE001
                box["error"] = exc

        thread = threading.Thread(target=run_tool, daemon=True)
        thread.start()
        request = ws.receive_json()
        assert request["method"] == "fs_list"
        assert request["params"]["path"] == "Documentos"
        ws.send_json({
            "kind": "rpc_result", "id": request["id"], "ok": True,
            "result": {"path": "C:/Users/x/Documentos",
                       "entries": [{"name": "nota.txt", "type": "file"}]},
        })
        thread.join(timeout=15)
        assert "error" not in box, box.get("error")
        assert "nota.txt" in box["text"]

        # Erro do app (ex.: caminho fora das pastas) vira texto de erro legível.
        def run_blocked():
            try:
                desktop_module.run_tool_sync(machine["id"], "fs_read", {"path": "../fora.txt"})
                box["blocked"] = ""
            except desktop_module.DesktopRpcError as exc:
                box["blocked"] = str(exc)

        thread = threading.Thread(target=run_blocked, daemon=True)
        thread.start()
        request = ws.receive_json()
        ws.send_json({
            "kind": "rpc_result", "id": request["id"], "ok": False,
            "error": {"message": "Caminho fora das pastas liberadas.", "status": 403},
        })
        thread.join(timeout=15)
        assert "fora das pastas" in box["blocked"]
