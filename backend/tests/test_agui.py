"""AG-UI (motor fase 4): eventos do protocolo e turno do bot por SSE."""

import json
from uuid import uuid4

from app import agui
from tests.test_agent import new_bot
from tests.test_flow import client, database, login  # noqa: F401
from tests.test_flow import pytestmark as needs_database

pytestmark = needs_database


def test_message_text_normalizes_parts():
    assert agui.AguiMessage(role="user", content="oi").text() == "oi"
    parts = agui.AguiMessage(role="user", content=[
        {"type": "text", "text": "olá "}, {"type": "image", "data": "x"}, "mundo"])
    assert parts.text() == "olá mundo"
    assert agui.AguiMessage(role="user", content=None).text() == ""


def test_event_builders_and_sse_shape():
    assert agui.run_started("t1", "r1") == {"type": "RUN_STARTED", "threadId": "t1", "runId": "r1"}
    finished = agui.run_finished("t1", "r1", "resposta")
    assert finished["type"] == "RUN_FINISHED" and finished["result"] == "resposta"
    assert "result" not in agui.run_finished("t1", "r1", None)
    assert agui.tool_start("c1", "buscar", "m1")["parentMessageId"] == "m1"
    line = agui.sse(agui.text_content("m1", "trecho"))
    assert line.startswith("data: ") and line.endswith("\n\n")
    assert json.loads(line[5:]) == {"type": "TEXT_MESSAGE_CONTENT", "messageId": "m1", "delta": "trecho"}


def test_agui_endpoint_streams_a_chat_turn(database):  # noqa: F811
    ana = login(client())
    bot_id = new_bot(ana, "Agui Bot")
    response = ana.post(f"/api/agui/{bot_id}", json={
        "threadId": "thread-1", "runId": "run-1",
        "messages": [{"role": "user", "content": "Olá, tudo bem?"}],
    })
    assert response.status_code == 200, response.text
    events = [json.loads(line[5:]) for line in response.text.splitlines()
              if line.startswith("data: ")]
    types = [event["type"] for event in events]
    assert types[0] == "RUN_STARTED"
    assert events[0]["threadId"] == "thread-1" and events[0]["runId"] == "run-1"
    assert "TEXT_MESSAGE_CONTENT" in types and types[-1] == "RUN_FINISHED", events
    assert "".join(e.get("delta", "") for e in events if e["type"] == "TEXT_MESSAGE_CONTENT")

    # O turno entrou na conversa do bot, como no chat normal.
    chat = ana.get(f"/api/chat?bot_id={bot_id}").json()
    messages = chat if isinstance(chat, list) else chat.get("messages", [])
    assert any(m["role"] == "user" and "Olá, tudo bem?" in m["content"] for m in messages)

    missing = ana.post(f"/api/agui/{uuid4()}", json={
        "messages": [{"role": "user", "content": "oi"}]})
    assert missing.status_code == 404
    empty = ana.post(f"/api/agui/{bot_id}", json={"messages": []})
    assert empty.status_code == 422
