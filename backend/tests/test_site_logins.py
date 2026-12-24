"""Login de site pelo cartão: a senha vai para o cofre e para o navegador do bot, e para mais nenhum lugar."""

import json
from uuid import uuid4

import pytest

from app import site_logins, spaces
from app.providers import AskUser, Finish, GoTo, Login, MockProvider, TypeText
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
