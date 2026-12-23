"""Bot mais esperto: function calling nativo, loop de agente, raciocínio, roteador e memória."""

import json

import httpx
import pytest

from app import chat
from app.providers import (
    REPLY_LIMIT,
    Builtin,
    BuiltinContext,
    ChatCompletionsProvider,
    ChatContext,
    Forget,
    Memory,
    Remember,
    Reply,
    ToolSpec,
    Teammate,
    action_tools,
    configured_provider,
    native_decision,
    parse_decision,
    read_stream,
)
from app.router import route, route_turn
from tests.test_flow import client, database, login  # noqa: F401
from tests.test_flow import pytestmark as needs_database
from tests.test_providers import install_transport

QWEN = "https://dashscope-intl.aliyuncs.com/compatible-mode/v1"


def context(**fields) -> ChatContext:
    return ChatContext(**{"history": [], "recent_checks": [], "message": "Quanto vendi ontem?", **fields})


def names(tools: list[dict]) -> set[str]:
    return {tool["function"]["name"] for tool in tools}


def test_action_tools_offer_only_what_fits_the_moment():
    plain = names(action_tools(context()))
    assert {"reply", "memoria_guardar", "arquivo_gerar", "web_ler_pagina", "propor_rotina"} <= plain
    assert not plain & {"memoria_apagar", "equipe_delegar", "mcp_docs_buscar", "dev_programar", "navegador_usar"}

    tools = action_tools(context(
        memories=[Memory(n=1, text="A loja abre às 9h")],
        team=[Teammate(name="ZaiZai", focus="guide"), Teammate(name="Tito", focus="sales")],
        is_primary=True,
        tools=[ToolSpec(server="Docs", name="buscar", description="Busca")],
        builtin_tools=["code_interpreter"],
    ))
    assert {"memoria_apagar", "equipe_delegar", "mcp_docs_buscar", "codigo_rodar", "equipe_sugerir_bot"} <= names(tools)
    assert "builtin_tool" not in names(tools)
    codigo = next(tool for tool in tools if tool["function"]["name"] == "codigo_rodar")
    assert set(codigo["function"]["parameters"]["properties"]) == {"task"}
    assert names(action_tools(context(last_step=True, builtin_tools=["code_interpreter"]))) == {"reply"}
    reply = next(tool for tool in tools if tool["function"]["name"] == "reply")
    assert {"text", "suggestions"} <= set(reply["function"]["parameters"]["properties"])
    assert reply["function"]["parameters"]["required"] == ["text"]


def test_native_decision_reads_the_called_function_or_the_text():
    call = {"tool_calls": [{"function": {"name": "remember", "arguments": '{"fact":"Prefere Pix"}'}}]}
    assert native_decision(call) == Remember(fact="Prefere Pix")
    # Campo a mais é consertado como no formato JSON.
    call = {"tool_calls": [{"function": {
        "name": "reply", "arguments": json.dumps({"text": "Oi!", "reasoning": "x", "suggestions": ["Ver vendas"]}),
    }}]}
    assert native_decision(call) == Reply(text="Oi!", suggestions=["Ver vendas"])
    assert native_decision({"content": "Tudo certo por aqui."}) == Reply(text="Tudo certo por aqui.")
    assert native_decision({"content": '{"action":"forget","memory":2}'}) == Forget(memory=2)
    with pytest.raises(ValueError):
        native_decision({"content": ""})


def test_reply_keeps_suggestions_and_quiet_when_repaired():
    decision = parse_decision(json.dumps({
        "action": "reply", "message": "Nada novo hoje.", "quiet": True, "suggestions": ["Ver a semana"],
        "confidence": 0.9,
    }))
    assert decision == Reply(text="Nada novo hoje.", quiet=True, suggestions=["Ver a semana"])
    assert len(parse_decision(json.dumps({"action": "reply", "text": "a" * 9000})).text) == REPLY_LIMIT


def test_native_tools_call_and_fallback(monkeypatch):
    bodies: list[dict] = []

    def handler(request):
        body = json.loads(request.content)
        if "tools" in body:
            return httpx.Response(200, json={"choices": [{"message": {"content": None, "tool_calls": [
                {"id": "c1", "type": "function", "function": {"name": "check_missing_leads", "arguments": "{}"}},
            ]}}]})
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"action":"reply","text":"ok"}'}}]})

    mode = {"refuse": False}

    def dispatch(request):
        if mode["refuse"]:
            return refuses(request)
        bodies.append(json.loads(request.content))
        return handler(request)

    install_transport(monkeypatch, dispatch)
    provider = ChatCompletionsProvider("https://example.invalid/v1", "m", "k", native_tools=True)
    assert provider.decide(context()).action == "check_missing_leads"
    body = bodies[-1]
    assert body["tool_choice"] == "auto" and body["parallel_tool_calls"] is False
    assert "termine com reply" in body["messages"][0]["content"]

    def refuses(request):
        body = json.loads(request.content)
        bodies.append(body)
        if "tools" in body:
            return httpx.Response(400, json={"error": {"message": "tools not supported"}})
        return handler(request)

    mode["refuse"] = True
    bodies.clear()
    assert provider.decide(context()) == Reply(text="ok")
    assert ["tools" in body for body in bodies] == [True, False]


def test_alibaba_uses_native_tools_by_default(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "openai_compatible")
    monkeypatch.setenv("LLM_BASE_URL", QWEN)
    monkeypatch.setenv("LLM_MODEL", "qwen3.7-plus")
    monkeypatch.delenv("LLM_NATIVE_TOOLS", raising=False)
    assert configured_provider().native_tools is True
    monkeypatch.setenv("LLM_NATIVE_TOOLS", "0")
    assert configured_provider().native_tools is False
    monkeypatch.setenv("LLM_BASE_URL", "https://example.invalid/v1")
    monkeypatch.delenv("LLM_NATIVE_TOOLS")
    assert configured_provider().native_tools is False


def sse(*chunks: dict) -> str:
    return "".join(f"data: {json.dumps(chunk)}\n\n" for chunk in chunks) + "data: [DONE]\n\n"


def test_stream_chunks_become_one_message():
    text = sse(
        {"choices": [{"delta": {"reasoning_content": "pensando"}}]},
        {"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "c1", "function": {"name": "rep", "arguments": '{"te'}}]}}]},
        {"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"name": "ly", "arguments": 'xt":"Oi"}'}}]}}]},
        {"choices": [], "usage": {"prompt_tokens": 10, "completion_tokens": 5}},
    )
    payload = read_stream(text.splitlines())
    message = payload["choices"][0]["message"]
    assert message["tool_calls"][0]["function"] == {"name": "reply", "arguments": '{"text":"Oi"}'}
    assert payload["usage"]["completion_tokens"] == 5
    assert native_decision(message) == Reply(text="Oi")


def test_chat_completions_web_search_keeps_sources_from_stream(monkeypatch):
    def handler(request):
        body = json.loads(request.content)
        assert request.url.path.endswith("/chat/completions")
        assert body["stream"] and body["enable_search"] and body["search_options"]["enable_source"]
        source = {"title": "Fonte", "url": "https://example.org/fonte"}
        data = sse(
            {"search_info": {"search_results": [source]}, "choices": []},
            {"choices": [{"delta": {"content": "Resumo com fonte."}}]},
        )
        return httpx.Response(200, text=data, headers={"content-type": "text/event-stream"})

    install_transport(monkeypatch, handler)
    monkeypatch.setenv("LLM_BUILTIN_TOOLS", "0")
    provider = ChatCompletionsProvider(QWEN, "qwen3.7-plus", "k")
    result = provider.run_builtin(BuiltinContext(tool="web_search", task="Preço", message="Preço"))
    assert result.text == "Resumo com fonte."
    assert [source.url for source in result.sources] == ["https://example.org/fonte"]


def test_hard_questions_think_with_streaming(monkeypatch):
    monkeypatch.delenv("LLM_THINKING", raising=False)
    monkeypatch.setenv("LLM_BUILTIN_TOOLS", "0")
    seen: list[dict] = []

    def handler(request):
        body = json.loads(request.content)
        seen.append(body)
        if body.get("stream"):
            return httpx.Response(200, text=sse(
                {"choices": [{"delta": {"content": "Analisei: o funil caiu no topo."}}]},
                {"choices": [], "usage": {"prompt_tokens": 10, "completion_tokens": 5}},
            ), headers={"content-type": "text/event-stream"})
        return httpx.Response(200, json={"choices": [{"message": {"content": "Oi!"}}]})

    install_transport(monkeypatch, handler)
    provider = ChatCompletionsProvider(QWEN, "qwen3.7-plus", "k", native_tools=True)
    assert provider.decide(context(think=True)) == Reply(text="Analisei: o funil caiu no topo.")
    assert seen[-1]["enable_thinking"] is True and seen[-1]["stream"] is True
    assert seen[-1]["stream_options"] == {"include_usage": True}
    provider.decide(context())
    assert seen[-1]["enable_thinking"] is False and "stream" not in seen[-1]
    # O raciocínio fica fora do prompt.
    assert "think" not in seen[-1]["messages"][1]["content"]

    monkeypatch.setenv("LLM_THINKING", "0")
    provider.decide(context(think=True))
    assert seen[-1]["enable_thinking"] is False and "stream" not in seen[-1]

    monkeypatch.setenv("LLM_THINKING", "manual")
    provider.decide(context(think=True))
    assert seen[-1]["enable_thinking"] is False and "stream" not in seen[-1]
    provider.decide(context(think_requested=True))
    assert seen[-1]["enable_thinking"] is True and seen[-1]["stream"] is True

    json_provider = ChatCompletionsProvider(QWEN, "qwen3.7-plus", "k")
    json_provider.decide(context(think_requested=True))
    assert seen[-1]["enable_thinking"] is True and seen[-1]["stream"] is True


@pytest.mark.parametrize(
    ("message", "tier", "think"),
    [
        ("oi", "rapido", False),
        ("Valeu, ZaiZai!", "rapido", False),
        ("Bom dia, tudo bem?", "rapido", False),
        ("Qual o horário da loja?", "rapido", False),
        ("que horas são?", "rapido", False),
        ("Quais as formas de pagamento?", "rapido", False),
        ("Qual é a regra de troca da loja?", "rapido", False),
        # Parece consulta, mas depende de outra fonte ou é um pedido.
        ("Qual o horário da reunião com a Ana?", None, False),
        ("Qual o telefone do cliente João?", None, False),
        ("Quem me chamou hoje?", None, False),
        ("ok, manda pra ela", None, False),
        ("beleza, envia", None, False),
        ("valeu, manda", None, False),
        ("Oi Lia, tudo bem?", "rapido", False),
        ("Me explica por que as vendas caíram esse mês", None, True),
        ("Me avisa todo dia às 8h se alguém comparar preço", None, True),
        ("Me manda o contrato da Joana", None, False),
        ("Monta um planejamento de conteúdo para dezembro", "avancado", True),
        ("Cria um contrato de aluguel completo", "avancado", True),
        ("Analisa as vendas do mês e compara com o anterior", "avancado", True),
        ("Vale a pena abrir uma segunda loja agora?", "avancado", True),
    ],
)
def test_router_picks_tier_and_thinking(message, tier, think):
    chosen = route(message)
    assert (chosen.tier, chosen.think) == (tier, think)


def test_router_never_skips_files():
    assert route("oi", files=1).tier is None
    assert route("ok", images=1).tier is None
    assert route("resume", files=2).think is True


@pytest.mark.parametrize("answer", ["sim", "pode ser", "isso", "ok", "fechou", "beleza", "o azul"])
def test_short_answer_keeps_the_level_of_the_work(answer):
    """O "sim" para um trabalho difícil é o trabalho difícil."""
    def turn(*newest_first):
        rows = [{"role": role, "content": content} for role, content in newest_first]
        return route_turn(answer, rows, 0, 0).tier

    offer = ("assistant", "Posso montar o contrato com esses dados?")
    assert turn(offer, ("user", "Cria um contrato de aluguel completo")) == "avancado"
    # Pergunta sobre um pedido comum: fica no nível do bot, sem descer.
    assert turn(("assistant", "Mando para a Joana?"), ("user", "Responde a Joana que chega amanhã")) is None
    assert turn(offer) is None


@pytest.mark.parametrize("message", ["oi", "bom dia", "valeu", "que horas são?"])
def test_greeting_is_not_an_answer(message):
    rows = [{"role": "assistant", "content": "Qual tamanho você usa?"}, {"role": "user", "content": "Quanto custa?"}]
    assert route_turn(message, rows, 0, 0).tier == "rapido"


def test_small_talk_after_a_finished_answer_is_cheap():
    rows = [{"role": "assistant", "content": "Pronto, o contrato está no arquivo."},
            {"role": "user", "content": "Cria um contrato de aluguel completo"}]
    assert route_turn("valeu", rows, 0, 0).tier == "rapido"
    assert route_turn("ok", rows, 0, 0).tier == "rapido"


class Looping:
    """Provedor que sempre roda código: o loop tem que parar e responder."""

    def __init__(self):
        self.calls = 0

    def decide(self, context):
        self.calls += 1
        return Builtin(tool="code_interpreter", task="calcular")

    def run_builtin(self, context):
        from app.providers import BuiltinResult, CodeRun

        return BuiltinResult(text="Deu 2.", code=[CodeRun(code="print(1+1)", output="2")])


@needs_database
def test_agent_loop_stops_at_the_step_limit(database):  # noqa: F811
    ana = login(client())
    assert ana.post("/api/chat", json={"content": "Calcula tudo"}).status_code == 204
    with database() as conn:
        row = conn.execute("SELECT id, company_id FROM conversations ORDER BY created_at DESC LIMIT 1").fetchone()
        provider = Looping()
        steps: list[str] = []
        chat.run_turn(conn, row["company_id"], row["id"], context(), [None], lambda: provider,
                      on_step=lambda bot, text: steps.append(text))
        messages = conn.execute(
            "SELECT content, payload FROM messages WHERE conversation_id = %s ORDER BY id DESC LIMIT %s",
            (row["id"], chat.MAX_STEPS),
        ).fetchall()
    assert provider.calls == chat.MAX_STEPS
    cards = [message for message in messages if (message["payload"] or {}).get("step")]
    assert len(cards) == chat.MAX_STEPS - 1
    # A última etapa vira a resposta final, com o código que rodou.
    assert messages[0]["content"] == "Deu 2." and "step" not in messages[0]["payload"]
    assert "Rodando código…" in steps


@needs_database
def test_memory_is_saved_used_and_deleted(database):  # noqa: F811
    ana = login(client())
    sent = ana.post("/api/chat", json={"content": "Lembra que a loja abre às 9h de segunda a sábado"})
    assert sent.status_code == 204, sent.text
    status, answer = ana.get("/api/chat").json()[-2:]
    assert status["kind"] == "status" and "Guardei na memória" in status["content"]
    assert "lembrar" in answer["content"]
    assert answer["payload"]["suggestions"] == ["O que você lembra sobre mim?"]

    items = ana.get("/api/memories").json()
    assert [item["content"] for item in items] == ["a loja abre às 9h de segunda a sábado"]
    assert items[0]["saved_by"] == "ZaiZai"

    # Repetido não duplica.
    ana.post("/api/chat", json={"content": "Lembra que a loja abre às 9h de segunda a sábado"})
    assert len(ana.get("/api/memories").json()) == 1

    ana.post("/api/chat", json={"content": "O que você lembra sobre mim?"})
    assert "1. a loja abre às 9h" in ana.get("/api/chat").json()[-1]["content"]

    ana.post("/api/chat", json={"content": "Esquece o item 1"})
    assert ana.get("/api/memories").json() == []

    ana.post("/api/chat", json={"content": "Lembra que eu prefiro Pix"})
    item = ana.get("/api/memories").json()[0]
    assert ana.delete(f"/api/memories/{item['id']}").status_code == 204
    assert ana.delete(f"/api/memories/{item['id']}").status_code == 404
    ana.post("/api/chat", json={"content": "Lembra que eu prefiro Pix"})
    assert ana.delete("/api/memories").status_code == 204
    assert ana.get("/api/memories").json() == []


@needs_database
def test_agent_docs_round_trip_and_context_budget(database):  # noqa: F811
    ana = login(client())
    assert ana.get("/api/me/agent-docs").json() == {
        "agents": "", "memory": "", "history_limit": 80, "history_chars": 48_000,
    }
    saved = ana.put("/api/me/agent-docs", json={
        "agents": "Responda direto ao ponto.", "memory": "A loja abre às 9h.",
        "history_limit": 20, "history_chars": 16_000,
    })
    assert saved.status_code == 200, saved.text
    assert saved.json()["agents"] == "Responda direto ao ponto."
    assert saved.json()["history_limit"] == 20
    # Parcial: só o limite muda; os documentos ficam.
    partial = ana.put("/api/me/agent-docs", json={"history_limit": 160})
    assert partial.json()["history_limit"] == 160
    assert partial.json()["history_chars"] == 16_000
    assert partial.json()["memory"] == "A loja abre às 9h."
    # Fora da faixa é recusado.
    assert ana.put("/api/me/agent-docs", json={"history_limit": 5}).status_code == 422
    # O medidor de contexto reflete o orçamento escolhido.
    state = ana.get("/api/chat/state").json()
    assert state["context"]["limit"] == 160
    assert state["context"]["chars_limit"] == 16_000


@needs_database
def test_trivial_message_is_charged_at_the_fast_tier(database):  # noqa: F811
    ana = login(client())
    bot = ana.post("/api/bots", json={
        "name": "Rafa", "instructions": "Atendimento", "focus": "research", "tone": "friendly",
        "model_tier": "avancado",
    })
    assert bot.status_code in {200, 201}, bot.text
    bot_id = bot.json()["id"]
    ana.post("/api/chat", json={"content": "valeu!", "bot_id": bot_id})
    ana.post("/api/chat", json={"content": "Me ajuda com uma dúvida", "bot_id": bot_id})
    with database() as conn:
        tiers = [row["tier"] for row in conn.execute(
            "SELECT tier FROM credit_ledger WHERE kind = 'reply' ORDER BY id").fetchall()]
    assert tiers == ["rapido", "avancado"]


@needs_database
def test_chat_keeps_answering_after_the_window_closes(database, monkeypatch):  # noqa: F811
    """A resposta roda em segundo plano: a requisição volta na hora e o bot termina sozinho."""
    import time

    monkeypatch.setenv("CHAT_BACKGROUND", "1")
    ana = login(client())
    sent = ana.post("/api/chat", json={"content": "Calcula 10 + 20,5 pra mim"})
    assert sent.status_code == 202, sent.text
    for _ in range(100):
        if not ana.get("/api/chat/state").json()["busy"]:
            break
        time.sleep(0.1)
    assert ana.get("/api/chat/state").json()["busy"] is False
    assert "30.5" in ana.get("/api/chat").json()[-1]["content"]


def test_news_use_web_search_not_images():
    from app.providers import BUILTIN_TOOLS, MockProvider, parse_responses

    ctx = context(message="Me manda as notícias do dia", builtin_tools=list(BUILTIN_TOOLS))
    decision = MockProvider().choose(ctx)
    assert isinstance(decision, Builtin) and decision.tool == "web_search"
    assert "link direto" in decision.task and ctx.message in decision.task
    tools = action_tools(ctx)
    assert "web_pesquisar" in names(tools) and "imagens_buscar" not in names(tools)
    search = next(tool for tool in tools if tool["function"]["name"] == "web_pesquisar")
    assert search["function"]["parameters"]["required"] == ["query"]
    assert "notícias de hoje" in search["function"]["description"]
    # Pedido explícito de fotos continua indo para a busca de imagens.
    photos = context(message="Busca imagens de ipê amarelo", builtin_tools=list(BUILTIN_TOOLS))
    assert MockProvider().choose(photos).tool == "web_search_image"
    assert "imagens_buscar" in names(action_tools(photos))

    result = parse_responses({"output": [
        {"type": "web_search_call", "status": "completed", "action": {"sources": [
            {"type": "url", "url": "https://g1.globo.com/a", "title": "G1"},
        ]}},
        {"type": "message", "content": [{"type": "output_text", "text": "Manchetes de hoje...", "annotations": [
            {"type": "url_citation", "url": "https://folha.uol.com.br/b", "title": "Folha"},
            {"type": "url_citation", "url": "https://g1.globo.com/a", "title": "G1"},
        ]}]},
    ]})
    assert [source.url for source in result.sources] == ["https://g1.globo.com/a", "https://folha.uol.com.br/b"]


@needs_database
def test_news_answer_shows_sources(database):  # noqa: F811
    ana = login(client())
    assert ana.post("/api/chat", json={"content": "Quais as notícias do dia?"}).status_code == 204
    messages = ana.get("/api/chat").json()
    assert len(messages) == 2
    answer = messages[-1]
    assert answer["payload"]["builtin_tool"] == "web_search"
    assert len(answer["payload"]["sources"]) == 3 and "found_images" not in answer["payload"]
    assert "principais notícias" in answer["content"]
