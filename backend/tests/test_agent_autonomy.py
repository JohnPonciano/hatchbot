"""Autonomia de navegação: o agente lê/navega sozinho; só envio/ação irreversível pede a pessoa."""

from app import agent
from app.providers import Click, Element, PageSnapshot, Press, TypeText


def page(*elements: Element) -> PageSnapshot:
    return PageSnapshot(url="https://web.whatsapp.com/", title="WhatsApp", text="", elements=list(elements))


def el(index: int, tag: str, kind: str | None = None, label: str = "") -> Element:
    return Element(index=index, tag=tag, kind=kind, label=label)


def test_click_on_conversation_listitem_is_autonomous():
    # Conversas do WhatsApp são div/listitem, não links: o agente precisa poder abrir e ler.
    snapshot = page(el(1, "div", "listitem", "Maria — oi, tudo bem?"))
    assert agent.reads(Click(do="click", index=1), snapshot)


def test_click_on_link_and_tab_is_autonomous():
    snapshot = page(el(1, "a", None, "Notícia"), el(2, "div", "tab", "Conversas"))
    assert agent.reads(Click(do="click", index=1), snapshot)
    assert agent.reads(Click(do="click", index=2), snapshot)


def test_click_on_send_button_still_asks():
    snapshot = page(el(1, "button", "button", "Enviar"))
    assert agent.sends(Click(do="click", index=1), snapshot)
    assert not agent.reads(Click(do="click", index=1), snapshot)


def test_click_on_destructive_label_still_asks():
    snapshot = page(el(1, "div", "listitem", "Apagar conversa"))
    assert not agent.reads(Click(do="click", index=1), snapshot)


def test_click_on_form_field_is_not_read():
    snapshot = page(el(1, "textarea", "textbox", "Mensagem"))
    assert not agent.reads(Click(do="click", index=1), snapshot)


def test_plain_container_without_action_label_is_read():
    snapshot = page(el(1, "div", None, "Cartão de contato"))
    assert agent.reads(Click(do="click", index=1), snapshot)


def test_navigation_keys_allowed_but_enter_asks():
    assert "ArrowDown" in agent.NAV_KEYS
    assert "Enter" not in agent.NAV_KEYS
    assert agent.sends(Press(do="key", key="Enter"), page())
    assert not agent.sends(Press(do="key", key="ArrowDown"), page())


def test_typing_with_submit_is_send():
    assert agent.sends(TypeText(do="type", index=1, text="oi", submit=True), page())
    assert not agent.sends(TypeText(do="type", index=1, text="oi", submit=False), page())


def test_unclassified_action_buttons_require_confirmation():
    # Rótulo "inofensivo" não torna um botão/submit leitura: aceita termo / submete form.
    for label, tag, kind in (
        ("Aceitar termos", "button", "button"),
        ("Salvar", "button", None),
        ("Submit", "input", "submit"),
        ("Continuar", "div", "button"),
    ):
        snapshot = page(el(1, tag, kind, label))
        assert not agent.reads(Click(do="click", index=1), snapshot), label


def test_submit_kind_requires_confirmation_even_on_container_tag():
    snapshot = page(el(1, "div", "submit", "Enviar formulário"))
    assert not agent.reads(Click(do="click", index=1), snapshot)
