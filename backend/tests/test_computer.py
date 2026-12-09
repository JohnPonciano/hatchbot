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

    def check(self, bot_id, app="whatsapp"):
        # Ligar o navegador demora: nunca com a rotina travada numa transação.
        assert self.conn.info.transaction_status == pq.TransactionStatus.IDLE
        self.calls.append(app)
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


def setup(browser):
    login(browser)
    bot_id = make_bot(browser, "Atendente")
    created = browser.post(
        "/api/routines",
        json={"bot_id": bot_id, "action": "check_computer", "interval_minutes": 15},
    )
    assert created.status_code == 201, created.text
    assert "WhatsApp" in chat(browser, bot_id)[-1]["content"]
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

            fake.answer = {"status": "ok", "unread": 3, "chats": CHATS}
            due(conn)
            assert process_routine(conn) is True
            messages = chat(browser, bot_id)
            assert len(messages) == before + 1
            report = messages[-1]["content"]
            assert "3 mensagens não lidas" in report
            assert "Ana Souza (2)" in report and "Loja Centro (1)" in report
            assert "Não abri nenhuma conversa" in report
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
                "chats": [*CHATS, {"name": "Bruno", "unread": 1, "preview": "valeu!"}],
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

        def submit(self, routine):  # pragma: no cover - nunca deve ser chamado
            raise AssertionError("não devia conferir com o pool cheio")

    with client() as browser:
        setup(browser)
        with database() as conn:
            FakeBrowser(conn, monkeypatch)
            assert process_routine(conn, Full()) is False
