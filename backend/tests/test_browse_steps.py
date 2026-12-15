"""Passos visuais do agente: clique por coordenada e look (captura sob demanda)."""

from app.agent import describe, requires_handoff
from app.providers import (
    SYSTEM_PROMPT_JSON,
    BotProfile,
    BrowseContext,
    ChatCompletionsProvider,
    ClickAt,
    Element,
    Look,
    PageSnapshot,
    parse_step,
    prompt_json,
)


def test_decision_prompt_reuses_context_before_asking_again():
    # "Sim, ativa o vigia" logo depois de a pessoa dar fonte/tema não pode virar
    # "qual fonte devo monitorar?" de novo: o prompt manda reaproveitar antes de perguntar.
    assert "reaproveite sem perguntar de novo" in SYSTEM_PROMPT_JSON
    assert "já foi dito em qualquer mensagem recente" in SYSTEM_PROMPT_JSON


def _page() -> PageSnapshot:
    return PageSnapshot(url="https://example.com", title="Ex", text="oi", elements=[
        Element(index=1, tag="button", kind="button", label="Enviar", cx=0.97, cy=0.88),
    ])


def test_parse_click_xy_and_look():
    click = parse_step('{"do":"click_xy","x":0.97,"y":0.88}')
    assert isinstance(click, ClickAt)
    assert click.x == 0.97 and click.y == 0.88
    assert isinstance(parse_step('{"do":"look"}'), Look)


def test_click_xy_requires_autonomy():
    page = _page()
    step = ClickAt(do="click_xy", x=0.5, y=0.5)
    assert requires_handoff(step, page, autonomy=False)
    assert not requires_handoff(step, page, autonomy=True)


def test_look_never_requires_handoff():
    assert not requires_handoff(Look(do="look"), _page(), autonomy=False)


def test_describe_visual_steps():
    page = _page()
    assert "Clicando na tela" in describe(ClickAt(do="click_xy", x=0.97, y=0.88), page)
    assert "Olhando a tela" in describe(Look(do="look"), page)


def test_browse_step_attaches_look_screenshot_as_image(monkeypatch):
    seen = {}

    def fake_complete(self, system, text, images=None, kind="browse", **kwargs):
        seen["images"] = images
        return '{"do":"done","summary":"vi a tela"}'

    monkeypatch.setattr(ChatCompletionsProvider, "complete", fake_complete)
    provider = ChatCompletionsProvider("https://ia.example/v1", "demo-model", "synthetic-token")
    page = _page()
    page.screenshot = "QUJD"
    context = BrowseContext(
        goal="olhe a tela", bot=BotProfile(name="Triagem", instructions="x", focus="messages"),
        page=page, done_steps=[], step=0, max_steps=15,
    )
    step = provider.browse_step(context)
    assert step.do == "done"
    assert seen["images"] and seen["images"][0].name == "tela.jpg"
    assert seen["images"][0].data == "QUJD"


def test_with_skills_applies_to_preexisting_bots():
    old = BotProfile(
        name="Triagem antiga", instructions="Leia o WhatsApp e resuma.", focus="messages",
    )
    enriched = old.with_skills()
    assert enriched.instructions.startswith("Leia o WhatsApp e resuma.")
    assert "Skills embutidas" in enriched.instructions
    assert "triagem-caixa-de-entrada" in enriched.instructions
    assert enriched.with_skills().instructions == enriched.instructions


def test_with_skills_skips_primary_and_empty():
    primary = BotProfile(name="ZaiZai", instructions="orquestre", focus="custom")
    assert primary.with_skills() is primary
    empty = BotProfile(name="Vazio", instructions="", focus="custom")
    assert empty.with_skills() is empty


def test_html_artifact_builds_and_validates():
    import pytest

    from app.artifact_skills import design_skill
    from app.office import OfficeError, build

    data, mime = build("html", "<!doctype html><html><body>Oi</body></html>", [])
    assert mime == "text/html"
    assert data.startswith(b"<!doctype html>")
    with pytest.raises(OfficeError):
        build("html", "só texto, sem estrutura de página", [])
    assert "<!doctype html>" in design_skill("html")


def test_make_file_accepts_html_format():
    from app.providers import parse_decision

    decision = parse_decision(
        '{"action":"make_file","name":"Convite","format":"html","brief":"página de festa"}',
    )
    assert decision.format == "html"


def test_screenshot_stays_out_of_prompt_json():
    page = _page()
    page.screenshot = "QUJD" * 100
    assert "QUJD" not in prompt_json(page)
    assert "cx" in prompt_json(page)
