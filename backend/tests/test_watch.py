"""Vigias: o bot fica de olho o tempo todo e chama a pessoa quando algo é urgente."""

from tests.test_events import chat, make_bot
from tests.test_flow import client, database, login  # noqa: F401
from tests.test_flow import pytestmark as needs_database

pytestmark = needs_database

LEADS = "Fica de olho nos leads do CRM e me chama se aparecer pedido de demonstração."
INBOX = "Monitora os avisos do sistema e me chama quando algo parar."


def ask(browser, bot_id, content):
    response = browser.post("/api/chat", json={"content": content, "bot_id": bot_id})
    assert response.status_code == 204, response.text
    return chat(browser, bot_id)[-1]


def run(database, demo=True):  # noqa: F811
    from app.watch import poll_one, triage_one

    with database() as conn:
        while poll_one(conn, demo) or triage_one(conn, demo):
            pass


def test_watch_needs_confirmation_then_calls_only_for_urgent_things(database):  # noqa: F811
    with client() as browser:
        login(browser)
        bot_id = make_bot(browser, "Vigia")
        card = ask(browser, bot_id, LEADS)
        assert card["kind"] == "watch"
        assert card["payload"]["status"] == "proposed"
        assert card["payload"]["source"] == "leads"
        assert "demonstração" in card["payload"]["urgent_when"]
        # Nada roda antes do OK da pessoa.
        assert browser.get("/api/watches").json()["watches"] == []
        run(database)
        assert chat(browser, bot_id)[-1]["id"] == card["id"]

        confirmed = browser.post(f"/api/watch-proposals/{card['id']}/confirm")
        assert confirmed.status_code == 201, confirmed.text
        assert confirmed.json()["key"] is None
        again = browser.post(f"/api/watch-proposals/{card['id']}/confirm")
        assert again.json()["watch"]["id"] == confirmed.json()["watch"]["id"]
        assert "Vigia ligado" in chat(browser, bot_id)[-1]["content"]

        run(database)
        messages = chat(browser, bot_id)
        alerts = [m for m in messages if m["kind"] == "alert"]
        # FORM-103 (Pedido de demonstração) é urgente; FORM-102 vai para o resumo do dia.
        assert len(alerts) == 1
        alert = alerts[0]["payload"]
        assert alert["status"] == "urgent"
        assert "FORM-103" in alert["subject"]
        assert alert["summary"] and alert["why"] and alert["draft"]
        assert alerts[0]["content"].startswith("Urgente:")

        listing = browser.get("/api/watches").json()
        assert listing["watches"][0]["open_alerts"] == 1
        assert listing["alerts"][0]["id"] == alert["event_id"]

        # Rodar de novo não repete o alerta.
        with database() as conn:
            conn.execute("UPDATE watches SET next_run_at = clock_timestamp()")
        run(database)
        assert len([m for m in chat(browser, bot_id) if m["kind"] == "alert"]) == 1

        with database() as conn:
            ledger = conn.execute(
                "SELECT count(*) AS n FROM credit_ledger WHERE kind = 'watch'"
            ).fetchone()["n"]
            routine = conn.execute(
                "SELECT count(*) AS n FROM watch_events WHERE status = 'routine'"
            ).fetchone()["n"]
        assert ledger >= 3  # duas triagens e um alerta
        assert routine == 1

        resolved = browser.post(f"/api/watch-events/{alert['event_id']}", json={"status": "resolved"})
        assert resolved.json()["status"] == "resolved"
        card = next(m for m in chat(browser, bot_id) if m["kind"] == "alert")
        assert card["payload"]["status"] == "resolved"
        assert browser.get("/api/watches").json()["alerts"] == []


def test_bot_is_honest_about_sources_it_cannot_read(database):  # noqa: F811
    with client() as browser:
        login(browser)
        bot_id = make_bot(browser, "Caixa")
        reply = ask(browser, bot_id, "Fica de olho no meu e-mail e me avisa se for urgente.")
        assert reply["kind"] == "text"
        assert "Ainda não consigo ler o seu e-mail" in reply["content"]
        assert browser.get("/api/watches").json()["watches"] == []


def test_inbox_hook_delivers_events_with_the_watch_key(database):  # noqa: F811
    from app.api import app
    from fastapi.testclient import TestClient

    with client() as browser:
        login(browser)
        bot_id = make_bot(browser, "Sentinela")
        card = ask(browser, bot_id, INBOX)
        assert card["payload"]["source"] == "inbox"
        confirmed = browser.post(f"/api/watch-proposals/{card['id']}/confirm").json()
        key = confirmed["key"]
        watch_id = confirmed["watch"]["id"]
        assert key.startswith("zzw_")
        assert confirmed["watch"]["has_key"] is True

        outside = TestClient(app)  # sem cookie e sem o cabeçalho do app
        url = f"/api/hooks/watches/{watch_id}/events"
        body = {"id": "evt-1", "from": "Monitor", "subject": "Servidor parado", "text": "Erro 500."}
        assert outside.post(url, json=body).status_code == 401
        assert outside.post(url, json=body, headers={"X-Watch-Key": "zzw_errada"}).status_code == 401
        first = outside.post(url, json=body, headers={"X-Watch-Key": key})
        assert first.status_code == 202, first.text
        assert first.json() == {"accepted": True, "duplicate": False}
        assert outside.post(url, json=body, headers={"X-Watch-Key": key}).json()["duplicate"]
        calm = {"from": "Monitor", "subject": "Backup concluído", "text": "Tudo certo."}
        assert outside.post(url, json=calm, headers={"X-Watch-Key": key}).status_code == 202

        run(database)
        alerts = [m for m in chat(browser, bot_id) if m["kind"] == "alert"]
        assert [a["payload"]["subject"] for a in alerts] == ["Servidor parado"]

        # "Não era urgente" calibra as próximas triagens do vigia.
        event_id = alerts[0]["payload"]["event_id"]
        browser.post(f"/api/watch-events/{event_id}", json={"status": "dismissed"})
        again = {"id": "evt-2", "from": "Monitor", "subject": "Servidor parado", "text": "Erro 500."}
        outside.post(url, json=again, headers={"X-Watch-Key": key})
        run(database)
        assert len([m for m in chat(browser, bot_id) if m["kind"] == "alert"]) == 1

        # Nova chave derruba a anterior; vigia pausado não recebe nada.
        rotated = browser.post(f"/api/watches/{watch_id}/key").json()["key"]
        assert outside.post(url, json=calm, headers={"X-Watch-Key": key}).status_code == 401
        browser.post(f"/api/watches/{watch_id}", json={"active": False})
        assert outside.post(url, json=calm, headers={"X-Watch-Key": rotated}).status_code == 409

        # O teste de ponta a ponta manda um exemplo urgente.
        browser.post(f"/api/watches/{watch_id}", json={"active": True})
        assert browser.post(f"/api/watches/{watch_id}/test").status_code == 202
        run(database)
        last = [m for m in chat(browser, bot_id) if m["kind"] == "alert"][-1]
        assert "pedido 4821" in last["payload"]["subject"]

        assert browser.delete(f"/api/watches/{watch_id}").status_code == 204
        assert browser.get("/api/watches").json() == {"watches": [], "alerts": []}


def test_watches_are_private_and_skip_demo_when_disabled(database):  # noqa: F811
    with client() as ana:
        login(ana)
        bot_id = make_bot(ana, "Vigia")
        card = ask(ana, bot_id, LEADS)
        with client() as bruno:
            login(bruno, "bruno@demo.local")
            assert bruno.post(f"/api/watch-proposals/{card['id']}/confirm").status_code == 404
            assert bruno.post(f"/api/watch-proposals/{card['id']}/cancel").status_code == 404
        assert ana.post(f"/api/watch-proposals/{card['id']}/cancel").status_code == 204
        assert ana.post(f"/api/watch-proposals/{card['id']}/confirm").status_code == 409

        card = ask(ana, bot_id, LEADS)
        watch_id = ana.post(f"/api/watch-proposals/{card['id']}/confirm").json()["watch"]["id"]
        with client() as bruno:
            login(bruno, "bruno@demo.local")
            assert bruno.post(f"/api/watches/{watch_id}", json={"active": False}).status_code == 404
            assert bruno.delete(f"/api/watches/{watch_id}").status_code == 404
            assert bruno.get("/api/watches").json()["watches"] == []

        # Fora do modo demonstração, as empresas de demo não rodam no worker.
        run(database, demo=False)
        assert not [m for m in chat(ana, bot_id) if m["kind"] == "alert"]
        run(database)
        assert [m for m in chat(ana, bot_id) if m["kind"] == "alert"]
