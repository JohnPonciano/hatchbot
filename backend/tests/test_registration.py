import ssl
from email.headerregistry import Address
from email.message import EmailMessage

from app.registration import RegistrationSettings, send_registration_email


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
    assert "https://dot.example.test/#cadastro=dummy-token" in message.get_content()
    assert "synthetic-password" not in message.as_string()
