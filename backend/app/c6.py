"""API Pix do C6: entrar, criar, consultar e cancelar uma cobrança imediata.

Segue o padrão do Banco Central (`cob`). Entrada por OAuth com certificado do cliente (mTLS).
Aqui não há transferência, pagamento nem devolução: a credencial só precisa da permissão de receber.
"""

import base64
import os
import ssl
import tempfile
import time
from dataclasses import dataclass, field
from typing import Any

import httpx

URLS = {"sandbox": "https://baas-api-sandbox.c6bank.info", "producao": "https://baas-api.c6bank.info"}
NEEDED = ("C6_CLIENT_ID", "C6_CLIENT_SECRET", "C6_CERT", "C6_KEY", "C6_PIX_KEY")
REMOVED = "REMOVIDA_PELO_USUARIO_RECEBEDOR"


class BankError(Exception):
    """Texto pronto para a Plataforma. Nunca leva credencial nem dado de quem pagou."""

    def __init__(self, text: str, status: int | None = None) -> None:
        super().__init__(text)
        self.status = status


@dataclass(frozen=True)
class Config:
    env: str
    client_id: str
    client_secret: str = field(repr=False)
    cert: str = field(repr=False)
    key: str = field(repr=False)
    pix_key: str


def pem(name: str) -> str:
    """O arquivo inteiro, com quebras de linha de verdade, escritas como \\n ou em base64."""
    value = os.getenv(name, "").strip().replace("\\n", "\n")
    if "-----BEGIN" not in value:
        try:
            value = base64.b64decode(value, validate=False).decode()
        except ValueError:
            value = ""
    if "-----BEGIN" not in value:
        raise BankError(f"{name} não é um arquivo PEM (.crt ou .key).")
    return value + "\n"


def config() -> Config | None:
    """None: Pix do C6 desligado. Configuração pela metade é erro, e não silêncio."""
    env = os.getenv("C6_ENV", "").strip().lower()
    if not env:
        return None
    if env not in URLS:
        raise BankError("C6_ENV deve ser sandbox ou producao.")
    missing = [name for name in NEEDED if not os.getenv(name, "").strip()]
    if missing:
        raise BankError(f"Falta preencher {', '.join(missing)}.")
    return Config(env, os.environ["C6_CLIENT_ID"].strip(), os.environ["C6_CLIENT_SECRET"].strip(),
                  pem("C6_CERT"), pem("C6_KEY"), os.environ["C6_PIX_KEY"].strip())


def tls(cert: str, key: str, ca: str | None = None) -> ssl.SSLContext:
    """O Python só lê certificado de arquivo: grava com permissão do dono, carrega e apaga."""
    context = ssl.create_default_context(cadata=ca)
    with tempfile.NamedTemporaryFile("w", suffix=".pem") as file:
        file.write(cert + key)
        file.flush()
        try:
            # Sem a senha vazia, uma chave protegida pararia o worker esperando alguém digitar.
            context.load_cert_chain(file.name, password="")
        except (ssl.SSLError, ValueError) as exc:
            raise BankError("O certificado e a chave do C6 não combinam, ou a chave tem senha.") from exc
    return context


class C6:
    def __init__(self, conf: Config, *, base: str | None = None, transport: httpx.BaseTransport | None = None,
                 context: ssl.SSLContext | None = None) -> None:
        self.conf = conf
        self._token, self._until = "", 0.0
        verify: Any = True if transport else context or tls(conf.cert, conf.key)
        self.http = httpx.Client(base_url=base or URLS[conf.env], timeout=15, trust_env=False,
                                 follow_redirects=False, verify=verify, transport=transport)

    def _send(self, doing: str, method: str, path: str, **extra: Any) -> dict[str, Any]:
        try:
            answer = self.http.request(method, path, **extra)
        except httpx.HTTPError as exc:
            # O texto do erro de rede pode trazer endereço e detalhe interno: fica só o tipo.
            raise BankError(f"Não consegui {doing}: sem resposta do C6 ({type(exc).__name__}).") from None
        if answer.status_code >= 400:
            raise BankError(f"Não consegui {doing}: o C6 respondeu {answer.status_code}.", answer.status_code)
        try:
            found = answer.json()
        except ValueError:
            found = None
        if not isinstance(found, dict):
            raise BankError(f"Não consegui {doing}: o C6 respondeu fora do formato.")
        return found

    def login(self) -> str:
        if self._token and time.monotonic() < self._until:
            return self._token
        found = self._send("entrar no C6", "POST", "/v1/auth/", data={
            "grant_type": "client_credentials", "client_id": self.conf.client_id,
            "client_secret": self.conf.client_secret})
        token, seconds = found.get("access_token"), found.get("expires_in")
        if not isinstance(token, str) or not token:
            raise BankError("Não consegui entrar no C6: a resposta veio sem token.")
        self._token = token
        self._until = time.monotonic() + max(0, (float(seconds) if isinstance(seconds, (int, float)) else 60) - 30)
        return token

    def _call(self, doing: str, method: str, txid: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        for again in (True, False):
            try:
                found = self._send(doing, method, f"/v2/pix/cob/{txid}", json=body,
                                   headers={"Authorization": f"Bearer {self.login()}"})
                break
            except BankError as exc:
                # Token vencido antes da hora: entra de novo uma vez.
                if exc.status != 401 or not again or not self._token:
                    raise
                self._token = ""
        if found.get("txid") != txid:
            raise BankError(f"Não consegui {doing}: o C6 devolveu outra cobrança.")
        return found

    def create(self, txid: str, cents: int, seconds: int, text: str) -> dict[str, Any]:
        return self._call("criar a cobrança", "PUT", txid, {
            "calendario": {"expiracao": seconds}, "valor": {"original": f"{cents // 100}.{cents % 100:02d}"},
            "chave": self.conf.pix_key, "solicitacaoPagador": text[:140]})

    def read(self, txid: str) -> dict[str, Any] | None:
        try:
            return self._call("consultar a cobrança", "GET", txid)
        except BankError as exc:
            if exc.status == 404:
                return None
            raise

    def remove(self, txid: str) -> None:
        self._call("cancelar a cobrança", "PATCH", txid, {"status": REMOVED})
