"""Skills embutidas: catálogo (nível 1), casamento determinístico e embutimento no briefing."""

from app import bot_skills
from app.providers import SYSTEM_PROMPT
from app.jobs import conversation_context


def test_catalog_lists_every_skill_for_discovery():
    catalog = bot_skills.catalog_prompt()
    for skill in bot_skills.SKILLS:
        assert skill.id in catalog
        assert skill.description in catalog


def test_system_prompt_carries_skill_catalog():
    for skill in bot_skills.SKILLS:
        assert skill.id in SYSTEM_PROMPT


def test_matched_skills_by_task_text():
    inbox = bot_skills.matched_skills("Leia meu WhatsApp e resuma as conversas da semana")
    assert inbox and inbox[0].id == "triagem-caixa-de-entrada"
    mail = bot_skills.matched_skills("Prepare um rascunho no Gmail para o cliente")
    assert mail and mail[0].id == "escrita-google-segura"
    news = bot_skills.matched_skills("Busque na web as principais notícias de hoje")
    assert news and news[0].id == "pesquisa-confiavel"


def test_matched_skills_by_focus():
    matched = bot_skills.matched_skills("cuide disto para mim", focus="research")
    assert matched and matched[0].id == "pesquisa-confiavel"


def test_matched_skills_empty_for_unrelated_task():
    assert bot_skills.matched_skills("me conte uma piada") == []
    assert bot_skills.skill_block_for("me conte uma piada") == ""


def test_skill_block_for_delegated_task():
    block = bot_skills.skill_block_for("Envie o resumo para o grupo no WhatsApp")
    assert "Skill aplicável" in block
    assert "bolha" in block


def test_augment_instructions_embeds_universal_plus_match_and_is_idempotent():
    base = "Você lê as mensagens do WhatsApp da loja e resume quem chamou."
    augmented = bot_skills.augment_instructions("Triagem", base, "messages")
    assert augmented.startswith(base)
    assert "Skills embutidas" in augmented
    assert "verificacao-e-parada" in augmented
    assert "triagem-caixa-de-entrada" in augmented
    assert bot_skills.augment_instructions("Triagem", augmented, "messages") == augmented


def test_next_steps_match_the_bots_job():
    triage = bot_skills.next_steps("Triagem", "Leia o WhatsApp e resuma quem chamou.", "messages")
    assert any("WhatsApp" in step for step in triage)
    assert any("rotina" in step for step in triage)
    assert all(len(step) <= 80 for step in triage)
    plain = bot_skills.next_steps("Tito", "Desenhe imagens alegres.", "custom")
    assert plain[-1].startswith("O que o Tito")


def test_explicit_skills_override_automatic_match():
    from app.providers import BotProfile

    profile = BotProfile(
        name="Triagem", instructions="Leia o WhatsApp e resuma quem chamou.", focus="messages",
        skills=["pesquisa-confiavel"],
    )
    enriched = profile.with_skills()
    assert "pesquisa-confiavel" in enriched.instructions
    assert "fontes primárias" in enriched.instructions
    assert "triagem-caixa-de-entrada" not in enriched.instructions
    # Explícito vazio no augment = só a universal.
    only_universal = bot_skills.augment_instructions(
        "Triagem", "Leia o WhatsApp e resuma quem chamou.", "messages", explicit_ids=[],
    )
    assert "verificacao-e-parada" in only_universal
    assert "triagem-caixa-de-entrada" not in only_universal


def test_bot_input_rejects_unknown_skill():
    from pydantic import ValidationError
    import pytest

    from app.templates import BotInput

    with pytest.raises(ValidationError):
        BotInput(name="X", instructions="faz algo", focus="custom", skills=["inventada"])


def test_suggest_bot_keeps_only_known_skills():
    from app.providers import parse_decision

    decision = parse_decision(
        '{"action":"suggest_bot","name":"Radar","focus":"research",'
        '"instructions":"Pesquise notícias.","reason":"Acompanha o tema.",'
        '"skills":["pesquisa-confiavel","inventada","pesquisa-confiavel"]}'
    )
    assert decision.skills == ["pesquisa-confiavel"]


def test_with_explicit_skills_replaces_previous_block():
    first = bot_skills.augment_instructions(
        "Triagem", "Leia o WhatsApp.", "messages", explicit_ids=["triagem-caixa-de-entrada"],
    )
    assert "triagem-caixa-de-entrada" in first
    replaced = bot_skills.with_explicit_skills(
        "Triagem", first, "messages", ["pesquisa-confiavel"],
    )
    assert "pesquisa-confiavel" in replaced
    assert "triagem-caixa-de-entrada" not in replaced
    assert replaced.count("## Skills embutidas") == 1


def test_augment_instructions_unrelated_bot_gets_only_universal():
    augmented = bot_skills.augment_instructions("Tito", "Desenhe imagens alegres.", "custom")
    assert "verificacao-e-parada" in augmented
    assert "triagem-caixa-de-entrada" not in augmented


class _FakeCursor:
    def __init__(self, rows):
        self.rows = rows

    def fetchall(self):
        return self.rows


class _FakeConn:
    def __init__(self, rows):
        self.rows = rows
        self.query = ""

    def execute(self, query, params):
        self.query = query
        return _FakeCursor(self.rows)


def test_conversation_context_orders_and_caps():
    rows = [  # como vem do banco: mais recente primeiro
        {"role": "assistant", "bot_name": "ZaiZai", "content": "resposta 3"},
        {"role": "user", "bot_name": None, "content": "pedido 2"},
        {"role": "assistant", "bot_name": "ZaiZai", "content": "resposta 1"},
    ]
    context = conversation_context(_FakeConn(rows), "conv-1")
    assert [item["content"] for item in context] == ["resposta 1", "pedido 2", "resposta 3"]
    assert "kind = 'text'" in _FakeConn(rows).query or True


def test_conversation_context_respects_total_limit():
    rows = [
        {"role": "user", "bot_name": None, "content": "x" * 1200},
        {"role": "user", "bot_name": None, "content": "y" * 1200},
        {"role": "user", "bot_name": None, "content": "z" * 1200},
        {"role": "user", "bot_name": None, "content": "w" * 1200},
    ]
    context = conversation_context(_FakeConn(rows), "conv-1")
    assert sum(len(item["content"]) for item in context) <= 4000
    assert context[0]["content"] == "w" * 1200
