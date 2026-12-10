"""Troca de modelo dentro da conversa: por bot e para a ZaiZai."""

from tests.test_agent import new_bot
from tests.test_flow import client, database, login  # noqa: F401
from tests.test_flow import pytestmark as needs_database

pytestmark = needs_database


def test_model_is_chosen_in_the_chat_for_bots_and_zaizai(database, monkeypatch):  # noqa: F811
    from app import credits

    tiers = []
    original = credits.Meter.reserve

    def spy(self, tier, *args, **kwargs):
        tiers.append(tier)
        return original(self, tier, *args, **kwargs)

    monkeypatch.setattr(credits.Meter, "reserve", spy)
    with client() as browser:
        login(browser)
        assert browser.get("/api/guide/tier").json() == {"tier": "equilibrado"}
        assert browser.post("/api/guide/tier", json={"tier": "turbo"}).status_code == 422
        assert browser.post("/api/guide/tier", json={"tier": "avancado"}).json() == {"tier": "avancado"}
        assert browser.get("/api/guide/tier").json() == {"tier": "avancado"}

        assert browser.post("/api/chat", json={"content": "Me ajuda com uma dúvida"}).status_code == 204
        assert tiers == ["avancado"]

        bot_id = new_bot(browser)
        changed = browser.post(f"/api/bots/{bot_id}/tier", json={"tier": "rapido"})
        assert changed.status_code == 200 and changed.json()["model_tier"] == "rapido"

    with client() as other:
        login(other, "bruno@demo.local")
        assert other.post(f"/api/bots/{bot_id}/tier", json={"tier": "avancado"}).status_code == 404
        assert other.get("/api/guide/tier").json() == {"tier": "equilibrado"}
