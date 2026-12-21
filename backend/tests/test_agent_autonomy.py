"""Autonomia de navegação: padrão conservador; exceção explícita por Zaibot."""

from contextlib import nullcontext
from types import SimpleNamespace
from uuid import uuid4

from app import agent
from app.providers import Click, ClickAt, Element, PageSnapshot, Press, TypeText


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


def test_autonomy_is_scoped_to_bot_and_can_be_revoked():
    owner, user, bot_id = uuid4(), uuid4(), uuid4()

    class Connection:
        enabled = False
        def transaction(self):
            return nullcontext()

        def execute(self, sql, args):
            assert "external_autonomy" in sql and args == (bot_id, owner, user)
            return self

        def fetchone(self):
            return {"external_autonomy": self.enabled}

    conn = Connection()
    run = agent.Run.__new__(agent.Run)
    run.conn = conn
    run.job = SimpleNamespace(read_only=False, bot_id=bot_id, company_id=owner, user_id=user)
    assert not run.autonomous()
    conn.enabled = True
    assert run.autonomous()
    run.job.read_only = True
    assert not run.autonomous()
    run.job.read_only = False
    conn.enabled = False
    assert not run.autonomous()


def test_external_actions_require_approval_by_default_but_not_after_opt_in():
    snapshot = page(el(1, "textarea", "textbox", "Mensagem"),
                    el(2, "button", "button", "Enviar"),
                    el(3, "button", "button", "Publicar"))
    for step in (TypeText(do="type", index=1, text="Oi", submit=True),
                 Click(do="click", index=2), Click(do="click", index=3),
                 Press(do="key", key="Enter")):
        assert agent.requires_handoff(step, snapshot, False)
        assert not agent.requires_handoff(step, snapshot, True)
    assert not agent.requires_handoff(Click(do="click", index=4),
                                      page(el(4, "a", "link", "Ler")), False)


def test_autonomy_handoff_explains_setting_and_manual_alternative():
    snapshot = page(el(1, "button", "button", "Pesquisar"))
    for step in (Click(do="click", index=1), ClickAt(do="click_xy", x=0.5, y=0.5),
                 Press(do="key", key="Enter"), TypeText(do="type", index=1, text="SS novembro")):
        assert agent.requires_handoff(step, snapshot, False)
        message = agent.autonomy_handoff(step, snapshot)
        assert "Não executei esta ação:" in message
        assert "autonomia para ações externas está desativada" in message
        assert "Modo agente ligado não ativa essa permissão" in message
        assert "Configurações do bot → Ações externas" in message
        assert "assumir o controle" in message
        assert "também permite alterações e envios" in message
        assert "tentar novamente" in message
        assert not agent.requires_handoff(step, snapshot, True)


def test_autonomy_handoff_keeps_draft_and_identifies_blocked_action():
    snapshot = page(el(1, "button", "button", "Pesquisar"))
    assert "Clicando em “Pesquisar”" in agent.autonomy_handoff(Click(do="click", index=1), snapshot)
    draft = agent.autonomy_handoff(TypeText(do="type", index=1, text="SS novembro"), snapshot)
    assert "Digitar no campo da página" in draft
    assert "Preparei este rascunho." in draft
    assert draft.endswith("SS novembro")
