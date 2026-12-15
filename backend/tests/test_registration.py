import json
import ssl
from email.headerregistry import Address
from email.message import EmailMessage

import httpx

from app.registration import (
    RegistrationSettings, SendGridSettings, mail_settings, mail_status, send_mail, send_registration_email,
)
from app.signups import send_member_invite


def test_registration_email_uses_tls_and_canonical_url(monkeypatch):
    calls: list[tuple[object, ...]] = []
    messages: list[EmailMessage] = []

    class Mailbox:
        def __init__(self, host: str, port: int, timeout: int):
            calls.append((host, port, timeout))

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def starttls(self, context: ssl.SSLContext):
            calls.append(("tls", context.check_hostname))

        def login(self, username: str, password: str):
            calls.append(("login", username, password))

        def send_message(self, message: EmailMessage):
            messages.append(message)

    monkeypatch.setattr("app.registration.smtplib.SMTP", Mailbox)
    settings = RegistrationSettings(
        "https://dot.example.test",
        "smtp.example.test",
        587,
        Address(addr_spec="dot@example.test"),
        "starttls",
        "synthetic-user",
        "synthetic-password",
    )
    send_registration_email(settings, "owner@workspace.test", "dummy-token")
    assert calls == [
        ("smtp.example.test", 587, 10),
        ("tls", True),
        ("login", "synthetic-user", "synthetic-password"),
    ]
    [message] = messages
    assert str(message["To"]) == "owner@workspace.test"
    assert "https://dot.example.test/#cadastro=dummy-token" in message.get_body(
        preferencelist=("plain",)
    ).get_content()
    assert 'href="https://dot.example.test/#cadastro=dummy-token"' in message.get_body(
        preferencelist=("html",)
    ).get_content().replace("'", '"')
    assert "synthetic-password" not in message.as_string()


def test_mail_has_plain_text_and_safe_html(monkeypatch):
    messages = []

    class Mailbox:
        def __init__(self, *_args, **_kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def starttls(self, **_kwargs):
            pass

        def send_message(self, message):
            messages.append(message)

    monkeypatch.setattr("app.registration.smtplib.SMTP", Mailbox)
    settings = RegistrationSettings(
        "https://zaizai.example.test", "smtp.example.test", 587,
        Address(addr_spec="contato@example.test"), "starttls", "", "",
    )
    url = "https://zaizai.example.test/#convite=fake"
    assert send_mail(settings, "pessoa@example.test", "Seu convite",
                     "Oi, <pessoa>!\n\nAbra o link.", action_url=url)
    message = messages[0]
    plain = message.get_body(preferencelist=("plain",)).get_content()
    html = message.get_body(preferencelist=("html",)).get_content()
    assert "<pessoa>" in plain
    assert "&lt;pessoa&gt;" in html and "<pessoa>" not in html
    assert f"href='{url}'" in html


def test_sendgrid_settings_take_priority_over_legacy_smtp(monkeypatch):
    monkeypatch.setenv("DOT_PUBLIC_URL", "https://zaizai.example.test")
    monkeypatch.setenv("COOKIE_SECURE", "1")
    monkeypatch.setenv("DOT_DEMO_MODE", "0")
    monkeypatch.setenv("DOT_SENDGRID_API_KEY", "SG.fake.key")
    monkeypatch.setenv("DOT_MAIL_FROM", "noreply@xunseen.com")
    monkeypatch.delenv("DOT_SMTP_HOST", raising=False)
    settings = mail_settings()
    assert isinstance(settings, SendGridSettings)
    assert settings.sender.addr_spec == "noreply@xunseen.com"
    assert "SG.fake.key" not in repr(settings)


def test_mail_status_accepts_legacy_sender_and_surfaces_configuration_errors(monkeypatch):
    monkeypatch.setenv("DOT_PUBLIC_URL", "https://zaizai.example.test/")
    monkeypatch.setenv("DOT_DEMO_MODE", "0")
    monkeypatch.setenv("COOKIE_SECURE", "1")
    monkeypatch.setenv("DOT_SENDGRID_API_KEY", "SG.fake.key")
    monkeypatch.setenv("DOT_MAIL_FROM", "")
    monkeypatch.setenv("DOT_SMTP_FROM", "ZaiZai <noreply@xunseen.com>")
    assert mail_settings().sender == Address("ZaiZai", addr_spec="noreply@xunseen.com")
    assert mail_status() == {"provider": "SendGrid", "issue": None}

    monkeypatch.setenv("DOT_MAIL_FROM", "no-reply@one.test, no-reply@two.test")
    result = mail_status()
    assert result == {"provider": None, "issue": "Configure um remetente verificado em DOT_MAIL_FROM."}
    monkeypatch.setenv("DOT_PUBLIC_URL", "")
    assert "DOT_PUBLIC_URL" in str(mail_status()["issue"])
    monkeypatch.setenv("DOT_PUBLIC_URL", "https://zaizai.example.test:invalid")
    assert "DOT_PUBLIC_URL" in str(mail_status()["issue"])


def test_sendgrid_mail_send_uses_both_formats_and_disables_tracking(monkeypatch):
    requests = []
    real_client = httpx.Client

    def handler(request):
        requests.append(request)
        return httpx.Response(202)

    monkeypatch.setattr(
        "app.registration.httpx.Client",
        lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs),
    )
    settings = SendGridSettings(
        "https://zaizai.example.test", Address(addr_spec="noreply@xunseen.com"), "SG.fake.key",
    )
    url = "https://zaizai.example.test/#convite=dummy-token"
    assert send_mail(settings, "pessoa@example.test", "Seu convite",
                     f"Oi, <pessoa>!\n\n{url}", action_url=url)
    [request] = requests
    assert request.method == "POST"
    assert str(request.url) == "https://api.sendgrid.com/v3/mail/send"
    assert request.headers["authorization"] == "Bearer SG.fake.key"
    payload = json.loads(request.content)
    assert payload["from"]["email"] == "noreply@xunseen.com"
    assert payload["personalizations"][0]["to"] == [{"email": "pessoa@example.test"}]
    assert "<pessoa>" in payload["content"][0]["value"]
    assert "&lt;pessoa&gt;" in payload["content"][1]["value"]
    assert f"href='{url}'" in payload["content"][1]["value"]
    assert payload["tracking_settings"]["click_tracking"]["enable"] is False
    assert payload["tracking_settings"]["open_tracking"]["enable"] is False


def test_sendgrid_rejection_does_not_log_secret_or_response(monkeypatch, caplog):
    real_client = httpx.Client
    monkeypatch.setattr(
        "app.registration.httpx.Client",
        lambda **kwargs: real_client(
            transport=httpx.MockTransport(
                lambda _: httpx.Response(403, text="SG.fake.key private details")
            ), **kwargs
        ),
    )
    settings = SendGridSettings(
        "https://zaizai.example.test", Address(addr_spec="noreply@xunseen.com"), "SG.fake.key",
    )
    assert not send_mail(settings, "pessoa@example.test", "Convite", "Olá")
    assert "SG.fake.key" not in caplog.text
    assert "403" in caplog.text


def test_member_invite_uses_mail_template_and_link(monkeypatch):
    sent = []
    monkeypatch.setattr(
        "app.signups.send_mail",
        lambda settings, email, subject, body, action_url=None, action_label=None:
            sent.append((email, subject, body, action_url, action_label)) or True,
    )
    link = "https://zaizai.example.test/#convite=dummy-token"
    assert send_member_invite(object(), "novo@example.test", "Estúdio Aurora", "member", link)
    assert sent == [(
        "novo@example.test", "Convite para entrar em Estúdio Aurora no ZaiZai",
        "Você foi convidado para entrar em Estúdio Aurora como membro no ZaiZai.\n\n"
        "Abra o link para escolher seu nome e criar sua senha. Ele vale por 72 horas.\n\n"
        f"{link}\n\nSe não esperava este convite, pode ignorar esta mensagem.",
        link, "Aceitar convite",
    )]
