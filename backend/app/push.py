"""Subscription validation and Web Push delivery for the background worker."""

import base64
import json
import logging
import os
import re
from dataclasses import dataclass
from functools import lru_cache
from typing import Annotated
from urllib.parse import urlsplit

import requests
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from pydantic import BaseModel, ConfigDict, StringConstraints, field_validator
from py_vapid import VapidException
from pywebpush import WebPushException, webpush

from .auth import demo_mode
from .db import Connection
from .providers import HANNI_NAME

logger = logging.getLogger(__name__)
TTL = 3600
APPROVALS_EVERY = 30 * 60
# O bot parou no meio de um pedido e só volta depois do toque.
URGENT_APPROVALS = ("browse_permission", "access_request")
PUSH_HOSTS = {
    "fcm.googleapis.com": "/fcm/send/",
    "updates.push.services.mozilla.com": "/wpush/",
    "web.push.apple.com": "/",
}
Endpoint = Annotated[str, StringConstraints(min_length=1, max_length=2048)]


class Device(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    endpoint: Endpoint | None = None


def decode_key(value: str) -> bytes:
    if not re.fullmatch(r"[A-Za-z0-9_-]+={0,2}", value):
        raise ValueError("Chave Web Push inválida.")
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


class SubscriptionKeys(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    p256dh: Annotated[str, StringConstraints(max_length=90)]
    auth: Annotated[str, StringConstraints(max_length=24)]

    @field_validator("p256dh")
    @classmethod
    def validate_public_key(cls, value: str) -> str:
        key = decode_key(value)
        if len(key) != 65 or key[0] != 4:
            raise ValueError("Chave Web Push inválida.")
        ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), key)
        return value

    @field_validator("auth")
    @classmethod
    def validate_auth(cls, value: str) -> str:
        if len(decode_key(value)) != 16:
            raise ValueError("Chave Web Push inválida.")
        return value


class Subscription(Device):
    endpoint: Endpoint
    keys: SubscriptionKeys

    @field_validator("endpoint")
    @classmethod
    def validate_endpoint(cls, value: str) -> str:
        if not value.isascii() or any(ord(char) < 33 for char in value) or "\\" in value:
            raise ValueError("Endereço Web Push inválido.")
        url = urlsplit(value)
        # Edge uses a Windows Notification Service region as the endpoint host.
        prefix = "/" if re.fullmatch(r"[a-z0-9-]+\.notify\.windows\.com", url.netloc) else (
            PUSH_HOSTS.get(url.netloc)
        )
        if (
            url.scheme != "https" or not prefix or url.fragment
            or not url.path.startswith(prefix)
            or len(url.path) <= len(prefix)
            or not re.fullmatch(r"/[A-Za-z0-9._~:=+/-]+", url.path)
            or {".", ".."}.intersection(url.path.split("/"))
        ):
            raise ValueError("Serviço Web Push não reconhecido.")
        return value


@dataclass(frozen=True)
class Settings:
    private_key: str
    public_key: str
    subject: str


@lru_cache(maxsize=8)
def load_settings(private_key: str, subject: str) -> Settings | None:
    if not private_key or not subject:
        return None
    try:
        raw = decode_key(private_key)
        if len(raw) != 32 or not re.fullmatch(r"mailto:[^\s@]+@[^\s@]+\.[^\s@]+", subject):
            raise ValueError
        key = ec.derive_private_key(int.from_bytes(raw, "big"), ec.SECP256R1())
    except ValueError:
        logger.warning("Configuração VAPID inválida. O Web Push está desativado.")
        return None
    public = key.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
    return Settings(private_key, base64.urlsafe_b64encode(public).decode().rstrip("="), subject)


def settings() -> Settings | None:
    return load_settings(
        os.getenv("DOT_PUSH_VAPID_PRIVATE_KEY", "").strip(),
        os.getenv("DOT_PUSH_VAPID_SUBJECT", "").strip(),
    )


class PushSession(requests.Session):
    def post(self, url, **kwargs):
        return super().post(url, allow_redirects=False, **kwargs)


def preview_text(content: str, limit: int = 140) -> str:
    """Prévia legível da resposta para a notificação: sem Markdown, em uma linha."""
    text = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", content)
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"(?m)^\s{0,3}(#{1,6}\s+|>\s?|[-*+]\s+|\d+[.)]\s+)", "", text)
    text = re.sub(r"[`*_~]+", "", text)
    text = " ".join(text.split())
    return text[:limit - 1].rstrip() + "…" if len(text) > limit else text


def deliver(subscription: dict, payload: dict, config: Settings) -> int:
    # Keep the request on the prevalidated browser push service.
    with PushSession() as session:
        try:
            response = webpush(
                subscription_info=subscription,
                data=json.dumps(payload),
                vapid_private_key=config.private_key,
                vapid_claims={"sub": config.subject},
                timeout=5,
                ttl=TTL,
                requests_session=session,
            )
        except WebPushException as error:
            response = error.response
            if response is None:
                raise
        return response.status_code


def approval_payload(conn: Connection, job: dict) -> dict | None:
    """Aviso que abre direto no pedido. None: já decidido, ou junta com os próximos.

    O bot parado no meio do trabalho avisa na hora. O resto sai no máximo a cada 30 minutos por
    aparelho, com a contagem do que espera."""
    row = conn.execute(
        """SELECT a.action, a.status, m.content, coalesce(b.name, %s) AS bot_name,
                  s.approvals_sent_at + %s * interval '1 second' AS free_at,
                  coalesce(s.approvals_sent_at + %s * interval '1 second' > clock_timestamp(), false) AS wait
           FROM approvals a JOIN messages m ON m.id = a.message_id
           JOIN conversations c ON c.id = a.conversation_id LEFT JOIN bots b ON b.id = c.bot_id
           JOIN push_subscriptions s ON s.endpoint = %s
           WHERE a.id = %s""",
        (HANNI_NAME, APPROVALS_EVERY, APPROVALS_EVERY, job["endpoint"], job["approval_id"]),
    ).fetchone()
    if row is None or row["status"] != "pending":
        conn.execute("DELETE FROM push_deliveries WHERE id = %s", (job["id"],))
        return None
    payload = {"kind": "approval", "bot": str(job["bot_id"]) if job["bot_id"] else None,
               "item": str(job["approval_id"]), "title": f"{row['bot_name']} precisa do seu OK",
               "body": preview_text(str(row["content"]))}
    if row["action"] in URGENT_APPROVALS:
        return payload
    if row["wait"]:
        conn.execute("UPDATE push_deliveries SET next_attempt = %s WHERE id = %s", (row["free_at"], job["id"]))
        return None
    grouped = conn.execute(
        """DELETE FROM push_deliveries d USING approvals a
           WHERE a.id = d.approval_id AND d.endpoint = %s AND d.id <> %s
               AND a.status = 'pending' AND NOT a.action = ANY(%s) RETURNING d.id""",
        (job["endpoint"], job["id"], list(URGENT_APPROVALS)),
    ).fetchall()
    conn.execute("UPDATE push_subscriptions SET approvals_sent_at = clock_timestamp() WHERE endpoint = %s",
                 (job["endpoint"],))
    if grouped:
        payload |= {"item": None, "title": "ZaiZai", "body": f"{len(grouped) + 1} pedidos esperando o seu OK."}
    return payload


def process_delivery(conn: Connection) -> bool:
    config = settings()
    if config is None:
        return False
    with conn.transaction():
        job = conn.execute(
            """SELECT d.*, s.p256dh, s.auth, s.public_key, s.user_id AS owner_id,
                      u.disabled_at, c.is_demo,
                      d.created_at <= clock_timestamp() - %s * interval '1 second' AS expired
               FROM push_deliveries d JOIN push_subscriptions s USING (endpoint)
               JOIN users u ON u.id = s.user_id JOIN companies c ON c.id = u.company_id
               WHERE d.next_attempt <= clock_timestamp()
               ORDER BY d.next_attempt, d.id LIMIT 1 FOR UPDATE OF d SKIP LOCKED FOR NO KEY UPDATE OF s SKIP LOCKED""",
            (TTL,),
        ).fetchone()
        if job is None:
            return False
        if (
            job["expired"] or job["user_id"] != job["owner_id"] or job["disabled_at"]
            or (job["is_demo"] and not demo_mode()) or job["public_key"] != config.public_key
        ):
            conn.execute("DELETE FROM push_deliveries WHERE id = %s", (job["id"],))
            return True

        try:
            if job["approval_id"] is not None:
                payload = approval_payload(conn, job)
                if payload is None:
                    return True
            else:
                payload = {"kind": job["kind"], "bot": str(job["bot_id"]) if job["bot_id"] else None}
            if job["alert_message_id"] is not None:
                payload["event"] = str(job["alert_message_id"])
            # Prévia da resposta e nome/ícone do agente: o payload vai cifrado com as chaves
            # da assinatura, então só o aparelho da pessoa lê o texto.
            preview_row = None
            if job["alert_message_id"] is not None:
                preview_row = conn.execute(
                    "SELECT content, bot_name FROM messages WHERE id = %s",
                    (job["alert_message_id"],),
                ).fetchone()
            elif job["kind"] == "message":
                preview_row = conn.execute(
                    """SELECT m.content, m.bot_name FROM messages m
                       JOIN conversations c ON c.id = m.conversation_id
                       WHERE (c.user_id = %s OR c.bot_id IS NOT NULL) AND c.bot_id IS NOT DISTINCT FROM %s::uuid
                         AND m.role = 'assistant'
                       ORDER BY m.id DESC LIMIT 1""",
                    (job["owner_id"], job["bot_id"]),
                ).fetchone()
            if preview_row is not None:
                text = preview_text(str(preview_row["content"]))
                if text:
                    payload["body"] = text
                if preview_row["bot_name"]:
                    payload["title"] = str(preview_row["bot_name"])
            if job["bot_id"]:
                payload["icon"] = f"/api/bots/{job['bot_id']}/icon.png"
            status = deliver(
                {"endpoint": job["endpoint"], "keys": {key: job[key] for key in ("p256dh", "auth")}},
                payload,
                config,
            )
        except (requests.RequestException, VapidException, WebPushException, ValueError):
            status = 503
        if status in (404, 410):
            conn.execute("DELETE FROM push_subscriptions WHERE endpoint = %s", (job["endpoint"],))
        elif (status == 429 or status >= 500) and job["attempts"] < 2:
            conn.execute(
                """UPDATE push_deliveries SET attempts = attempts + 1,
                          next_attempt = clock_timestamp() + %s * interval '1 second'
                   WHERE id = %s""",
                (30 * 2 ** job["attempts"], job["id"]),
            )
        else:
            if not 200 <= status < 300:
                logger.warning("Entrega Web Push descartada (status %s).", status)
            conn.execute("DELETE FROM push_deliveries WHERE id = %s", (job["id"],))
        return True


if __name__ == "__main__":
    private = ec.generate_private_key(ec.SECP256R1()).private_numbers().private_value
    key = base64.urlsafe_b64encode(private.to_bytes(32, "big")).decode().rstrip("=")
    print(f"DOT_PUSH_VAPID_PRIVATE_KEY={key}")
