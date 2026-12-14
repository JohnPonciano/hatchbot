import ssl
from email.headerregistry import Address
from email.message import EmailMessage

from app.registration import RegistrationSettings, send_mail, send_registration_email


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
