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
            assert "autonomy" in sql and args == (bot_id, owner, user)
            return self

        def fetchone(self):
            return {"autonomy": "full" if self.enabled else "ask"}

    conn = Connection()
    run = agent.Run.__new__(agent.Run)
    run.conn = conn
    run.job = SimpleNamespace(read_only=False, allowed=False, bot_id=bot_id, company_id=owner, user_id=user)
    assert not run.autonomous()
    conn.enabled = True
    assert run.autonomous()
    run.job.read_only = True
    assert not run.autonomous()
    run.job.read_only = False
    conn.enabled = False
    assert not run.autonomous()
    # Liberada no cartão, só esta navegação; uma leitura continua sem poder agir.
    run.job.allowed = True
    assert run.autonomous()
    run.job.read_only = True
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


def test_task_permission_still_confirms_paying_and_deleting():
    pay = page(el(1, "button", "button", "Pagar agora"), el(2, "button", "button", "Enviar"))
    assert agent.irreversible(Click(do="click", index=1), pay) == "web.whatsapp.com: Pagar agora"
    assert agent.irreversible(Click(do="click", index=2), pay) is None
    # Enter e coordenada não dizem o que acionam: com o botão de pagar na tela, pergunta.
    for step in (Press(do="key", key="Enter"), ClickAt(do="click_xy", x=0.5, y=0.5),
                 TypeText(do="type", index=2, text="123", submit=True)):
        assert agent.irreversible(step, pay)
    assert agent.irreversible(Press(do="key", key="ArrowDown"), pay) is None
    assert agent.irreversible(TypeText(do="type", index=2, text="oi"), pay) is None
    chat = page(el(1, "button", "button", "Apagar conversa"), el(2, "textarea", "textbox", "Mensagem"))
    assert agent.irreversible(Click(do="click", index=1), chat)
    # Digitar DELETE e teclar Enter apaga tanto quanto clicar no botão.
    assert agent.irreversible(TypeText(do="type", index=2, text="DELETE", submit=True), chat)
    assert agent.irreversible(TypeText(do="type", index=2, text="oi"), chat) is None
