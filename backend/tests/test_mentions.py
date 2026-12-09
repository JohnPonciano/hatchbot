from app.chat import mentioned
from app.providers import BotProfile, ChatContext, MockProvider, Reply, Teammate

LIA = BotProfile(name="Lia", instructions="Leia o WhatsApp.", focus="messages")
VIGIA = BotProfile(name="Vigia de operações", instructions="Acompanhe.", focus="followup")
ROSTER = [("ZaiZai", None), ("Lia", LIA), ("Vigia de operações", VIGIA)]


def names(text: str) -> list[str]:
    return [bot.name if bot else "ZaiZai" for bot in mentioned(text, ROSTER)]


def test_mentions_follow_text_order_and_ignore_case() -> None:
    assert names("@vigia de operações e @LIA, cc @ZaiZai") == ["Vigia de operações", "Lia", "ZaiZai"]


def test_mentions_ignore_emails_and_partial_names() -> None:
    assert names("mande para ana@Lia.com e @Liana") == []
    assert names("@Lia @lia") == ["Lia"]


def test_zaizai_delegates_to_matching_teammate() -> None:
    context = ChatContext(
        history=[],
        recent_checks=[],
        message="Me ajuda a responder o WhatsApp",
        is_primary=True,
        team=[Teammate(name="ZaiZai", focus="guide"), Teammate(name="Lia", focus="messages")],
    )
    decision = MockProvider().choose(context)
    assert isinstance(decision, Reply) and "@Lia" in decision.text
