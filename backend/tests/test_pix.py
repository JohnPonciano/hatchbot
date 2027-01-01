"""Pix do C6: só o pagamento certo libera, uma vez só, e uma falha no meio nunca cobra em dobro."""

import json
import ssl
import threading
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from ipaddress import ip_address
from urllib.parse import parse_qs

import httpx
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

from app import c6, pix
from tests.test_billing import AURORA, company, pending_pack
from tests.test_company import member
from tests.test_flow import client, database, login  # noqa: F401
from tests.test_flow import pytestmark  # noqa: F401
from tests.test_trial import approve
from tests.test_trial import billing as company_billing

CONF = c6.Config("producao", "cliente", "segredo-do-banco", "", "", "chave-pix")


class Bank:
    """O C6 de mentira: guarda as cobranças e falha quando o teste manda."""

    def __init__(self):
        self.charges, self.calls, self.fail, self.lose = {}, [], None, False

    def __call__(self, request):
        path = request.url.path
        if path == "/v1/auth/":
            form = parse_qs(request.content.decode())
            assert form == {"grant_type": ["client_credentials"], "client_id": ["cliente"], "client_secret": ["segredo-do-banco"]}
            return httpx.Response(200, json={"access_token": "abc", "expires_in": 300})
        assert request.headers["authorization"] == "Bearer abc"
        self.calls.append(request.method)
        if self.fail:
            return httpx.Response(self.fail, json={"detail": "segredo interno do banco"})
        txid = path.removeprefix("/v2/pix/cob/")
        if request.method == "PUT":
            assert txid not in self.charges, "criou a mesma cobrança duas vezes"
            self.charges[txid] = {**json.loads(request.content), "txid": txid, "status": "ATIVA", "pixCopiaECola": f"000201{txid}"}
            if self.lose:
                raise httpx.ReadTimeout("sumiu", request=request)
        elif txid not in self.charges:
            return httpx.Response(404)
        elif request.method == "PATCH":
            self.charges[txid]["status"] = json.loads(request.content)["status"]
        return httpx.Response(200, json=self.charges[txid])

    def pay(self, value=None, **extra):
        charge = next(item for item in self.charges.values() if item["status"] == "ATIVA")
        charge.update(status="CONCLUIDA", pix=[{"endToEndId": f"E{charge['txid']}", "valor": value or charge["valor"]["original"], **extra}])


@pytest.fixture
def bank():
    return Bank()


def drain(database, bank, conf=CONF, ready=True):  # noqa: F811
    """O que a thread do worker faz, com o relógio adiantado."""
    with database() as conn:
        if ready:
            with conn.transaction():
                conn.execute("UPDATE pix_charges SET next_check_at = clock_timestamp()")
        api = c6.C6(conf, transport=httpx.MockTransport(bank))
        for _ in range(10):
            with conn.transaction():
                left = conn.execute("SELECT count(*) AS n FROM pix_charges WHERE status IN ('new', 'waiting')").fetchone()["n"]
            if not pix.step(conn, api) and not left:
                break


def rows(database):  # noqa: F811
    with database() as conn:
        return conn.execute("SELECT * FROM pix_charges ORDER BY created_at").fetchall()


def order(user, plan="starter"):
    answer = user.post("/api/plans/orders", json={"plan": plan})
    assert answer.status_code == 201, answer.text
    return answer.json()["order"]


def test_pix_appears_and_the_payment_frees_the_plan_once(database, bank):  # noqa: F811
    ana = login(client())
    company_billing(database, "trial", -1)
    assert order(ana)["pix"] is None
    before = company(database)
    drain(database, bank)
    [charge] = bank.charges.values()
    assert charge["valor"] == {"original": "149.00"} and charge["chave"] == "chave-pix"
    assert 6 * 86400 < charge["calendario"]["expiracao"] <= 7 * 86400 and "devedor" not in charge
    view = ana.get("/api/plans").json()
    assert view["pix"] and view["order"]["pix"]["code"] == charge["pixCopiaECola"]
    assert view["order"]["pix"]["qr"].startswith("data:image/svg+xml") and company(database) == before
    bank.pay()
    drain(database, bank)
    assert company(database) == {"plan": "starter", "plan_status": "active", "monthly_credits": 3000}
    view = ana.get("/api/plans").json()
    assert view["order"] is None and view["paid"]["label"] == "Starter"
    [row] = rows(database)
    assert row["status"] == "paid" and row["end_to_end_id"] == f"E{row['txid']}"
    calls = len(bank.calls)
    drain(database, bank)
    assert len(bank.calls) == calls and bank.calls.count("PUT") == 1


def test_lost_answer_does_not_charge_twice(database, bank):  # noqa: F811
    ana = login(client())
    order(ana)
    bank.lose = True
    drain(database, bank)
    assert rows(database)[0]["status"] == "new" and len(bank.charges) == 1
    bank.lose = False
    drain(database, bank)
    assert rows(database)[0]["status"] == "waiting" and bank.calls.count("PUT") == 1
    assert ana.get("/api/plans").json()["order"]["pix"]


@pytest.mark.parametrize("paid", [{"value": "148.99"}, {"value": "1.00"}, {"value": "texto"},
                                  {"devolucoes": [{"status": "DEVOLVIDO", "valor": "149.00"}]}])
def test_wrong_amount_waits_for_a_person(database, bank, paid):  # noqa: F811
    ana = login(client())
    order(ana)
    drain(database, bank)
    before = company(database)
    bank.pay(**paid)
    drain(database, bank)
    assert company(database) == before
    [item] = ana.get("/api/platform/orders").json()["reviews"]
    assert ana.post(f"/api/platform/orders/pix/{item['txid']}/resolved").status_code == 204
    assert ana.get("/api/platform/orders").json()["reviews"] == [] and company(database) == before
    assert ana.post(f"/api/platform/orders/pix/{item['txid']}/resolved").status_code == 404


def test_cancelled_order_closes_the_code_at_the_bank(database, bank):  # noqa: F811
    ana = login(client())
    order(ana)
    drain(database, bank)
    ana.post("/api/plans/orders/cancel")
    # Sem esperar a próxima conferência.
    drain(database, bank, ready=False)
    assert [item["status"] for item in bank.charges.values()] == [c6.REMOVED] and rows(database)[0]["status"] == "closed"


def test_changing_the_order_changes_the_charge(database, bank):  # noqa: F811
    ana = login(client())
    order(ana)
    drain(database, bank)
    order(ana, "equipe")
    drain(database, bank)
    assert [(item["valor"]["original"], item["status"]) for item in bank.charges.values()] == [
        ("149.00", c6.REMOVED), ("399.90", "ATIVA")]


def test_plan_paid_after_the_cancel_goes_to_review(database, bank):  # noqa: F811
    ana = login(client())
    order(ana)
    drain(database, bank)
    bank.pay()
    ana.post("/api/plans/orders/cancel")
    before = company(database)
    drain(database, bank)
    assert company(database) == before and rows(database)[0]["status"] == "review"


def test_credits_enter_once_even_if_cancelled(database, bank):  # noqa: F811
    ana = login(client())
    pack = pending_pack(database, ana)
    drain(database, bank)
    [shown] = [item for item in ana.get("/api/credits").json()["packs"] if item["id"] == pack]
    assert shown["pix"]["code"]
    bank.pay()
    ana.post(f"/api/credits/packs/{pack}/cancel")
    drain(database, bank)
    assert ana.get("/api/credits").json()["packs_left"] == 5000 and rows(database)[0]["status"] == "paid"


def test_bank_down_keeps_the_order_and_tells_the_platform(database, bank):  # noqa: F811
    ana = login(client())
    order(ana)
    bank.fail = 503
    drain(database, bank)
    state = ana.get("/api/platform/orders").json()["bank"]
    assert not state["ok"] and "503" in state["error"] and "interno" not in state["error"]
    view = ana.get("/api/plans").json()
    assert view["pix"] is False and view["order"]["state"] == "pending"
    tries = len(bank.calls)
    drain(database, bank, ready=False)
    assert len(bank.calls) == tries, "insistiu sem esperar"
    bank.fail = None
    drain(database, bank)
    assert ana.get("/api/platform/orders").json()["bank"]["ok"] and ana.get("/api/plans").json()["order"]["pix"]


def test_confirmed_by_hand_closes_the_code(database, bank):  # noqa: F811
    ana = login(client())
    drain_id = order(ana)["id"]
    drain(database, bank)
    assert ana.post(f"/api/platform/orders/plan/{drain_id}/paid").status_code == 204
    drain(database, bank, ready=False)
    assert rows(database)[0]["status"] == "closed"


def test_expired_order_closes_the_code(database, bank):  # noqa: F811
    ana = login(client())
    order(ana)
    drain(database, bank)
    with database() as conn, conn.transaction():
        conn.execute("UPDATE plan_orders SET created_at = created_at - interval '8 days'")
    drain(database, bank)
    assert rows(database)[0]["status"] == "closed"


def test_sandbox_only_reaches_the_platform_company(database, bank):  # noqa: F811
    ana = login(client())
    other = approve(database, ana)
    with database() as conn, conn.transaction():
        person = conn.execute("SELECT id FROM users WHERE company_id = %s", (other,)).fetchone()
        if person is None:
            person = conn.execute(
                """INSERT INTO users (id, company_id, email, name, password_hash, role)
                   VALUES (gen_random_uuid(), %s, 'x@loja.example', 'X', 'x', 'admin') RETURNING id""", (other,)).fetchone()
        conn.execute("INSERT INTO plan_orders (company_id, requested_by, plan, price_cents) VALUES (%s, %s, 'starter', 14900)",
                     (other, person["id"]))
    order(ana)
    drain(database, bank, c6.Config("sandbox", "cliente", "segredo-do-banco", "", "", "chave-pix"))
    assert [str(row["company_id"]) for row in rows(database)] == [AURORA]
    with database() as conn, conn.transaction():
        assert pix.on(conn, AURORA) and not pix.on(conn, other)
    drain(database, bank)
    assert len(rows(database)) == 2


def test_only_who_manages_sees_the_code(database, bank):  # noqa: F811
    ana = login(client())
    member()
    order(ana)
    pending_pack(database, ana)
    drain(database, bank)
    person = login(client(), "colega@demo.local")
    assert "000201" not in person.get("/api/plans").text + person.get("/api/credits").text
    txid = rows(database)[0]["txid"]
    assert person.post(f"/api/platform/orders/pix/{txid}/resolved").status_code in (403, 404)


def test_half_configuration_is_an_error_and_secrets_stay_out(monkeypatch):
    for name in ("C6_ENV", *c6.NEEDED):
        monkeypatch.delenv(name, raising=False)
    assert c6.config() is None
    monkeypatch.setenv("C6_ENV", "producao")
    with pytest.raises(c6.BankError, match="C6_CLIENT_ID"):
        c6.config()
    for name in c6.NEEDED:
        monkeypatch.setenv(name, "valor-secreto")
    with pytest.raises(c6.BankError, match="C6_CERT não é") as found:
        c6.config()
    assert "valor-secreto" not in str(found.value)
    assert "segredo-do-banco" not in repr(CONF)
    monkeypatch.setenv("C6_ENV", "teste")
    with pytest.raises(c6.BankError, match="C6_ENV"):
        c6.config()


def issue(name, signer=None):
    """Certificado curto para o teste. Devolve (certificado, chave, objetos)."""
    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, name)])
    parent, parent_key = signer or (None, key)
    now = datetime.now(timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(subject).issuer_name(parent.subject if parent else subject)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(days=1)).not_valid_after(now + timedelta(days=1))
            .add_extension(x509.BasicConstraints(ca=parent is None, path_length=None), critical=True)
            .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ip_address("127.0.0.1"))]), critical=False)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(parent_key.public_key()), critical=False)
            .add_extension(x509.KeyUsage(True, False, False, False, False, parent is None, parent is None, False, False), critical=True)
            .sign(parent_key, hashes.SHA256()))
    text = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()
    return cert.public_bytes(serialization.Encoding.PEM).decode(), text, (cert, key)


def test_the_client_certificate_reaches_a_server_that_demands_it(tmp_path):
    ca, _, signer = issue("CA do teste")
    server_cert, server_key, _ = issue("127.0.0.1", signer)
    cert, key, _ = issue("zaizai", signer)
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            seen.append(dict(item[0] for item in self.connection.getpeercert()["subject"])["commonName"])
            self.rfile.read(int(self.headers["content-length"]))
            body = b'{"access_token": "abc", "expires_in": 300}'
            self.send_response(200)
            self.send_header("content-length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):
            pass

    (tmp_path / "server.pem").write_text(server_cert + server_key)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(tmp_path / "server.pem")
    context.load_verify_locations(cadata=ca)
    context.verify_mode = ssl.CERT_REQUIRED
    server = HTTPServer(("127.0.0.1", 0), Handler)
    server.socket = context.wrap_socket(server.socket, server_side=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"https://127.0.0.1:{server.server_port}"
    try:
        assert c6.C6(CONF, base=base, context=c6.tls(cert, key, ca)).login() == "abc" and seen == ["zaizai"]
        with pytest.raises(c6.BankError, match="sem resposta"):
            c6.C6(CONF, base=base, context=ssl.create_default_context(cadata=ca)).login()
    finally:
        server.shutdown()
    with pytest.raises(c6.BankError, match="não combinam"):
        c6.tls(cert, server_key)
