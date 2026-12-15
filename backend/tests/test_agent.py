"""Anexos no chat, plugins e o modo agente (o bot usando o próprio navegador)."""

import base64
import json
from io import BytesIO

import httpx
import pytest
from pypdf import PdfReader

from app import agent, jobs
from app.db import connect
from app.providers import (
    BotProfile,
    Browse,
    Builtin,
    BuiltinResult,
    ChatCompletionsProvider,
    ChatContext,
    Click,
    FileContent,
    Finish,
    GoTo,
    ImageInput,
    MakeFile,
    MockProvider,
    PageNeedsBrowser,
    ProviderError,
    ReadPage,
    Reply,
    Scroll,
    parse_step,
)
from tests.test_flow import client, database, login  # noqa: F401
from tests.test_flow import pytestmark as needs_database

CSV = "nome,telefone\nMaria,1199\nJoão,1188\n".encode()


def upload(browser, data=CSV, name="clientes.csv", mime="text/csv"):
    return browser.post(
        "/api/attachments",
        content=data,
        headers={"Content-Type": mime, "X-File-Name": name},
    )


def new_bot(browser, name="Lia"):
    response = browser.post(
        "/api/bots",
        json={"name": name, "focus": "messages", "instructions": "Cuide do WhatsApp."},
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def test_steps_accept_extra_fields_and_reject_unknown_actions():
    assert parse_step('```json\n{"do":"click","index":4,"reason":"abrir"}\n```') == Click(
        do="click", index=4
    )
    with pytest.raises(ValueError):
        parse_step('{"do":"pay","amount":10}')


def test_mock_agent_searches_scrolls_and_reports():
    from app.providers import BrowseContext, GoTo, PageSnapshot, Scroll

    bot = BotProfile(name="Lia", instructions="x", focus="messages")
    blank = PageSnapshot(url="about:blank", title="", text="", elements=[])
    context = BrowseContext(
        goal="preço do café", bot=bot, page=blank, done_steps=[], step=0, max_steps=5
    )
    assert isinstance(MockProvider().browse_step(context), GoTo)
    page = PageSnapshot(url="https://example.com/", title="Café", text="Café a R$ 20", elements=[])
    assert isinstance(
        MockProvider().browse_step(context.model_copy(update={"page": page, "step": 1})), Scroll
    )
    done = MockProvider().browse_step(context.model_copy(update={"page": page, "step": 2}))
    assert isinstance(done, Finish) and "example.com" in done.summary


def test_images_go_to_the_model_as_image_parts(monkeypatch):
    seen = []

    def handler(request):
        seen.append(json.loads(request.content))
        return httpx.Response(
            200, json={"choices": [{"message": {"content": '{"action":"reply","text":"Oi"}'}}]}
        )

    real = httpx.Client
    monkeypatch.setattr(
        "app.providers.httpx.Client",
        lambda **options: real(transport=httpx.MockTransport(handler), **options),
    )
    context = ChatContext(
        history=[],
        recent_checks=[],
        message="O que tem na foto?",
        images=[ImageInput(name="a.png", mime="image/png", data="aGk=")],
    )
    ChatCompletionsProvider("https://example.invalid/v1", "m", "k").decide(context)
    content = seen[0]["messages"][1]["content"]
    assert content[1] == {"type": "image_url", "image_url": {"url": "data:image/png;base64,aGk="}}
    # A imagem não é repetida dentro do JSON do contexto.
    assert "aGk=" not in content[0]["text"]


@needs_database
def test_library_lists_sent_and_generated_files(database):  # noqa: F811
    from app import attachments as attachments_module
    from app.providers import python_sandbox

    ana = login(client())
    info = upload(ana).json()
    assert ana.post(
        "/api/chat", json={"content": "olha a planilha", "attachment_ids": [info["id"]]},
    ).status_code == 204
    with database() as conn:
        conv = conn.execute(
            """SELECT c.id, c.company_id FROM conversations c JOIN users u ON u.id = c.user_id
               WHERE u.email = 'ana@demo.local' LIMIT 1"""
        ).fetchone()
        assert conv is not None
        attachments_module.deliver_artifacts(
            conn, conv["company_id"], conv["id"],
            [python_sandbox.SandboxFile("resumo.md", b"# Resumo\n\n- item\n")], "ZaiZai",
        )

    library = ana.get("/api/attachments/library").json()
    by_name = {item["name"]: item for item in library["items"]}
    assert by_name["clientes.csv"]["origin"] == "sent"
    assert by_name["resumo.md"]["origin"] == "generated"
    assert by_name["resumo.md"]["created_at"]

    sent_only = ana.get("/api/attachments/library", params={"kind": "sent"}).json()
    assert [item["name"] for item in sent_only["items"]] == ["clientes.csv"]
    sheets = ana.get("/api/attachments/library", params={"kind": "sheet"}).json()
    assert [item["name"] for item in sheets["items"]] == ["clientes.csv"]
    searched = ana.get("/api/attachments/library", params={"q": "resumo"}).json()
    assert [item["name"] for item in searched["items"]] == ["resumo.md"]
    paged = ana.get("/api/attachments/library", params={"limit": 1, "offset": 1}).json()
    assert paged["total"] == 2 and len(paged["items"]) == 1

    bruno = login(client(), "bruno@demo.local")
    assert bruno.get("/api/attachments/library").json()["items"] == []


@needs_database
def test_attachments_reach_the_ai_and_stay_private(database):  # noqa: F811
    ana = login(client())
    response = upload(ana)
    assert response.status_code == 201, response.text
    info = response.json()
    assert info["name"] == "clientes.csv" and info["mime"] == "text/csv"

    sent = ana.post("/api/chat", json={"content": "", "attachment_ids": [info["id"]]})
    assert sent.status_code == 204, sent.text
    messages = ana.get("/api/chat").json()
    question, answer = messages[-2], messages[-1]
    assert question["payload"]["attachments"][0]["id"] == info["id"]
    assert "clientes.csv" in answer["content"] and "3 linhas" in answer["content"]

    download = ana.get(f"/api/attachments/{info['id']}")
    assert download.content == CSV
    assert download.headers["content-disposition"].startswith("attachment")

    bruno = login(client(), "bruno@demo.local")
    assert bruno.get(f"/api/attachments/{info['id']}").status_code == 404
    stolen = bruno.post("/api/chat", json={"content": "oi", "attachment_ids": [info["id"]]})
    assert stolen.status_code == 404
    assert upload(ana, b"MZ", "app.exe", "application/x-msdownload").status_code == 422
    assert ana.post("/api/chat", json={"content": ""}).status_code == 422
    assert ana.post("/api/chat", json={"content": "oi", "plugins": ["nada"]}).status_code == 422


@needs_database
def test_zaizai_points_to_a_bot_for_browsing(database):  # noqa: F811
    ana = login(client())
    assert ana.post("/api/chat", json={"content": "pesquisa isso", "agent": True}).status_code == 204
    reply = ana.get("/api/chat").json()[-1]
    assert reply["bot_name"] == "ZaiZai" and "navegador próprio" in reply["content"]
    with database() as conn:
        assert not jobs.process_one(conn)


class FakeBrowser:
    """Serviço de navegador em memória: guarda os passos e simula a pausa da pessoa."""

    def __init__(self, states=None):
        self.url = "about:blank"
        self.acts = []
        self.states = list(states or [])
        self.finished = False

    def install(self, monkeypatch):
        monkeypatch.setattr("app.browser.agent_start", lambda *args: None)
        monkeypatch.setattr("app.browser.agent_state", self.state)
        monkeypatch.setattr("app.browser.agent_snapshot", self.snapshot)
        monkeypatch.setattr("app.browser.agent_act", self.act)
        monkeypatch.setattr("app.browser.agent_finish", self.finish)
        monkeypatch.setattr(agent, "PAUSE_POLL", 0)

    def state(self, bot_id):
        return self.states.pop(0) if self.states else {"paused": False}

    def snapshot(self, bot_id):
        return {"url": self.url, "title": "Busca", "text": "Resultado: café", "elements": []}

    def act(self, bot_id, step, label):
        self.acts.append(label)
        if step["do"] == "navigate":
            self.url = step["url"]
        return {"ok": True}

    def finish(self, bot_id):
        self.finished = True


@needs_database
def test_agent_mode_browses_live_and_reports(database, monkeypatch):  # noqa: F811
    ana = login(client())
    bot_id = new_bot(ana)
    sent = ana.post(
        "/api/chat",
        json={"content": "Veja as conversas novas", "bot_id": bot_id, "plugins": ["whatsapp"], "agent": True},
    )
    assert sent.status_code == 204, sent.text
    messages = ana.get("/api/chat", params={"bot_id": bot_id}).json()
    assert len(messages) >= 2, messages
    assert messages[-2]["payload"] == {"plugins": ["WhatsApp"], "agent": True}
    card = messages[-1]
    assert card["kind"] == "browse" and card["payload"]["status"] == "queued"
    assert card["payload"]["bot_id"] == bot_id

    fake = FakeBrowser()
    fake.install(monkeypatch)
    with database() as conn:
        assert jobs.process_one(conn)
    assert fake.acts == ["Abrindo web.whatsapp.com", "Rolando a página", "Rolando a página"]
    assert fake.finished
    messages = ana.get("/api/chat", params={"bot_id": bot_id}).json()
    card = next(message for message in messages if message["kind"] == "browse")
    assert card["payload"]["status"] == "done"
    assert card["payload"]["steps"] == fake.acts
    assert messages[-1]["bot_name"] == "Lia" and "web.whatsapp.com" in messages[-1]["content"]


@needs_database
@pytest.mark.parametrize("delivery", ["pdf", "calculation"])
def test_browser_result_continues_the_original_request(database, monkeypatch, delivery):  # noqa: F811
    site = "https://zaizai-lp.xunseen.com"
    prices = f"{site}/planos"
    question = {
        "pdf": f"Abra {site}, confira o preço e gere um PDF com o valor e a fonte.",
        "calculation": f"Abra {site}, confira o preço mensal, calcule o total de 12 meses e me diga o valor.",
    }[delivery]
    report = "O plano custa R$ 20 por mês."

    class Provider(MockProvider):
        def decide(self, context):
            assert context.message == question
            if not context.tool_results:
                return Browse(goal="Conferir o preço mensal do plano", url=site)
            browser_result = context.tool_results[0]
            assert browser_result.tool == "browse"
            assert browser_result.result == report
            assert browser_result.sources == [site, prices]
            if delivery == "pdf":
                return MakeFile(name="Preços", format="pdf", brief="Relatório com preço e fonte.")
            if len(context.tool_results) == 1:
                return Builtin(tool="code_interpreter", task="Calcule o preço em 12 meses")
            assert context.tool_results[-1].tool == "code_interpreter"
            return Reply(text=f"{context.tool_results[-1].result} — {browser_result.sources[-1]}")

        def browse_step(self, context):
            if context.page.url == site:
                return GoTo(do="navigate", url=prices)
            assert [page.url for page in context.visited_pages] == [site]
            return Finish(do="done", summary=report)

        def write_file(self, context):
            assert context.message == question
            assert context.tool_results[0].result == report
            assert context.tool_results[0].sources[-1] == prices
            return FileContent(text=f"# Preços\n\n{report}\n\n{prices}")

        def run_builtin(self, context):
            assert context.tool_results[0].result == report
            return BuiltinResult(text="O total é R$ 240.")

    fake = FakeBrowser()
    fake.install(monkeypatch)
    monkeypatch.setattr("app.integrations.configured_provider", lambda _tier: Provider())
    ana = login(client())
    bot_id = new_bot(ana)
    sent = ana.post("/api/chat", json={"content": question, "bot_id": bot_id, "agent": True})
    assert sent.status_code == 204, sent.text

    if delivery == "pdf":
        # Simula a queda depois de salvar o resultado, antes da próxima decisão do agente.
        def interrupted(*args):
            raise RuntimeError("worker reiniciou")

        with monkeypatch.context() as patch:
            patch.setattr(jobs, "resume_browse", interrupted)
            with database() as conn, pytest.raises(RuntimeError, match="worker reiniciou"):
                jobs.process_one(conn)

    with database() as conn:
        assert jobs.process_one(conn)
        assert not jobs.process_one(conn)
    assert fake.acts == ["Abrindo zaizai-lp.xunseen.com", "Abrindo zaizai-lp.xunseen.com"]
    messages = ana.get("/api/chat", params={"bot_id": bot_id}).json()
    assert messages[1]["payload"]["status"] == "done"
    assert sum(message["role"] == "user" for message in messages) == 1
    answer = messages[-1]
    if delivery == "pdf":
        info, = answer["payload"]["attachments"]
        pdf = ana.get(f"/api/attachments/{info['id']}")
        assert pdf.status_code == 200 and info["mime"] == "application/pdf"
        contents = PdfReader(BytesIO(pdf.content)).pages[0].extract_text()
        assert report in contents and prices in contents
    else:
        assert answer["content"] == f"O total é R$ 240. — {prices}"


@needs_database
@pytest.mark.parametrize("mode,wants_print", [("bottom", True), ("stuck", False), ("budget", True)])
def test_scroll_preserves_findings_and_requested_capture(database, monkeypatch, mode, wants_print):  # noqa: F811
    site = "https://zaizai-lp.xunseen.com/"
    screenshot_calls = []
    decisions = []
    if mode == "budget":
        monkeypatch.setattr(agent, "MAX_STEPS", 3)
    png = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/fjkAAAAASUVORK5CYII="
    )

    class Provider(MockProvider):
        def decide(self, context):
            if not context.tool_results:
                return Browse(goal="Leia o plano na página", url=site)
            assert context.tool_results[0].arguments["screenshot"] is wants_print
            assert context.tool_results[0].arguments["partial"] is True
            if mode == "budget":
                assert "Plano anual R$ 240" in context.tool_results[0].result
                assert "Benefício extra" in context.tool_results[0].result
            return super().decide(context)

        def browse_step(self, context):
            decisions.append(context.unavailable_scroll)
            assert context.capture_page is wants_print
            return Scroll(do="scroll", direction="down")

    class BottomBrowser(FakeBrowser):
        def snapshot(self, bot_id):
            return {
                **super().snapshot(bot_id),
                "scroll_y": len(self.acts) * 100 if mode == "budget" else 1200,
                "scroll_max_y": 1200 if mode == "bottom" else 2000,
                "text": "Plano anual R$ 240",
                "viewport_text": "Benefício extra" if mode == "budget" and len(self.acts) >= 2 else "Plano anual R$ 240",
            }

        def screenshot(self, bot_id):
            screenshot_calls.append(bot_id)
            return png

    fake = BottomBrowser()
    fake.install(monkeypatch)
    monkeypatch.setattr("app.browser.agent_screenshot", fake.screenshot)
    monkeypatch.setattr("app.integrations.configured_provider", lambda _tier: Provider())
    ana = login(client())
    bot_id = new_bot(ana)
    question = f"Abra {site} e confira o plano."
    if wants_print:
        question += " Mande um print da página inteira."
    sent = ana.post("/api/chat", json={"content": question, "bot_id": bot_id, "agent": True})
    assert sent.status_code == 204, sent.text

    with database() as conn:
        assert jobs.process_one(conn)
        assert not jobs.process_one(conn)
    scrolls, expected_decisions = {
        "bottom": (0, [["down"], ["down"]]),
        "stuck": (1, [[], ["down"], ["down"]]),
        "budget": (3, [[], [], []]),
    }[mode]
    assert fake.acts == ["Abrindo zaizai-lp.xunseen.com"] + ["Rolando a página"] * scrolls
    assert decisions == expected_decisions
    assert len(screenshot_calls) == int(wants_print)
    messages = ana.get("/api/chat", params={"bot_id": bot_id}).json()
    assert messages[1]["payload"]["status"] == "partial"
    assert "Plano anual R$ 240" in messages[-1]["content"]
    if wants_print:
        attachments = messages[-2]["payload"]["attachments"]
        assert attachments[0]["name"] == "captura-pagina-inteira.png"
        image = ana.get(f"/api/attachments/{attachments[0]['id']}")
        assert image.status_code == 200 and image.content == png


@needs_database
@pytest.mark.parametrize("control", [None, "pause", "stop"])
def test_read_only_browser_resumes_with_evidence_after_worker_restart(database, monkeypatch, control):  # noqa: F811
    from psycopg.types.json import Jsonb

    site = "https://example.org/guia"

    class Provider(MockProvider):
        def decide(self, context):
            if context.tool_results:
                return Reply(text="Usei o resultado da leitura retomada.")
            return ReadPage(url=site)

        def read_page(self, url):
            raise PageNeedsBrowser("Página sem texto na leitura direta.")

        def browse_step(self, context):
            assert context.step == 2
            assert "Preço coletado antes do reinício" in context.visited_pages[0].text
            return Finish(do="done", summary="Manual consultado.")

    fake = FakeBrowser()
    fake.install(monkeypatch)
    monkeypatch.setattr("app.integrations.configured_provider", lambda _tier: Provider())
    ana = login(client())
    bot_id = new_bot(ana)
    posted = ana.post("/api/chat", json={"content": f"Leia {site}", "bot_id": bot_id, "agent": True})
    assert posted.status_code == 204
    checkpoint = {
        "pages": [{"url": site, "title": "Guia", "text": "Preço coletado antes do reinício"}],
        "thought": 2, "spent": "0",
    }
    with database() as conn, conn.transaction():
        row = conn.execute(
            """UPDATE agent_jobs SET state = 'running', payload = payload || %s
               RETURNING id, payload->>'read_only' AS readonly""", (Jsonb({"browse_checkpoint": checkpoint}),),
        ).fetchone()
        assert row["readonly"] == "true"
    if control:
        fake.url = site
        state = {"run_id": row["id"], "paused": control == "pause", "stopped": control == "stop"}
        fake.states = [state, state]
        if control == "pause":
            resumed = False

            def resume_after_pause(bot):
                nonlocal resumed
                if fake.states:
                    return fake.state(bot)
                if not resumed:
                    page = ana.get("/api/chat", params={"bot_id": bot_id}).json()[1]
                    assert page["payload"]["status"] == "paused"
                    resumed = True
                assert not fake.acts
                return {"run_id": row["id"]}

            monkeypatch.setattr("app.browser.agent_state", resume_after_pause)
    with database() as conn:
        assert jobs.process_one(conn)
        assert not jobs.process_one(conn)
    chat = ana.get("/api/chat", params={"bot_id": bot_id}).json()
    if control:
        assert not fake.acts
    if control == "stop":
        assert chat[1]["payload"]["status"] == "stopped"
        assert "Parei de usar o navegador" in chat[-1]["content"]
    else:
        assert chat[1]["payload"]["status"] == "done"
        assert chat[-1]["content"] == "Usei o resultado da leitura retomada."


@needs_database
@pytest.mark.parametrize("rollback", [False, True])
def test_read_only_browser_charges_and_checkpoints_in_the_same_transaction(database, monkeypatch, rollback):  # noqa: F811
    from decimal import Decimal

    from app.usage import UsageEvent, record

    site = "https://example.org/guia"

    class Provider(MockProvider):
        def decide(self, context):
            return Reply(text="Li o guia.") if context.tool_results else ReadPage(url=site)

        def read_page(self, url):
            raise PageNeedsBrowser("A página precisa de navegador.")

        def browse_step(self, context):
            record(UsageEvent("mock", "navegacao", 200, 1))
            return Scroll(do="scroll", direction="down") if context.step == 0 else Finish(do="done", summary="Li o guia.")

    class Browser(FakeBrowser):
        def act(self, bot_id, instruction, label):
            if instruction["do"] == "scroll":
                with database() as other:
                    row = other.execute(
                        """SELECT payload->'browse_checkpoint' AS checkpoint,
                                  (SELECT sum(credits) FROM credit_ledger WHERE kind = 'agent') AS charged
                           FROM agent_jobs WHERE bot_id = %s""", (bot_id,),
                    ).fetchone()
                assert row["checkpoint"]["thought"] == 1
                assert Decimal(row["checkpoint"]["spent"]) == row["charged"] > 0
            return super().act(bot_id, instruction, label)

    fake = Browser()
    fake.install(monkeypatch)
    if rollback:
        original = agent.Run.save_checkpoint

        def abort(self, thought):
            original(self, thought)
            raise RuntimeError("simula falha entre o débito e o commit")

        monkeypatch.setattr(agent.Run, "save_checkpoint", abort)
    monkeypatch.setattr("app.integrations.configured_provider", lambda _tier: Provider())
    ana = login(client())
    bot_id = new_bot(ana)
    assert ana.post("/api/chat", json={"content": f"Leia {site}", "bot_id": bot_id, "agent": True}).status_code == 204
    with database() as conn:
        assert jobs.process_one(conn)
        count = conn.execute("SELECT count(*) AS n FROM credit_ledger WHERE kind = 'agent'").fetchone()["n"]
    assert count == (0 if rollback else 2)
    card = ana.get("/api/chat", params={"bot_id": bot_id}).json()[1]
    assert card["payload"]["status"] == ("error" if rollback else "done")


@needs_database
def test_edit_cancels_a_queued_browser_and_preserves_message_options(database, monkeypatch):  # noqa: F811
    class Provider(MockProvider):
        def decide(self, context):
            if context.message == "Pesquisa original":
                return Browse(goal="Leia a página")
            assert context.message == "Pesquisa corrigida"
            assert context.agent_mode
            assert [plugin.id for plugin in context.plugins] == ["whatsapp"]
            assert [item.name for item in context.attachments] == ["clientes.csv"]
            assert all(item.content != "Pesquisa original" for item in context.history)
            return Reply(text="Recebi a edição.")

    monkeypatch.setattr("app.integrations.configured_provider", lambda _tier: Provider())
    ana = login(client())
    bot_id = new_bot(ana)
    attachment = upload(ana).json()
    response = ana.post("/api/chat", json={
        "content": "Pesquisa original", "bot_id": bot_id, "agent": True,
        "plugins": ["whatsapp"], "attachment_ids": [attachment["id"]],
    })
    assert response.status_code == 204, response.text
    question, card = ana.get("/api/chat", params={"bot_id": bot_id}).json()
    assert ana.get("/api/chat/state", params={"bot_id": bot_id}).json()["browsing"]
    bruno = login(client(), "bruno@demo.local")
    assert bruno.post("/api/chat", json={
        "bot_id": bot_id, "content": "Não deveria editar", "edit_id": question["id"],
    }).status_code == 404
    edited = ana.post("/api/chat", json={
        "bot_id": bot_id, "content": "Pesquisa corrigida", "edit_id": question["id"],
    })
    assert edited.status_code == 204, edited.text
    messages = ana.get("/api/chat", params={"bot_id": bot_id}).json()
    assert messages[0]["content"] == "Pesquisa original"
    assert messages[1]["id"] == card["id"] and messages[1]["payload"]["status"] == "stopped"
    assert messages[-2]["payload"]["edited"] is True
    assert messages[-2]["payload"]["attachments"] == [attachment]
    assert messages[-1]["content"] == "Recebi a edição."
    with database() as conn:
        assert not jobs.process_one(conn)


@needs_database
def test_stop_discards_the_next_browser_action(database, monkeypatch):  # noqa: F811
    ana = login(client())
    bot_id = new_bot(ana)
    fake = FakeBrowser()
    fake.install(monkeypatch)
    started_runs = []
    stopped_runs = []
    monkeypatch.setattr("app.browser.agent_start", lambda target, name, goal, run_id:
                        started_runs.append((str(target), run_id)))
    monkeypatch.setattr("app.browser.stop_run", lambda target, run_id: stopped_runs.append((str(target), run_id)))

    class Provider(MockProvider):
        def decide(self, context):
            return Browse(goal="Leia a página", url="https://example.com")

        def browse_step(self, context):
            assert ana.post("/api/chat/stop", json={"bot_id": bot_id}).status_code == 204
            return Scroll(do="scroll", direction="down")

    monkeypatch.setattr("app.integrations.configured_provider", lambda _tier: Provider())
    sent = ana.post("/api/chat", json={"content": "Abra o site", "bot_id": bot_id, "agent": True})
    assert sent.status_code == 204, sent.text
    with database() as conn:
        assert jobs.process_one(conn)
        assert not jobs.process_one(conn)
    assert len(started_runs) == 1 and started_runs == stopped_runs
    assert fake.acts == ["Abrindo example.com"] and fake.finished
    messages = ana.get("/api/chat", params={"bot_id": bot_id}).json()
    assert len(messages) == 2 and messages[-1]["payload"]["status"] == "stopped"
    assert ana.get("/api/chat/state", params={"bot_id": bot_id}).json()["busy"] is False


@needs_database
def test_edit_ignores_a_reply_from_the_cancelled_background_turn(database, monkeypatch):  # noqa: F811
    from threading import Event
    from time import monotonic, sleep

    started = Event()
    release = Event()

    class Provider(MockProvider):
        def decide_streaming(self, context, emit):
            if context.message == "Pergunta original":
                started.set()
                if not release.wait(8):
                    raise RuntimeError("teste não liberou o turno")
                emit("Resposta antiga indevida")
                return Reply(text="Resposta antiga indevida")
            return Reply(text="Resposta nova")

    monkeypatch.setenv("CHAT_BACKGROUND", "1")
    monkeypatch.setattr("app.integrations.configured_provider", lambda _tier: Provider())
    with client() as ana:
        login(ana)
        assert ana.post("/api/chat", json={"content": "Pergunta original"}).status_code == 202
        try:
            assert started.wait(4)
            original = ana.get("/api/chat").json()[-1]["id"]
            assert ana.post("/api/chat", json={"content": "Pergunta editada", "edit_id": original}).status_code == 202
        finally:
            release.set()
        deadline = monotonic() + 8
        while ana.get("/api/chat/state").json()["busy"] and monotonic() < deadline:
            sleep(0.05)
        messages = ana.get("/api/chat").json()
        assert [item["content"] for item in messages] == ["Pergunta original", "Pergunta editada", "Resposta nova"]


@needs_database
def test_taking_control_pauses_and_stop_ends_the_agent(database, monkeypatch):  # noqa: F811
    ana = login(client())
    bot_id = new_bot(ana)
    ana.post("/api/chat", json={"content": "pesquisa café", "bot_id": bot_id, "agent": True})
    fake = FakeBrowser(states=[{"paused": True}, {"paused": True}, {"stopped": True}])
    fake.install(monkeypatch)
    with database() as conn:
        assert jobs.process_one(conn)
    assert fake.acts == [] and fake.finished
    messages = ana.get("/api/chat", params={"bot_id": bot_id}).json()
    card = next(message for message in messages if message["kind"] == "browse")
    assert card["payload"]["status"] == "stopped"
    assert messages[-1]["content"] == "Parei de usar o navegador, como você pediu."


@needs_database
def test_provider_failure_ends_the_card_with_the_error(database, monkeypatch):  # noqa: F811
    ana = login(client())
    bot_id = new_bot(ana)
    ana.post("/api/chat", json={"content": "pesquisa café", "bot_id": bot_id, "agent": True})
    FakeBrowser().install(monkeypatch)

    class Broken:
        def browse_step(self, context):
            raise ProviderError("A IA respondeu um passo de navegação inválido.")

    monkeypatch.setattr("app.integrations.configured_provider", lambda _tier: Broken())
    with database() as conn:
        assert jobs.process_one(conn)
    messages = ana.get("/api/chat", params={"bot_id": bot_id}).json()
    assert messages[-1]["content"] == "A IA respondeu um passo de navegação inválido."
    card = next(message for message in messages if message["kind"] == "browse")
    assert card["payload"]["status"] == "error"


@needs_database
def test_browser_proposal_requires_the_mode_to_be_enabled(database, monkeypatch):  # noqa: F811
    class AlwaysBrowse:
        def decide(self, context):
            return Browse(goal="Leia a previsão do tempo.")

    monkeypatch.setattr("app.integrations.configured_provider", lambda _tier: AlwaysBrowse())
    ana = login(client())
    bot_id = new_bot(ana)
    response = ana.post("/api/chat", json={"content": "Oi", "bot_id": bot_id, "agent": False})
    assert response.status_code == 204
    assert ana.get("/api/chat", params={"bot_id": bot_id}).json()[-1]["kind"] == "text"
    with database() as conn:
        assert not jobs.process_one(conn)


@needs_database
@pytest.mark.usefixtures("database")
@pytest.mark.parametrize(("agent_mode", "specialist", "search", "message", "expected"), [
    (True, True, False, "Leia https://example.org/guia", True),
    (True, True, True, "Pesquise https://example.org/guia", True),
    (False, True, False, "Leia https://example.org/guia", False),
    (True, False, True, "Pesquise https://example.org/guia", False),
    (True, True, True, "Pesquise as notícias do dia", False),
    (True, True, False, "Leia https://example.org/outro", False),
    (True, True, True, "Pesquise https://127.0.0.1/admin", False),
])
def test_browser_fallback_requires_a_specialist_and_an_explicit_public_page(
    monkeypatch, agent_mode, specialist, search, message, expected,
):
    class FailedConsultation(MockProvider):
        def decide(self, context):
            if context.tool_results:
                return Reply(text="A consulta não trouxe resultados.")
            return ReadPage(url="https://example.org/guia")

        def read_page(self, url):
            raise PageNeedsBrowser("Página sem texto.")

        def run_builtin(self, context):
            raise ProviderError("Busca indisponível.")

        def browse_step(self, context):
            return Click(do="click", index=1)

    monkeypatch.setattr("app.integrations.configured_provider", lambda _tier: FailedConsultation())
    ana = login(client())
    bot_id = new_bot(ana) if specialist else None
    sent = ana.post("/api/chat", json={
        "content": message, "bot_id": bot_id, "agent": agent_mode, "search_web": search,
    })
    assert sent.status_code == 204, sent.text
    params = {"bot_id": bot_id} if bot_id else {}
    messages = ana.get("/api/chat", params=params).json()
    cards = [message for message in messages if message["kind"] == "browse"]
    assert bool(cards) is expected
    if expected:
        fake = FakeBrowser()
        fake.install(monkeypatch)
        with connect() as conn:
            assert jobs.process_one(conn)
        assert fake.acts == ["Abrindo example.org"]
        recent = ana.get("/api/chat", params=params).json()
        assert "precisa de interação" in recent[-1]["content"]


@needs_database
def test_approved_delegation_is_private_and_recovers_after_restart(database):  # noqa: F811
    ana = login(client())
    bruno = login(client(), "bruno@demo.local")
    target = new_bot(ana)
    task = {"target_id": target, "task": "Escreva um resumo para a equipe."}
    assert bruno.post("/api/chat/delegate", json=task).status_code == 404
    assert ana.post("/api/chat/delegate", json=task).status_code == 201
    card = ana.get("/api/chat").json()[-1]
    url = f"/api/approvals/{card['approval_id']}/decide"
    with database() as conn:
        assert not jobs.process_one(conn)
    assert bruno.post(url, json={"decision": "approve"}).status_code == 404
    assert ana.post(url, json={"decision": "approve"}).status_code == 200
    assert ana.post(url, json={"decision": "approve"}).status_code == 200

    with database() as conn:
        conn.execute("UPDATE agent_jobs SET state = 'running'")
        conn.commit()
    with database() as conn:
        assert jobs.process_one(conn)
        assert not jobs.process_one(conn)
    messages = ana.get("/api/chat").json()
    assert len(messages) == 2
    assert messages[0]["payload"]["status"] == "done"
    assert messages[1]["bot_name"] == "Lia"
    assert task["task"] in messages[1]["content"]
