from app import chat_history, jobs, memory
from app.chat import append_message
from app.providers import Browse, MockProvider, Reply
from tests.test_agent import new_bot, upload
from tests.test_flow import client, database, login  # noqa: F401
from tests.test_flow import pytestmark as needs_database

pytestmark = needs_database


def test_context_meter_caps_at_the_history_used_by_the_bot(database, monkeypatch):  # noqa: F811
    seen = []

    class Provider(MockProvider):
        def decide(self, context):
            seen.append(context)
            return Reply(text="Recebi.")

    monkeypatch.setattr("app.integrations.configured_provider", lambda _tier: Provider())
    ana = login(client())
    assert ana.get("/api/chat/state").json()["context"] == chat_history.HistorySize(0, 0).public(0)
    response = ana.post("/api/chat", json={"content": "Primeiro pedido"})
    assert response.status_code == 204
    with database() as conn, conn.transaction():
        conversation_id = conn.execute("SELECT id FROM conversations").fetchone()["id"]
        for index in range(85):
            append_message(conn, conversation_id, "assistant", f"Histórico {index}", "ZaiZai")

    assert ana.get("/api/chat/state").json()["context"]["used"] == chat_history.HISTORY_LIMIT
    assert ana.post("/api/chat", json={"content": "Depois de encher"}).status_code == 204
    # Ao encher, o envio compacta antes de responder: o histórico vira resumo + recentes.
    assert "Objetivo atual" in seen[-1].context_summary
    assert len(seen[-1].history) == 1
    assert "Contexto compactado" in seen[-1].history[0].content

    with database() as conn, conn.transaction():
        for _ in range(25):
            append_message(conn, conversation_id, "assistant", "a" * 3000, "ZaiZai")
    context = ana.get("/api/chat/state").json()["context"]
    assert context["chars_used"] == context["chars_limit"] == chat_history.HISTORY_CHAR_LIMIT
    assert context["used"] == 20
    assert ana.post("/api/chat", json={"content": "Depois de atingir o limite de texto"}).status_code == 204
    # De novo no teto: compacta outra vez em vez de estourar a janela.
    assert "Objetivo atual" in seen[-1].context_summary
    assert len(seen[-1].history) < 20


def test_clearing_one_chat_resets_its_context_and_preserves_automations(database, monkeypatch):  # noqa: F811
    seen = []

    class Provider(MockProvider):
        def decide(self, context):
            seen.append(context)
            if context.message == "Pesquise antes de limpar":
                return Browse(goal="Leia a página", url="https://example.com/")
            return Reply(text="Recebi.")

    monkeypatch.setattr("app.integrations.configured_provider", lambda _tier: Provider())
    ana = login(client())
    bot_id = new_bot(ana)
    assert ana.post("/api/chat", json={"content": "Conversa principal preservada"}).status_code == 204
    attachment = upload(ana).json()
    assert ana.post("/api/chat", json={
        "bot_id": bot_id, "content": "Mensagem privada anterior", "attachment_ids": [attachment["id"]],
    }).status_code == 204

    with database() as conn, conn.transaction():
        chat = conn.execute(
            "SELECT id, company_id, user_id FROM conversations WHERE bot_id = %s", (bot_id,),
        ).fetchone()
        memory.remember(conn, chat["company_id"], chat["user_id"], "Lia", "Memória guardada antes do reset.")
        conn.execute("INSERT INTO tool_results (conversation_id, checked_at, missing) VALUES (%s, clock_timestamp(), '[]')", (chat["id"],))
        for index in range(51):
            append_message(conn, chat["id"], "assistant", f"Mensagem antiga {index}", "Lia")

    assert ana.post("/api/chat", json={
        "bot_id": bot_id, "agent": True, "content": "Pesquise antes de limpar",
    }).status_code == 204
    assert seen[-1].history and seen[-1].recent_files and seen[-1].recent_checks and seen[-1].memories
    assert ana.get("/api/chat/state", params={"bot_id": bot_id}).json()["browsing"]
    routine = ana.post("/api/routines", json={
        "bot_id": bot_id, "action": "run_goal", "goal": "Resumo diário de novidades", "interval_minutes": 1440,
    })
    assert routine.status_code == 201, routine.text

    earliest_page = ana.get("/api/chat", params={"bot_id": bot_id}).json()[0]["id"]
    bruno = login(client(), "bruno@demo.local")
    assert bruno.post("/api/chat/clear", json={"bot_id": bot_id}).status_code == 404
    assert ana.get("/api/chat", params={"bot_id": bot_id}).json()

    cleared = ana.post("/api/chat/clear", json={"bot_id": bot_id})
    assert cleared.status_code == 200, cleared.text
    context = cleared.json()
    assert context["used"] == 0 and context["limit"] == chat_history.HISTORY_LIMIT and context["cleared_through"] > earliest_page
    assert ana.get("/api/chat/state", params={"bot_id": bot_id}).json() == {"busy": False, "context": context}
    assert ana.get("/api/chat", params={"bot_id": bot_id}).json() == []
    assert ana.get("/api/chat", params={"bot_id": bot_id, "before": earliest_page}).json() == []
    assert ana.get("/api/chat").json()[0]["content"] == "Conversa principal preservada"
    assert ana.get("/api/routines", params={"bot_id": bot_id}).json()[0]["id"] == routine.json()["id"]
    assert ana.get("/api/memories").json()[0]["content"] == "Memória guardada antes do reset."
    with database() as conn:
        assert not jobs.process_one(conn)

    new = ana.post("/api/chat", json={"bot_id": bot_id, "content": "Pedido depois de limpar"})
    assert new.status_code == 204, new.text
    latest = seen[-1]
    assert not (latest.history or latest.recent_files or latest.recent_checks or latest.memories)
    assert [message["content"] for message in ana.get("/api/chat", params={"bot_id": bot_id}).json()] == [
        "Pedido depois de limpar", "Recebi.",
    ]


def test_relevant_context_from_other_bots_is_private_and_respects_clear(database, monkeypatch):  # noqa: F811
    seen = []

    class Provider(MockProvider):
        def decide(self, context):
            seen.append(context)
            return Reply(text="Recebi.")

    monkeypatch.setattr("app.integrations.configured_provider", lambda _tier: Provider())
    ana = login(client())
    bruno = login(client(), "bruno@demo.local")
    origin = new_bot(ana, "Lia")
    target = new_bot(ana, "Radar")
    unrelated = new_bot(ana, "Agenda")
    private = new_bot(bruno, "Lia")

    def send(browser, bot_id, content):
        assert browser.post("/api/chat", json={"bot_id": bot_id, "content": content}).status_code == 204

    send(ana, origin, "A auditoria cambial encontrou três divergências.")
    send(ana, unrelated, "A reunião comercial vai ser dia 15.")
    send(bruno, private, "A auditoria cambial de Bruno é confidencial.")
    question = "O que a Lia descobriu na auditoria cambial?"
    send(ana, target, question)
    context = seen[-1]
    assert context.related_chats[0].agent == "Lia"
    assert context.related_chats[0].text == "A auditoria cambial encontrou três divergências."
    assert {item.agent for item in context.related_chats} == {"Lia"}
    assert all("Bruno" not in item.text for item in context.related_chats)

    assert ana.post("/api/chat/clear", json={"bot_id": target}).status_code == 200
    send(ana, target, question)
    assert not seen[-1].related_chats
    send(ana, origin, "A auditoria cambial encontrou uma atualização de hoje.")
    send(ana, target, question)
    assert seen[-1].related_chats[0].text == "A auditoria cambial encontrou uma atualização de hoje."

    assert ana.post("/api/chat/clear", json={"bot_id": origin}).status_code == 200
    send(ana, target, question)
    assert not seen[-1].related_chats


def test_search_recovers_older_agent_reports_with_provenance(database, monkeypatch):  # noqa: F811
    seen = []

    class Provider(MockProvider):
        def decide(self, context):
            seen.append(context)
            return Reply(text="Recebi.")

    monkeypatch.setattr("app.integrations.configured_provider", lambda _tier: Provider())
    ana = login(client())
    bot = new_bot(ana, "Lia")
    reviewer = new_bot(ana, "Radar")
    original = "Introdução sobre o estoque local. " * 42 + "A renovação da Açucena custou R$ 138."
    assert ana.post("/api/chat", json={"bot_id": bot, "content": original}).status_code == 204
    archive_id = ana.get("/api/chat", params={"bot_id": bot}).json()[0]["id"]
    with database() as conn, conn.transaction():
        conversation = conn.execute("SELECT id FROM conversations WHERE bot_id = %s", (bot,)).fetchone()["id"]
        for _ in range(chat_history.HISTORY_LIMIT + 1):
            append_message(conn, conversation, "assistant", "Atualização de estoque.", "Lia")

    question = {"bot_id": reviewer, "content": "Acucena?"}
    assert ana.post("/api/chat", json=question).status_code == 204
    hits = seen[-1].related_chats
    assert any("Açucena custou R$ 138" in hit.text and hit.message_id == archive_id and hit.bot_id == bot for hit in hits)

    assert ana.post("/api/chat/clear", json={"bot_id": bot}).status_code == 200
    assert ana.post("/api/chat", json=question).status_code == 204
    assert not seen[-1].related_chats
