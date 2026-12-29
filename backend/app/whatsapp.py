"""Mensagem pelo WhatsApp no modo agente: acha a pessoa, pede aprovação, envia uma vez e conta o resultado.

O caminho na tela é do serviço do navegador (`browser/whatsapp.py`). Aqui ficam as decisões: quem precisa
aprovar, o que nunca se repete e o que a pessoa lê quando algo não dá certo.
"""

import base64
from datetime import datetime
from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo

from . import attachments, browser, followups, manifest, send_guard, sends, usage
from .actions import post
from .browse_steps import Message, OpenChat
from .providers import BrowseStep, PageSnapshot, TypeText

if TYPE_CHECKING:
    from .agent import Run

HOME = "https://web.whatsapp.com/"
# O campo que aparece na aprovação. Traz o nome da conversa, então ela só vale para essa pessoa.
FIELD = "WhatsApp: "
# Nada saiu e pode ser passageiro: tenta mais uma vez.
RETRY = {"loading", "slow", "changed", "unwritten", "elsewhere"}
Ending = tuple[str, str]


def available(run: "Run", page: PageSnapshot) -> bool:
    """Só no navegador da nuvem: o do computador da pessoa ainda não conhece estes passos."""
    return page.url.startswith(HOME) and not browser.on_computer(run.job.bot_id)


def translate(run: "Run", step: BrowseStep, page: PageSnapshot) -> BrowseStep:
    """Escrever no campo da conversa já enviando é a mesma coisa que `message`, com conferência."""
    if not isinstance(step, TypeText) or not step.submit or not available(run, page):
        return step
    element = send_guard.element_of(step, page)
    if element is None or send_guard.searching(step, page) or not send_guard.MESSAGE.search(element.label) \
            or not step.text.strip():
        return step
    return Message(do="message", text=step.text, note=step.note)


def handle(run: "Run", step: BrowseStep, page: PageSnapshot, thought: int) -> Ending | None:
    """None quando a navegação segue; senão, como ela termina."""
    assert isinstance(step, (OpenChat, Message))
    if not available(run, page):
        note(run, "Este passo só funciona com o WhatsApp Web aberto no navegador da nuvem.")
        return None
    outcome = run.act({"do": "open_chat", "to": step.to},
                      f"Abrindo a conversa com {step.to}" if step.to else "Conferindo a conversa aberta")
    if outcome is not None:
        return ("stopped", "") if outcome == "stopped" else None
    result = run.result
    if result.get("status") != "open":
        return stop(run, result, page, thought)
    if isinstance(step, OpenChat):
        return None
    chat, text = str(result["chat"]), step.text
    if [chat, text] in run.sent:
        note(run, f"Este texto já foi enviado para {chat}. Não vai de novo.")
        return None
    field = FIELD + chat
    approved = run.approved_text == {"text": text, "field": field}
    # Um nome parecido não basta para enviar sem perguntar, nem com autonomia ligada.
    if not approved and not (run.autonomous() and run.level() != "ask" and result.get("exact") is True):
        return run.ask_person("permission", page, thought, "Preciso da sua permissão para continuar.",
                              step=f"Enviar para {chat} no WhatsApp", draft=text, field=field)
    return deliver(run, chat, text, thought)


def resume(run: "Run", thought: int) -> Ending | None:
    """A pessoa aprovou: envia exatamente aquele texto para aquela conversa, sem passar pela IA."""
    if (ended := followups.handle(run, thought)) is not None:
        return ended
    approved = run.approved_text
    if not approved or not str(approved.get("field") or "").startswith(FIELD):
        return None
    return deliver(run, approved["field"][len(FIELD):], approved["text"], thought)


def deliver(run: "Run", chat: str, text: str, thought: int) -> Ending | None:
    approved = run.approved_text == {"text": text, "field": FIELD + chat}
    run.approved_text = run.guard.text = run.guard.step = None
    if reason := manifest.take(run.conn, run.job.company_id, manifest.WHATSAPP):
        return "ask", f"Não enviei a mensagem para {chat}. {reason}"
    record = sends.claim(run, chat, text, approved)
    if record is None:
        return "ask", (f"Não enviei a mensagem para {chat}: esta aprovação já foi usada ou não vale mais. "
                       "Se ainda quiser mandar, peça de novo e eu preparo outra para aprovar.")
    page = PageSnapshot(url=HOME, title="WhatsApp", text="", elements=[])
    retried = False
    while True:
        try:
            outcome = run.act({"do": "send_chat", "to": chat, "text": text}, f"Enviando para {chat}")
            result = run.result
        except browser.BrowserUnavailable:
            # Sem resposta não dá para saber se saiu.
            outcome, result = None, {"status": "uncertain", "error": "O navegador parou de responder na hora do envio."}
        if outcome == "paused" and run.wait_while_paused() is None:
            continue
        if outcome is not None:
            sends.finish(run.conn, record, None, "Você parou a tarefa antes do envio.")
            return "stopped", ""
        status = result.get("status")
        if status in RETRY and not retried:
            retried = True
            if status == "elsewhere" and run.act({"do": "navigate", "url": HOME}, "Voltando para o WhatsApp") == "stopped":
                sends.finish(run.conn, record, None, "Você parou a tarefa antes do envio.")
                return "stopped", ""
            continue
        break
    sends.finish(run.conn, record, status, str(result.get("error") or ""))
    if status in {"sent", "pending", "uncertain"}:
        run.sent = [*run.sent, [chat, text]]
    if status in {"sent", "pending"}:
        now = datetime.now(ZoneInfo(usage.TIMEZONE)).strftime("%H:%M")
        told = f"Enviado para {chat} às {now}" + (", ainda sem confirmação de entrega" if status == "pending" else "")
        run.update(steps=[*run.card["steps"][:-1], told])
        run.acted = [*run.acted, told][-15:]
        return None
    if status == "uncertain":
        attach(run, result)
        return "ask", (f"Não consegui confirmar se a mensagem para {chat} saiu. {result['error']} "
                       "Confira a conversa antes de pedir de novo: eu não reenvio sozinho.")
    return stop(run, result, page, thought, f"Não enviei a mensagem para {chat}. ")


def stop(run: "Run", result: dict[str, Any], page: PageSnapshot, thought: int, prefix: str = "") -> Ending | None:
    """Nada foi enviado. Diz por quê e, quando é escolha da pessoa, mostra as opções."""
    status, error = result.get("status"), str(result.get("error") or "O WhatsApp não respondeu.")
    if status == "login":
        return run.ask_person("login", page, thought, "Entre na sua conta pelo navegador para eu continuar.")
    if status == "ambiguous":
        names = [str(name) for name in result.get("names") or []]
        if len(set(names)) == 1:
            return "ask", (f"{prefix}Achei {len(names)} conversas chamadas “{names[0]}” e não escolhi nenhuma. "
                           "Abra a certa no navegador e me peça para escrever na conversa aberta.")
        return "ask", f"{prefix}{error} Qual delas?\n" + "\n".join(f"- {name}" for name in names)
    if status == "not_found":
        return "ask", f"{prefix}{error} Como o nome aparece no WhatsApp?"
    if not prefix and status in RETRY | {"no_chat"} and run.stumbles < 2:
        # Só abriu ou leu: a IA vê o erro nos passos e tenta outro caminho.
        run.stumbles += 1
        return None
    attach(run, result)
    return "ask", f"{prefix}{error}"


def note(run: "Run", text: str) -> None:
    run.update(steps=[*run.card["steps"], text][-20:])


def attach(run: "Run", result: dict[str, Any]) -> None:
    """A captura da tela vai para a conversa da pessoa, e não para a IA."""
    if not result.get("screenshot"):
        return
    job = run.job
    with run.conn.transaction():
        info = attachments.save(run.conn, job.company_id, job.user_id, "whatsapp.jpg", "image/jpeg",
                                base64.b64decode(result["screenshot"]))
        post(run.conn, job.conversation_id, "Como estava a tela do WhatsApp", job.profile.name, "text",
             {"attachments": [info.model_dump(mode="json")]})
