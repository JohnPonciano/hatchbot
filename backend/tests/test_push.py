import base64
import json
import os

import pytest
import requests
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from app import push
from app.actions import post
from app.worker import process_one
from tests.test_agent import new_bot
from tests.test_flow import client, confirm, due_now, login, propose, send
from tests.test_routines import work

pytestmark = pytest.mark.skipif(
    not os.getenv("TEST_DATABASE_URL"),
    reason="Configure TEST_DATABASE_URL para rodar a integração com PostgreSQL.",
)

ENDPOINT = "https://fcm.googleapis.com/fcm/send/test-device"


def b64(key):
    return base64.urlsafe_b64encode(key).decode().rstrip("=")


@pytest.fixture
def subscription(monkeypatch):
    key = ec.generate_private_key(ec.SECP256R1())
    private = key.private_numbers().private_value.to_bytes(32, "big")
    monkeypatch.setenv("DOT_PUSH_VAPID_PRIVATE_KEY", b64(private))
    monkeypatch.setenv("DOT_PUSH_VAPID_SUBJECT", "mailto:test@example.com")
    browser_key = ec.generate_private_key(ec.SECP256R1()).public_key()
    return {
        "endpoint": ENDPOINT,
        "keys": {
            "p256dh": b64(browser_key.public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)),
            "auth": b64(b"0123456789abcdef"),
        },
    }


def active(browser):
    return browser.post("/api/push/status", json={"endpoint": ENDPOINT}).json()["active"]


def test_push_subscription_is_scoped_to_user_and_explicit_logout(database, subscription):
    with client() as ana, client() as bruno:
        assert ana.post("/api/push/subscribe", json=subscription).status_code == 401
        login(ana)
        login(bruno, "bruno@demo.local")
        bad = {**subscription, "endpoint": "https://fcm.googleapis.com@example.com/fcm/send/token"}
        assert ana.post("/api/push/subscribe", json=bad).status_code == 422
        assert ana.post("/api/push/subscribe", json=subscription).status_code == 204
        assert ana.post("/api/push/subscribe", json=subscription).status_code == 204
        assert active(ana)
        assert not active(bruno)
        assert bruno.post("/api/push/unsubscribe", json={"endpoint": ENDPOINT}).status_code == 204
        assert active(ana)
        assert ana.post("/api/logout", json={"endpoint": ENDPOINT}).status_code == 204
        login(ana)
        assert not active(ana)


def test_worker_queues_only_useful_events_and_retries(database, subscription, monkeypatch):
    delivered = []

    def dispatch(device, payload, config):
        assert device == subscription
        delivered.append(payload)
        return 429 if len(delivered) == 1 else 201

    monkeypatch.setattr(push, "deliver", dispatch)
    with client() as ana, client() as bruno:
        login(ana)
        login(bruno, "bruno@demo.local")
        assert ana.post("/api/push/subscribe", json=subscription).status_code == 204
        send(bruno, "Oi")
        send(ana, "Oi")
        task_id = confirm(ana, propose(ana))
        due_now(database, task_id)
        with database() as conn:
            conversation = conn.execute(
                "SELECT id FROM conversations WHERE user_id = (SELECT id FROM users WHERE email = %s)",
                ("ana@demo.local",),
            ).fetchone()
            post(conn, conversation["id"], "Consultando…", "Dot", "status")
        with database() as conn:
            assert process_one(conn)
            assert push.process_delivery(conn)
            conn.execute("UPDATE push_deliveries SET next_attempt = created_at WHERE attempts = 1")
        with database() as conn:
            while push.process_delivery(conn):
                pass
        assert delivered == [{"kind": "message", "bot": None}] * 4 + [
            {"kind": "notice", "bot": None},
        ]


def test_expired_push_removes_endpoint(database, subscription, monkeypatch):
    def gone(*args):
        return 410

    monkeypatch.setattr(push, "deliver", gone)
    with client() as ana:
        login(ana)
        assert ana.post("/api/push/subscribe", json=subscription).status_code == 204
        send(ana, "Oi")
        send(ana, "Oi de novo")
        with database() as conn:
            assert push.process_delivery(conn)
            assert not push.process_delivery(conn)
        assert not active(ana)


def test_routine_push_depends_on_its_result(database, subscription):
    ana = login(client())
    bot_id = new_bot(ana)
    routine = ana.post('/api/routines', json={
        'bot_id': bot_id, 'action': 'run_goal', 'interval_minutes': 60, 'goal': 'Ver o preço do dólar',
    })
    assert routine.status_code == 201
    assert ana.post('/api/push/subscribe', json=subscription).status_code == 204
    run_url = f"/api/routines/{routine.json()['id']}/run"
    with database() as conn, conn.transaction():
        conversation = conn.execute('SELECT id FROM conversations WHERE bot_id = %s', (bot_id,)).fetchone()
        post(conn, conversation['id'], 'Preparando leitura em segundo plano', 'Lia', 'browse', {'silent_push': True})

    for expected in (False, True):
        assert ana.post(run_url).status_code == 202
        work(database)
        history = ana.get('/api/chat', params={'bot_id': bot_id}).json()
        run = next(message['payload'] for message in reversed(history) if message['kind'] == 'routine')
        assert run['status'] == 'done' and run.get('quiet', False) is expected
        with database() as conn:
            pending = conn.execute('SELECT kind FROM push_deliveries').fetchall()
        assert pending == [{'kind': 'message'}]


def test_urgent_monitor_delivery_keeps_event_identity_across_retries(database, subscription, monkeypatch):
    sent = []

    def transport(device, payload, config):
        sent.append(payload)
        return 503 if len(sent) == 1 else 201

    monkeypatch.setattr(push, 'deliver', transport)
    ana = login(client())
    bot = new_bot(ana)
    assert ana.post('/api/chat', json={'bot_id': bot, 'content': 'Oi'}).status_code == 204
    assert ana.post('/api/push/subscribe', json=subscription).status_code == 204
    with database() as conn, conn.transaction():
        conversation = conn.execute('SELECT id FROM conversations WHERE bot_id = %s', (bot,)).fetchone()
        alert = post(conn, conversation['id'], 'O site está fora do ar.', 'Lia', payload={'push_urgent': True})
    with database() as conn:
        assert push.process_delivery(conn)
        conn.execute('UPDATE push_deliveries SET next_attempt = created_at WHERE attempts = 1')
        assert push.process_delivery(conn)
        assert not push.process_delivery(conn)
    assert sent == [{'kind': 'alert', 'bot': bot, 'event': str(alert)}] * 2


def test_web_push_encrypts_and_signs(subscription, monkeypatch):
    def transport(session, url, *, data, headers, timeout, allow_redirects):
        assert url == ENDPOINT
        assert allow_redirects is False
        assert timeout == 5
        assert headers["content-encoding"] == "aes128gcm"
        assert headers["authorization"].startswith("vapid t=")
        assert json.dumps({"kind": "notice"}).encode() not in data
        response = requests.Response()
        response.status_code = 201
        response._content = b""
        return response

    monkeypatch.setattr(requests.Session, "post", transport)
    assert push.deliver(subscription, {"kind": "notice"}, push.settings()) == 201
