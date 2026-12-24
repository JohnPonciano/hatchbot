"""Primeiro acesso: ficha da empresa, equipe pronta e primeira resposta."""

from app import company, memory, public_pages
from app.db import connect
from tests.test_flow import client, login, pytestmark  # noqa: F401

CLINIC = {
    "name": "Clínica Flor",
    "sells": "services",
    "segment": "Clínica de estética", "about": "Tratamentos faciais.", "hours": "Seg a sex, 9h às 18h",
    "contact": "", "services": "Limpeza de pele — R$ 180\nPeeling — R$ 250",
    "visit_length": "50 minutos", "visit_place": "onsite", "cancel_rule": "", "booking": "", "delivery": "", "faq": "", "tone": "Acolhedor", "manager": "",
}


def member():
    """Uma colega da Ana, sem papel de administradora."""
    with connect() as conn:
        conn.execute("""INSERT INTO users (id, company_id, email, name, password_hash, role)
           SELECT gen_random_uuid(), company_id, 'colega@demo.local', 'Colega', password_hash, 'member'
           FROM users WHERE email = 'ana@demo.local'""")


def test_admin_fills_the_card_for_everyone_and_nobody_else(database):
    member()
    with client() as admin:
        login(admin)
        assert admin.get("/api/company/profile").json()["filled"] is False
        assert admin.put("/api/company/profile", json=CLINIC).status_code == 204
    with client() as colleague:
        login(colleague, "colega@demo.local")
        seen = colleague.get("/api/company/profile").json()
        assert (seen["profile"], seen["can_edit"]) == (CLINIC, False)
        assert seen["completeness"] == {
            "filled": 8, "total": 14, "missing": ["contact", "cancel_rule", "booking", "delivery", "faq", "manager"]}
        assert colleague.put("/api/company/profile", json={**CLINIC, "hours": "24h"}).status_code == 403
        assert colleague.post("/api/company/profile/draft", json={"notes": "oi"}).status_code == 403
    with client() as other:
        login(other, "bruno@demo.local")
        assert other.get("/api/company/profile").json()["filled"] is False


def test_card_reaches_every_bot_as_trusted_memory(database):
    with client() as browser:
        login(browser)
        browser.put("/api/company/profile", json=CLINIC)
        browser.put("/api/me/agent-docs", json={"memory": "Prefiro Pix."})
        assert browser.get("/api/me/agent-docs").json()["memory"] == "Prefiro Pix."
    with connect() as conn:
        owner = conn.execute("SELECT id, company_id FROM users WHERE email = 'ana@demo.local'").fetchone()
        text = memory.curated(memory.load_docs(conn, owner["company_id"], owner["id"]))
    assert "Peeling — R$ 250" in text and "Prefiro Pix." in text


def test_draft_reads_the_site_and_saves_nothing(database, monkeypatch):
    page = public_pages.Page("https://clinica.test/", "Clínica", "Cuidamos da sua pele\nLimpeza de pele R$ 180\nSeg a sex 9h às 18h")
    asked = []
    monkeypatch.setattr(public_pages, "read_public_page", lambda url: asked.append(url) or page)
    with client() as browser:
        login(browser)
        draft = browser.post("/api/company/profile/draft", json={"site": "clinica.test"}).json()
        assert asked == ["https://clinica.test"]
        assert "R$ 180" in draft["services"] and "9h" in draft["hours"]
        assert browser.get("/api/company/profile").json()["filled"] is False
        assert browser.post("/api/company/profile/draft", json={}).status_code == 422


def test_unreadable_site_falls_back_to_what_the_person_wrote(database, monkeypatch):
    def refuse(_url):
        raise public_pages.PageNeedsBrowser("vazio")

    monkeypatch.setattr(public_pages, "read_public_page", refuse)
    with client() as browser:
        login(browser)
        assert browser.post("/api/company/profile/draft", json={"site": "x.test"}).status_code == 422
        kept = browser.post("/api/company/profile/draft", json={"site": "x.test", "notes": "Corte R$ 50"})
        assert kept.json()["services"] == "Corte R$ 50"


def test_ai_answer_becomes_text_within_the_limits():
    class Fake:
        def complete(self, *_args, **_kwargs):
            return '```json\n{"segment":"Salão","services":[{"nome":"Corte","preco":"R$ 50"},"Escova"],"faq":null}\n```'

    card = company.draft(Fake(), "x")  # type: ignore[arg-type]
    assert (card.segment, card.services, card.faq) == ("Salão", "Corte — R$ 50\nEscova", "")


def test_team_follows_the_segment():
    def roles(**card):
        return [item.role for item in company.suggest_team(company.CompanyProfile(**card), set()) if item.picked]

    assert roles(segment="Clínica de estética") == ["Atendimento", "Agenda", "Financeiro"]
    assert roles(segment="Loja de roupas") == ["Atendimento", "Vendas", "Pedidos e pós-venda"]
    assert roles(segment="Pet shop com banho e tosa") == ["Atendimento", "Agenda", "Financeiro"]
    assert roles(segment="Contabilidade") == ["Atendimento", "Orçamentos", "Serviços em andamento"]
    assert roles(segment="Cooperativa") == ["Atendimento", "Vendas", "Financeiro"]
    store = company.suggest_team(company.CompanyProfile(segment="Loja de roupas"), set())
    assert [item.bot.name for item in store] == ["Lia", "Téo", "Bia", "Nina"]
    clinic = company.suggest_team(company.CompanyProfile(segment="Odontologia"), {"nina"})
    assert "Não dê diagnóstico" in clinic[0].bot.instructions
    assert [item.bot.name for item in clinic] == ["Lia", "Bia", "Téo"]


def test_team_is_created_whole_or_not_at_all(database):
    with client() as browser:
        login(browser)
        bots = [item["bot"] for item in browser.get("/api/company/team").json() if item["picked"]]
        repeated = browser.post("/api/company/team", json={"bots": [*bots, bots[0]]})
        assert repeated.status_code == 409
        assert browser.get("/api/bots").json() == []
        assert browser.post("/api/company/team", json={"bots": bots}).status_code == 201
        assert {bot["name"] for bot in browser.get("/api/bots").json()} == {bot["name"] for bot in bots}
        assert {bot["autonomy"] for bot in browser.get("/api/bots").json()} == {"ask"}


def test_repeated_team_request_returns_the_same_team(database):
    from concurrent.futures import ThreadPoolExecutor

    with client() as browser, client() as other:
        login(browser)
        login(other, "bruno@demo.local")
        bots = [item["bot"] for item in browser.get("/api/company/team").json() if item["picked"]]
        team = {"bots": bots, "idempotency_key": "clique-duplo-1"}
        # Dois cliques ao mesmo tempo, e outro depois.
        with ThreadPoolExecutor(2) as pool:
            answers = list(pool.map(lambda _: browser.post("/api/company/team", json=team), range(2)))
        answers.append(browser.post("/api/company/team", json=team))
        assert sorted(answer.status_code for answer in answers) == [200, 200, 201]
        assert len({frozenset(bot["id"] for bot in answer.json()) for answer in answers}) == 1
        assert len(browser.get("/api/bots").json()) == len(bots)
        with database() as conn:
            assert conn.execute(
                "SELECT count(*) AS n FROM product_events WHERE type = 'team_hatched'").fetchone()["n"] == 1
        # A chave é de cada pessoa: a de outra empresa não devolve a equipe desta.
        assert other.post("/api/company/team", json=team).status_code == 201
        # Uma tentativa que falhou não gasta a chave.
        again = {"bots": [bots[0]], "idempotency_key": "tentativa-2"}
        assert browser.post("/api/company/team", json=again).status_code == 409
        again["bots"] = [{**bots[0], "name": "Ana"}]
        assert browser.post("/api/company/team", json=again).status_code == 201


def test_first_reply_uses_the_card_and_is_private(database):
    with client() as browser:
        login(browser)
        browser.put("/api/company/profile", json=CLINIC)
        [bot] = browser.post("/api/company/team", json={"bots": [
            browser.get("/api/company/team").json()[0]["bot"]]}).json()
        body = {"bot_id": bot["id"], "message": "Quanto custa o peeling?"}
        reply = browser.post("/api/company/first-reply", json=body)
        assert reply.status_code == 200, reply.text
        assert "R$ 250" in reply.json()["draft"]
        # Só o pedido inicial do bot: o rascunho não entra na conversa antes do OK.
        [first] = browser.get(f"/api/chat?bot_id={bot['id']}").json()
        assert first["payload"]["action"] == "first_steps"
        keep = {**body, "draft": reply.json()["draft"]}
        assert browser.post("/api/company/first-reply/keep", json=keep).status_code == 204
        assert [item["role"] for item in browser.get(f"/api/chat?bot_id={bot['id']}").json()] == ["assistant", "user", "assistant"]
        # A aprovação do primeiro acesso conta no Hoje, com ou sem ajuste da pessoa.
        assert browser.post("/api/company/first-reply/keep", json={**keep, "edited": True}).status_code == 204
        seen = browser.get("/api/dashboard/today").json()
        assert (seen["drafts_approved"], seen["drafts_edited"]) == (2, 1)
        assert {step["id"]: step["done"] for step in seen["checklist"]}["approval"] is True
    with client() as other:
        login(other, "bruno@demo.local")
        assert other.get("/api/dashboard/today").json()["drafts_approved"] == 0
        assert other.post("/api/company/first-reply", json=body).status_code == 404
        assert other.post("/api/company/first-reply/keep", json=keep).status_code == 404


def test_bots_know_the_company_name_even_with_an_empty_card(database):
    """Sem o nome, o bot respondia ao cliente como se fosse do próprio ZaiZai."""
    with client() as browser, client() as other:
        login(browser)
        login(other, "bruno@demo.local")
        me, neighbor = browser.get("/api/me").json(), other.get("/api/me").json()
        seen = browser.get("/api/company/profile").json()
        # Só o nome do cadastro não conta como ficha preenchida.
        assert seen["profile"]["name"] == me["company"] and seen["filled"] is False
        with connect() as conn:
            told = memory.company_text(conn, me["company_id"], me["id"])
        assert f"Nome da empresa: {me['company']}." in told and "Não adivinhe" in told
        assert browser.put("/api/company/profile", json={**CLINIC, "name": "  "}).status_code == 422
        assert browser.put("/api/company/profile", json=CLINIC).status_code == 204
        assert browser.get("/api/me").json()["company"] == "Clínica Flor"
        assert other.get("/api/me").json()["company"] == neighbor["company"]
        with connect() as conn:
            told = memory.company_text(conn, me["company_id"], me["id"])
        assert told.startswith("Nome da empresa: Clínica Flor.") and "Não adivinhe" not in told
        # Tela antiga sem o campo não apaga o nome.
        old = {key: value for key, value in CLINIC.items() if key != "name"}
        assert browser.put("/api/company/profile", json=old).status_code == 204
        assert browser.get("/api/company/profile").json()["profile"]["name"] == "Clínica Flor"
