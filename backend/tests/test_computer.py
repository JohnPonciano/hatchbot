"""Verificação periódica do computador do bot: liga, confere, trabalha só se houver novidade."""

from psycopg import pq

from tests.test_events import chat, make_bot
from tests.test_flow import client, database, login  # noqa: F401
from tests.test_flow import pytestmark as needs_database

pytestmark = needs_database

CHATS = [
    {"name": "Ana Souza", "unread": 2, "preview": "O pedido chegou?"},
    {"name": "Loja Centro", "unread": 1, "preview": "Pode confirmar o horário?"},
]


class FakeBrowser:
    """Faz o papel do serviço de navegador e confere que nenhuma transação fica aberta."""

    def __init__(self, conn, monkeypatch) -> None:
        from app import browser

        self.conn = conn
        self.calls: list[str] = []
        self.answer: dict | Exception = {"status": "ok", "unread": 0}
        monkeypatch.setattr(browser, "check", self.check)

    def check(self, bot_id, target="whatsapp"):
        # Ligar o navegador demora: nunca com a rotina travada numa transação.
        assert self.conn.info.transaction_status == pq.TransactionStatus.IDLE
        self.calls.append(target)
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


def due(conn):
    conn.execute("UPDATE routines SET next_run_at = clock_timestamp()")
    conn.commit()


def routine_row(conn):
    row = conn.execute("SELECT last_state, last_error, next_run_at > clock_timestamp() AS later FROM routines").fetchone()
    conn.commit()
    return row


def add_check(browser, bot_id, target=None, minutes=15):
    body = {"bot_id": bot_id, "action": "check_computer", "interval_minutes": minutes}
    if target:
        body["target"] = target
    return browser.post("/api/routines", json=body)


def setup(browser, target=None):
    login(browser)
    bot_id = make_bot(browser, "Atendente")
    created = add_check(browser, bot_id, target)
    assert created.status_code == 201, created.text
    assert created.json()["target"] == (target or "whatsapp")
    return bot_id


def test_only_bots_check_and_not_every_minute(database):  # noqa: F811
    with client() as browser:
        login(browser)
        bot_id = make_bot(browser)
        guide = browser.post(
            "/api/routines", json={"action": "check_computer", "interval_minutes": 15}
        )
        assert guide.status_code == 422
        fast = browser.post(
            "/api/routines",
            json={"bot_id": bot_id, "action": "check_computer", "interval_minutes": 1},
        )
        assert fast.status_code == 422
        for bad in ("http://site.com", "https://localhost", "ftp://x.com", "notepad", "https://a b.com"):
            assert add_check(browser, bot_id, bad).status_code == 422, bad
        for target in ("whatsapp", "gmail", "instagram", "https://loja.exemplo.com/pedidos", "x"):
            assert add_check(browser, bot_id, target).status_code == 201, target
        # Cada bot confere até 5 itens; mudar o intervalo de um que já existe continua valendo.
        assert add_check(browser, bot_id, "linkedin").status_code == 409
        assert add_check(browser, bot_id, "gmail", 60).status_code == 201
        listed = browser.get("/api/routines", params={"bot_id": bot_id}).json()
        assert sorted(r["target"] for r in listed) == sorted(
            ["whatsapp", "gmail", "instagram", "https://loja.exemplo.com/pedidos", "x"]
        )
        # Rotina que não é do computador não leva item.
        other = browser.post(
            "/api/routines",
            json={"bot_id": bot_id, "action": "check_missing_leads", "interval_minutes": 60,
                  "target": "gmail"},
        )
        assert other.status_code == 422


def test_works_only_when_there_is_news(database, monkeypatch):  # noqa: F811
    from app.worker import process_routine

    with client() as browser:
        bot_id = setup(browser)
        with database() as conn:
            fake = FakeBrowser(conn, monkeypatch)
            # A primeira conferência sai logo, sem esperar o intervalo.
            assert process_routine(conn) is True
            assert fake.calls == ["whatsapp"]
            assert routine_row(conn)["later"] is True
            before = len(chat(browser, bot_id))
            assert process_routine(conn) is False

            # Nada não lido: não chama IA nem escreve nada.
            usage_before = conn.execute("SELECT count(*) AS n FROM llm_usage").fetchone()["n"]
            conn.commit()
            assert usage_before == 0

            fake.answer = {"status": "ok", "unread": 3, "items": CHATS}
            due(conn)
            assert process_routine(conn) is True
            messages = chat(browser, bot_id)
            assert len(messages) == before + 1
            report = messages[-1]["content"]
            assert "3 mensagens não lidas" in report
            assert "Ana Souza (2)" in report and "Loja Centro (1)" in report
            assert "Não abri nada" in report
            # O pedido parado é urgente: vem rascunho, que a pessoa confere e envia.
            assert "Parece urgente" in report and "Rascunho" in report
            used = conn.execute("SELECT count(*) AS n FROM llm_usage").fetchone()["n"]
            charged = conn.execute(
                "SELECT count(*) AS n FROM credit_ledger WHERE kind = 'watch'"
            ).fetchone()["n"]
            conn.commit()
            assert used == 2 and charged == 2
            assert routine_row(conn)["last_state"]["unread"] == 3

            # Mesmas não lidas na próxima: nada novo, nada de IA, nada de aviso repetido.
            due(conn)
            assert process_routine(conn) is True
            assert len(chat(browser, bot_id)) == before + 1
            assert conn.execute("SELECT count(*) AS n FROM llm_usage").fetchone()["n"] == 2
            conn.commit()

            # Chegou mensagem de outra pessoa: avisa só dela.
            fake.answer = {
                "status": "ok",
                "unread": 4,
                "items": [*CHATS, {"name": "Bruno", "unread": 1, "preview": "valeu!"}],
            }
            due(conn)
            assert process_routine(conn) is True
            report = chat(browser, bot_id)[-1]["content"]
            assert "Bruno (1)" in report and "Ana Souza" not in report


def test_login_lost_warns_once_and_errors_do_not_spam(database, monkeypatch):  # noqa: F811
    from app import browser as browser_client
    from app.worker import process_routine

    with client() as browser:
        bot_id = setup(browser)
        with database() as conn:
            fake = FakeBrowser(conn, monkeypatch)
            fake.answer = {"status": "needs_login"}
            assert process_routine(conn) is True
            assert "QR code" in chat(browser, bot_id)[-1]["content"]
            assert "QR code" in routine_row(conn)["last_error"]
            count = len(chat(browser, bot_id))
            due(conn)
            assert process_routine(conn) is True
            assert len(chat(browser, bot_id)) == count

            # Fora do ar ou demorou: registra o erro, guarda o estado e tenta no próximo intervalo.
            fake.answer = browser_client.BrowserUnavailable("fora")
            due(conn)
            assert process_routine(conn) is True
            row = routine_row(conn)
            assert "indisponível" in row["last_error"]
            assert row["last_state"] == {"status": "needs_login"}
            assert row["later"] is True

            # Alguém usando o navegador: não é erro, só fica para depois.
            fake.answer = {"status": "busy"}
            due(conn)
            assert process_routine(conn) is True
            assert routine_row(conn)["last_error"] is None

            fake.answer = {"status": "ok", "unread": 0}
            due(conn)
            assert process_routine(conn) is True
            assert "Voltei a acessar" in chat(browser, bot_id)[-1]["content"]
            assert routine_row(conn)["last_error"] is None


def test_full_pool_leaves_the_check_for_later(database, monkeypatch):  # noqa: F811
    from app.worker import process_routine

    class Full:
        def free(self):
            return False

        def busy_bots(self):
            return []

        def submit(self, routine):  # pragma: no cover - nunca deve ser chamado
            raise AssertionError("não devia conferir com o pool cheio")

    with client() as browser:
        setup(browser)
        with database() as conn:
            FakeBrowser(conn, monkeypatch)
            assert process_routine(conn, Full()) is False


def test_any_site_reports_only_new_text(database, monkeypatch):  # noqa: F811
    from app.worker import process_routine

    url = "https://loja.exemplo.com/pedidos"
    with client() as browser:
        bot_id = setup(browser, url)
        with database() as conn:
            fake = FakeBrowser(conn, monkeypatch)
            fake.answer = {"status": "ok", "unread": 0, "title": "Pedidos",
                           "lines": ["Pedido 101 aprovado", "Pedido 102 aguardando"]}
            before = len(chat(browser, bot_id))
            # A primeira conferência só tira a foto do site.
            assert process_routine(conn) is True
            assert fake.calls == [url]
            assert len(chat(browser, bot_id)) == before

            fake.answer = {"status": "ok", "unread": 0, "title": "Pedidos",
                           "lines": ["Pedido 103 parado: cliente reclamou", "Pedido 101 aprovado",
                                     "Pedido 102 aguardando"]}
            due(conn)
            assert process_routine(conn) is True
            report = chat(browser, bot_id)[-1]["content"]
            assert "loja.exemplo.com" in report and "1 trecho novo" in report
            assert "Pedido 103 parado" in report and "Pedido 101" not in report
            # Site não tem a quem responder: nada de rascunho.
            assert "Rascunho" not in report

            due(conn)
            assert process_routine(conn) is True
            assert chat(browser, bot_id)[-1]["content"] == report


def test_app_without_item_list_uses_the_counter(database, monkeypatch):  # noqa: F811
    from app.worker import process_routine

    with client() as browser:
        bot_id = setup(browser, "instagram")
        with database() as conn:
            fake = FakeBrowser(conn, monkeypatch)
            fake.answer = {"status": "ok", "unread": 2, "text": "Carla: tem horário amanhã?"}
            assert process_routine(conn) is True
            report = chat(browser, bot_id)[-1]["content"]
            assert "Instagram" in report and "2 itens não lidos" in report
            count = len(chat(browser, bot_id))
            # O mesmo contador não é novidade; subir é.
            due(conn)
            assert process_routine(conn) is True
            assert len(chat(browser, bot_id)) == count
            fake.answer = {"status": "ok", "unread": 3, "text": "Carla: e aí?"}
            due(conn)
            assert process_routine(conn) is True
            assert len(chat(browser, bot_id)) == count + 1

            # Saiu da conta: pede para entrar de novo (não fala em QR code fora do WhatsApp).
            fake.answer = {"status": "needs_login"}
            due(conn)
            assert process_routine(conn) is True
            text = chat(browser, bot_id)[-1]["content"]
            assert "entre na conta" in text and "QR" not in text


def test_one_item_at_a_time_per_bot_and_busy_retries_soon(database, monkeypatch):  # noqa: F811
    from app.worker import process_routine

    class Pool:
        def __init__(self, busy):
            self.busy = busy
            self.started = []

        def free(self):
            return True

        def busy_bots(self):
            return self.busy

        def submit(self, routine):
            self.started.append(routine["target"])

    with client() as browser:
        bot_id = setup(browser)
        assert add_check(browser, bot_id, "gmail").status_code == 201
        with database() as conn:
            fake = FakeBrowser(conn, monkeypatch)
            from uuid import UUID

            # O navegador desse bot já está numa conferência: os outros itens esperam.
            assert process_routine(conn, Pool([UUID(bot_id)])) is False
            pool = Pool([])
            assert process_routine(conn, pool) is True
            assert len(pool.started) == 1

            fake.answer = {"status": "busy"}
            conn.execute("UPDATE routines SET next_run_at = clock_timestamp(), interval_minutes = 180")
            conn.commit()
            assert process_routine(conn) is True
            soon = conn.execute(
                """SELECT count(*) AS n FROM routines
                   WHERE next_run_at < clock_timestamp() + interval '3 minutes'"""
            ).fetchone()["n"]
            conn.commit()
            assert soon == 2  # a que ficou ocupada volta em 2 min; a outra ainda está vencida
