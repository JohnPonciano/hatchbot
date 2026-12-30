"""Login de site pelo cartão: a senha vai para o cofre e para o navegador do bot, e para mais nenhum lugar."""

import json
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app import site_logins, spaces
from app.login_page import needs_login
from app.providers import AskUser, Element, Finish, GoTo, Login, MockProvider, PageSnapshot, TypeText
from app.secret_store import initialize_key
from tests.test_access import ask, cards, decide, drain, owner_of
from tests.test_agent import FakeBrowser, new_bot
from tests.test_flow import client, database, login  # noqa: F401
from tests.test_flow import pytestmark  # noqa: F401

SECRET = "s3nha-Super-Secreta"
SITE = "loja.example"


@pytest.fixture(autouse=True)
def vault(monkeypatch, tmp_path):
    monkeypatch.setenv("DOT_INTEGRATIONS_KEY_FILE", str(tmp_path / "integration.key"))
    initialize_key()


class Store(FakeBrowser):
    """Loja que mostra os pedidos depois do login."""

    def __init__(self):
        super().__init__()
        self.typed, self.inside, self.right = [], False, SECRET

    def snapshot(self, bot_id):
        if self.inside or self.url == "about:blank":
            return {"url": self.url, "title": "Pedidos", "text": "Pedido 10", "elements": []}
        return {"url": self.url, "title": "Entrar", "text": "Entre na sua conta", "elements": [
            {"index": 1, "tag": "input", "kind": "textbox", "label": "E-mail"},
            {"index": 2, "tag": "input", "kind": "password", "label": "Senha"}]}

    def act(self, bot_id, step, label):
        if step["do"] == "login":
            self.typed.append(step)
            self.inside = step["password"] == self.right
        return super().act(bot_id, step, label)


@pytest.fixture
def store(monkeypatch):
    fake = Store()
    fake.install(monkeypatch)
    fake.address, fake.step, fake.seen = f"https://{SITE}/entrar", Login(do="login"), []

    def step(self, context):
        fake.seen.append(context.model_dump_json())
        if fake.inside:
            return Finish(do="done", summary="Achei o pedido 10.")
        if context.page.url != fake.address:
            return GoTo(do="navigate", url=fake.address)
        return fake.step

    monkeypatch.setattr(MockProvider, "browse_step", step)
    return fake


def browse(browser, database, bot_id):  # noqa: F811
    ask(browser, bot_id, "Veja as conversas novas", plugins=["whatsapp"], agent=True)
    drain(database)


def fill(browser, card, password=SECRET):
    return browser.post(f"/api/logins/approvals/{card['approval_id']}",
                        json={"username": "ana@loja.example", "password": password})


def login_cards(browser, bot_id):
    return [card for card in cards(browser, bot_id, "browse_permission") if card["payload"]["need"] == "login"]


def everything(conn):
    """Todas as linhas de todas as tabelas, para procurar a senha."""
    tables = [row["tablename"] for row in conn.execute(
        "SELECT tablename FROM pg_tables WHERE schemaname = 'public'").fetchall()]
    return {table: json.dumps(conn.execute(f"SELECT to_jsonb(t) AS r FROM {table} t").fetchall(), default=str)  # noqa: S608
            for table in tables}


def test_password_is_kept_only_in_the_vault_and_used_by_the_browser(database, store):  # noqa: F811
    ana = login(client())
    bot_id = new_bot(ana)
    browse(ana, database, bot_id)
    [card] = login_cards(ana, bot_id)
    assert card["payload"]["form"] and card["payload"]["site"] == SITE and not store.typed
    answer = fill(ana, card)
    assert answer.status_code == 200 and answer.json()["status"] == "approved"
    drain(database)
    assert [(step["site"], step["username"], step["password"]) for step in store.typed] == [
        (SITE, "ana@loja.example", SECRET)]
    chat = ana.get("/api/chat", params={"bot_id": bot_id}).text
    assert "Achei o pedido 10." in chat and SECRET not in chat and SECRET not in answer.text
    assert SECRET not in " ".join(store.seen + store.acts)
    with database() as conn:
        assert [table for table, rows in everything(conn).items() if SECRET in rows] == []
    saved = ana.get(f"/api/logins/bots/{bot_id}")
    assert saved.json()[0]["site"] == SITE and "password" not in saved.text
    # Repetir o envio não continua a tarefa duas vezes.
    assert fill(ana, card).json()["status"] == "approved" and len(store.typed) == 1


def test_saved_login_is_reused_and_can_be_forgotten(database, store):  # noqa: F811
    ana = login(client())
    bot_id = new_bot(ana)
    browse(ana, database, bot_id)
    fill(ana, login_cards(ana, bot_id)[0])
    drain(database)
    store.inside, store.url = False, "about:blank"
    browse(ana, database, bot_id)
    assert len(login_cards(ana, bot_id)) == 1 and len(store.typed) == 2
    [saved] = ana.get(f"/api/logins/bots/{bot_id}").json()
    assert ana.delete(f"/api/logins/{saved['id']}").status_code == 204
    store.inside, store.url = False, "about:blank"
    browse(ana, database, bot_id)
    assert len(login_cards(ana, bot_id)) == 2 and len(store.typed) == 2


def test_refused_login_asks_again_and_tries_once_per_task(database, store):  # noqa: F811
    ana = login(client())
    bot_id = new_bot(ana)
    browse(ana, database, bot_id)
    fill(ana, login_cards(ana, bot_id)[0], "errada")
    drain(database)
    card = login_cards(ana, bot_id)[-1]
    assert len(store.typed) == 1 and card["payload"]["retry"] and "não funcionou" in card["content"]
    fill(ana, card)
    drain(database)
    assert store.inside and len(ana.get(f"/api/logins/bots/{bot_id}").json()) == 1


@pytest.mark.parametrize("step", [
    TypeText(do="type", index=2, text="inventada", submit=True),
    AskUser(do="ask", question="Qual é a sua senha?"),
])
def test_ai_never_types_or_asks_for_a_password(database, store, step):  # noqa: F811
    store.step = step
    ana = login(client())
    bot_id = new_bot(ana)
    browse(ana, database, bot_id)
    assert login_cards(ana, bot_id) and not any("Escrevendo" in act for act in store.acts)


def test_page_without_https_gets_no_password_field(database, store):  # noqa: F811
    store.address = f"http://{SITE}/entrar"
    ana = login(client())
    bot_id = new_bot(ana)
    browse(ana, database, bot_id)
    [card] = login_cards(ana, bot_id)
    assert not card["payload"]["form"] and fill(ana, card).status_code == 404


def test_only_the_owner_fills_sees_and_deletes(database, store):  # noqa: F811
    ana, bruno = login(client()), login(client(), "bruno@demo.local")
    bot_id = new_bot(ana)
    browse(ana, database, bot_id)
    [card] = login_cards(ana, bot_id)
    assert fill(bruno, card).status_code == 404
    assert fill(ana, card).status_code == 200
    [saved] = ana.get(f"/api/logins/bots/{bot_id}").json()
    assert bruno.get(f"/api/logins/bots/{bot_id}").json() == []
    assert bruno.delete(f"/api/logins/{saved['id']}").status_code == 404


def test_refusing_the_card_saves_nothing(database, store):  # noqa: F811
    ana = login(client())
    bot_id = new_bot(ana)
    browse(ana, database, bot_id)
    [card] = login_cards(ana, bot_id)
    assert decide(ana, card, "reject").json()["status"] == "rejected"
    assert fill(ana, card).json()["status"] == "rejected"
    assert ana.get(f"/api/logins/bots/{bot_id}").json() == []


def test_invalid_input_does_not_echo_the_password(database, store):  # noqa: F811
    ana = login(client())
    answer = ana.post(f"/api/logins/approvals/{uuid4()}", json={"username": "", "password": SECRET})
    assert answer.status_code == 422 and SECRET not in answer.text


def test_login_is_exact_to_the_site_and_leaves_when_the_bot_moves(database):  # noqa: F811
    ana = login(client())
    bot_id = new_bot(ana)
    company, user = owner_of(ana)
    assert site_logins.site_of("https://loja.example/x") == SITE and site_logins.site_of("http://loja.example") is None
    with database() as conn, conn.transaction():
        site_logins.save(conn, company, user, bot_id, SITE, "ana", SECRET)
        assert site_logins.find(conn, company, user, bot_id, SITE) == ("ana", SECRET)
        for other in ("www.loja.example", "loja.example.golpe.net"):
            assert site_logins.find(conn, company, user, bot_id, other) is None
        assert site_logins.find(conn, company, uuid4(), bot_id, SITE) is None
        bot = conn.execute("SELECT * FROM bots WHERE id = %s", (bot_id,)).fetchone()
        spaces.move_bot(conn, bot, user)
        assert conn.execute("SELECT 1 FROM site_logins WHERE bot_id = %s", (bot_id,)).fetchone() is None


@pytest.fixture
def page(monkeypatch):
    """O site aberto no navegador do bot: aceita só a senha certa e, se `code`, pede o código do SMS."""
    fake = SimpleNamespace(steps=[], code=False)

    def enter(bot_id, step):
        fake.steps.append(step)
        if "code" in step:
            return {"held": False} if step["code"] == "123456" else {"code": SITE, "refused": True}
        if step["password"] != SECRET:
            return {"refused": True}
        return {"code": SITE} if fake.code else {"held": False}

    monkeypatch.setattr(site_logins, "enter", enter)
    return fake


def ask_card(browser, bot_id, url=f"https://{SITE}/entrar?volta=segredo-da-url"):
    answer = browser.post(f"/api/logins/bots/{bot_id}/card", json={"url": url})
    assert answer.status_code == 201, answer.text
    return login_cards(browser, bot_id)[-1]


def enter_card(browser, card, **data):
    return browser.post(f"/api/logins/cards/{card['approval_id']}", json=data)


def test_a_login_page_puts_the_card_in_the_chat(database, page):  # noqa: F811
    ana, bruno = login(client()), login(client(), "bruno@demo.local")
    bot_id = new_bot(ana, "Lia")
    card = ask_card(ana, bot_id)
    assert card["payload"]["site"] == SITE and card["payload"]["manual"] and not card["payload"]["saved"]
    assert "segredo-da-url" not in json.dumps(card)
    assert enter_card(ana, card).status_code == 404, "não há nada no cofre ainda"
    # Senha errada: o cartão fica aberto e nada vai para o cofre.
    assert enter_card(ana, card, username="ana", password="errada").json() == {"status": "pending"}
    assert login_cards(ana, bot_id)[-1]["payload"]["retry"] and ana.get("/api/logins").json() == []
    assert enter_card(bruno, card, username="b", password=SECRET).status_code == 404
    assert bruno.post(f"/api/logins/bots/{bot_id}/card", json={"url": f"https://{SITE}/entrar"}).status_code == 404
    calls = len(page.steps)
    assert enter_card(ana, card, username="ana", password=SECRET).json() == {"status": "approved"}
    assert page.steps[-1] == {"site": SITE, "url": f"https://{SITE}/entrar", "username": "ana", "password": SECRET}
    assert len(page.steps) == calls + 1 and enter_card(ana, card).status_code == 404
    vault = ana.get("/api/logins")
    assert [(item["site"], item["username"], item["bot"]) for item in vault.json()] == [(SITE, "ana", "Lia")]
    assert "password" not in vault.text and bruno.get("/api/logins").json() == []
    # Da próxima vez entra com um toque, e um erro de digitação não troca o login bom.
    card = ask_card(ana, bot_id)
    assert card["payload"]["saved"] == "ana"
    enter_card(ana, card, username="ana", password="errada")
    assert enter_card(ana, card).json() == {"status": "approved"} and page.steps[-1]["password"] == SECRET
    with database() as conn:
        assert [table for table, rows in everything(conn).items() if SECRET in rows] == []
        assert conn.execute("SELECT count(*) AS n FROM agent_jobs").fetchone()["n"] == 0, "não havia tarefa parada"


def test_the_sms_code_is_asked_on_the_same_card_and_never_kept(database, page):  # noqa: F811
    page.code = True
    ana = login(client())
    bot_id = new_bot(ana)
    card = ask_card(ana, bot_id)
    assert enter_card(ana, card, username="ana", password=SECRET).json() == {"status": "pending"}
    [asking] = login_cards(ana, bot_id)
    assert asking["payload"]["code"] == SITE and asking["payload"]["status"] == "review"
    assert len(ana.get("/api/logins").json()) == 1, "o site aceitou a senha"
    enter_card(ana, card, code="987654")
    assert login_cards(ana, bot_id)[0]["payload"]["retry"]
    assert enter_card(ana, card, code="123456").json() == {"status": "approved"}
    assert page.steps[-1] == {"site": SITE, "code": "123456"}
    with database() as conn:
        assert [table for table, rows in everything(conn).items() if "987654" in rows] == []


def test_only_one_open_card_per_site(database, page):  # noqa: F811
    ana = login(client())
    bot_id = new_bot(ana)
    old, new = ask_card(ana, bot_id), ask_card(ana, bot_id)
    assert [card["payload"]["status"] for card in login_cards(ana, bot_id)] == ["rejected", "review"]
    assert enter_card(ana, old, username="ana", password=SECRET).status_code == 404
    assert decide(ana, new, "reject").json()["status"] == "rejected" and page.steps == []
    assert ana.post(f"/api/logins/bots/{bot_id}/card", json={"url": f"http://{SITE}/entrar"}).status_code == 422


def test_the_password_never_goes_to_the_persons_computer(monkeypatch):
    monkeypatch.setattr("app.browser.on_computer", lambda bot_id: True)
    monkeypatch.setattr("app.browser._resolve", lambda bot_id: pytest.fail("saiu para o navegador"))
    assert "error" in site_logins.enter(uuid4(), {"site": SITE, "username": "ana", "password": SECRET})


def test_support_cannot_type_a_password(database, page):  # noqa: F811
    ana, bruno = login(client()), login(client(), "bruno@demo.local")
    bot_id = new_bot(bruno, "Teo")
    card = ask_card(bruno, bot_id)
    assert ana.post(f"/api/platform/users/{owner_of(bruno)[1]}/impersonate").status_code == 200
    assert enter_card(ana, card, username="bruno", password=SECRET).status_code == 403 and page.steps == []
    assert ana.post(f"/api/logins/bots/{bot_id}/card", json={"url": f"https://{SITE}/x"}).status_code == 403


@pytest.mark.parametrize("url, step, asks", [
    ("https://www.instagram.com/accounts/login/", TypeText(do="type", index=1, text="ana"), True),
    ("https://www.instagram.com/accounts/login/", Finish(do="done", summary="Preciso entrar na conta para ver."), True),
    ("https://loja.example/contato", TypeText(do="type", index=1, text="ana@x.com"), False),
    ("https://loja.example/conta", Finish(do="done", summary="Sua conta está em dia."), False),
])
def test_a_login_page_always_becomes_the_card(url, step, asks):
    elements = [Element(index=1, tag="input", kind="textbox", label="Usuário ou e-mail"),
                Element(index=2, tag="input", kind="password", label="Senha")]
    assert needs_login(step, PageSnapshot(url=url, title="", text="", elements=elements)) is asks
