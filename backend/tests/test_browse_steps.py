"""Passos visuais do agente: clique por coordenada e look (captura sob demanda)."""

from app.agent import describe, requires_handoff
from app.providers import (
    ClickAt,
    Element,
    Look,
    PageSnapshot,
    parse_step,
    prompt_json,
)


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


def test_screenshot_stays_out_of_prompt_json():
    page = _page()
    page.screenshot = "QUJD" * 100
    assert "QUJD" not in prompt_json(page)
    assert "cx" in prompt_json(page)
