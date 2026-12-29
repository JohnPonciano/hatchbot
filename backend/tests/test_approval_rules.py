"""Regras de aprovação salvas: escopo de conversa não vaza; escopo de agente vale em qualquer conversa."""

from uuid import uuid4

from app import approval_rules
from tests.test_flow import database, pytestmark  # noqa: F401


def _seed(conn) -> tuple[tuple, object, object, object, object]:
    user = conn.execute(
        "SELECT id, company_id FROM users WHERE email = 'ana@demo.local'"
    ).fetchone()
    owner = user["company_id"], user["id"]
    bots = []
    for name in ("Bot Um", "Bot Dois"):
        bots.append(conn.execute(
            """INSERT INTO bots (company_id, user_id, name, instructions, focus)
               VALUES (%s, %s, %s, 'x', 'research') RETURNING id""",
            (owner[0], owner[1], name),
        ).fetchone()["id"])
    conversations = []
    for bot_id in bots:
        conversations.append(conn.execute(
            "INSERT INTO conversations (company_id, user_id, bot_id) VALUES (%s, %s, %s) RETURNING id",
            (owner[0], owner[1], bot_id),
        ).fetchone()["id"])
    return owner, bots[0], bots[1], conversations[0], conversations[1]


def test_approval_rule_scopes(database):  # noqa: F811
    with database() as conn:
        (company_id, user_id), bot1, bot2, conv1, conv2 = _seed(conn)
        allowed = approval_rules.allowed

        approval_rules.grant(conn, company_id, user_id, bot1, "conversation", conv1,
                             "srv1", "Servidor Um", "email_organizar")
        # Duplicado não explode nem duplica.
        approval_rules.grant(conn, company_id, user_id, bot1, "conversation", conv1,
                             "srv1", "Servidor Um", "email_organizar")
        assert allowed(conn, company_id, user_id, bot1, conv1, "srv1", "email_organizar") == "conversation"
        # Outra conversa, outro agente e outra ferramenta não herdam a permissão.
        assert allowed(conn, company_id, user_id, bot1, conv2, "srv1", "email_organizar") is None
        assert allowed(conn, company_id, user_id, bot2, conv1, "srv1", "email_organizar") is None
        assert allowed(conn, company_id, user_id, bot1, conv1, "srv1", "drive_editar") is None
        assert allowed(conn, uuid4(), user_id, bot1, conv1, "srv1", "email_organizar") is None

        approval_rules.grant(conn, company_id, user_id, bot1, "bot", conv1,
                             "srv1", "Servidor Um", "email_organizar")
        # Escopo de agente vale em qualquer conversa; o de conversa tem precedência na sua.
        assert allowed(conn, company_id, user_id, bot1, conv2, "srv1", "email_organizar") == "bot"
        assert allowed(conn, company_id, user_id, bot1, conv1, "srv1", "email_organizar") == "conversation"

        rules = approval_rules.listing(conn, company_id, user_id)
        assert [(rule["scope"], rule["bot_name"], rule["tool"]) for rule in rules] == [
            ("bot", "Bot Um", "email_organizar"),
            ("conversation", "Bot Um", "email_organizar"),
        ]

        bot_rule = next(rule for rule in rules if rule["scope"] == "bot")
        assert approval_rules.revoke(conn, company_id, user_id, bot_rule["id"]) is True
        assert approval_rules.revoke(conn, company_id, user_id, bot_rule["id"]) is False
        assert allowed(conn, company_id, user_id, bot1, conv2, "srv1", "email_organizar") is None
        assert allowed(conn, company_id, user_id, bot1, conv1, "srv1", "email_organizar") == "conversation"


def test_recipient_is_recognized_only_when_there_is_exactly_one():
    to = approval_rules.recipient_of
    assert to("send_email", {"to": "Carla <Carla@X.com>", "body": "oi"}) == "carla@x.com"
    assert to("send_message", {"phone": "+55 (11) 98888-7777", "text": "oi"}) == "5511988887777"
    assert to("send_email", {"to": ["carla@x.com"], "from": "eu@loja.com"}) == "carla@x.com"
    for tool, arguments in (
        ("send_email", {"to": "carla@x.com", "bcc": "outro@y.com"}),
        ("send_email", {"to": "carla@x.com", "forwardAddress": "outro@y.com"}),
        ("send_email", {"to": "carla@x.com", "extra": {"copy": "outro@y.com"}}),
        ("send_email", {"to": ["carla@x.com", "todos"]}),
        ("send_email", {"to": "todos os clientes"}),
        ("send_email", {"body": "oi"}),
        ("send_payment", {"to": "carla@x.com"}),
        ("payment_create", {"to": "carla@x.com"}),
        ("delete_contact", {"email": "carla@x.com"}),
    ):
        assert to(tool, arguments) is None, (tool, arguments)


def test_recipient_rule_covers_one_person_and_one_tool(database):  # noqa: F811
    with database() as conn:
        (company_id, user_id), bot1, bot2, conv1, conv2 = _seed(conn)
        carla = {"to": "carla@x.com", "body": "qualquer texto"}

        def allowed(bot=bot1, conversation=conv2, tool="send_email", arguments=carla):
            return approval_rules.allowed(conn, company_id, user_id, bot, conversation, "srv1", tool, arguments)

        approval_rules.grant(conn, company_id, user_id, bot1, "recipient", conv1, "srv1", "Correio", "send_email", None)
        assert approval_rules.listing(conn, company_id, user_id) == []
        for _ in range(2):
            approval_rules.grant(conn, company_id, user_id, bot1, "recipient", conv1, "srv1", "Correio", "send_email",
                                 "carla@x.com")
        assert allowed() == "recipient"
        assert allowed(arguments={"to": "outra@x.com"}) is None
        assert allowed(arguments={**carla, "cc": "outra@x.com"}) is None
        assert allowed(arguments=None) is None and allowed(bot=bot2) is None and allowed(tool="send_sms") is None
        rule, = approval_rules.listing(conn, company_id, user_id)
        assert rule["recipient"] == "carla@x.com"
        assert approval_rules.revoke(conn, company_id, user_id, rule["id"]) and allowed() is None
