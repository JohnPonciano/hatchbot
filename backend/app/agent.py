"""Modo agente: o bot usa o próprio navegador sozinho, passo a passo, até cumprir o objetivo.

Cada passo é escolhido pela IA a partir do texto da página e dos elementos numerados. O card
`browse` no chat mostra os passos ao vivo; a pessoa pode assumir o controle (pausa) ou parar.
"""

import json
import logging
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, Literal
from urllib.parse import urlsplit
from uuid import UUID

from psycopg.types.json import Jsonb
from pydantic import ValidationError

import re
from decimal import Decimal

from . import access, attachments, autonomy, browser, connections, credits, memory, send_guard, site_blocks, site_logins, usage, whatsapp
from .actions import post
from .autonomy import FINAL_WORDS
from .browse_steps import Message, OpenChat
from .db import Connection
from .providers import (
    AskUser,
    BotProfile,
    BrowseContext,
    BrowseStep,
    Click,
    ClickAt,
    Element,
    Finish,
    GoTo,
    LLMProvider,
    Login,
    Look,
    PageSnapshot,
    Press,
    ProviderError,
    Scroll,
    ToolResult,
    TypeText,
    VisitedPage,
    Wait,
    normalize,
)

from .turns import ChatTurn, TurnCancelled

logger = logging.getLogger(__name__)

# Passos de um trecho da navegação. Quem termina um trecho avançando ganha outro, até o total.
MAX_STEPS = 15
MAX_SEGMENTS = 3
MAX_NOTES = 20
MAX_VISITED_PAGES = 6
PAGE_EVIDENCE_LIMIT = 1800
# Passos seguidos que a IA pode errar antes de desistir e pedir ajuda.
MAX_MISSES = 3
# Mesma ação repetida sem a página mudar: loop, não progresso. Para e entrega o parcial.
MAX_REPEAT = 3
MAX_ACTED = 15
# Teto de tempo de uma sessão de navegação, sem contar a pausa em que a pessoa assume o controle.
DRIVE_BUDGET_SECONDS = 25 * 60
# Quanto tempo o agente espera a pessoa devolver o controle antes de desistir.
PAUSE_LIMIT = 15 * 60
PAUSE_POLL = 1.5


@dataclass(frozen=True)
class AgentJob:
    company_id: UUID
    user_id: UUID
    conversation_id: UUID
    # Dono da conversa (None = chat da ZaiZai); usado para avisar o chat certo.
    conversation_bot_id: UUID | None
    bot_id: UUID
    profile: BotProfile
    goal: str
    start_url: str | None
    card_id: int
    provider_factory: Callable[[], LLMProvider]
    tier: credits.Tier = "equilibrado"
    # Chave própria ou IA local: não desconta créditos, só registra no extrato.
    byok: bool = False
    read_only: bool = False
    capture_page: bool = False
    # Liberado pela pessoa no cartão, só para esta navegação (a autonomia do bot não muda).
    allowed: bool = False
    # Ação sem volta (pagar, apagar) que ela acabou de confirmar. Vale uma vez.
    confirmed: str | None = None
    # Texto que ela aprovou (ou editou) e o campo dele: {"text", "field"}. Vale uma vez.
    approved_text: dict[str, Any] | None = None
    # Passo que ela viu no cartão. Num app de mensagem, a permissão cobre só ele (`send_guard`).
    approved_step: str | None = None


def card_payload(job: AgentJob) -> dict[str, Any]:
    return {
        "bot_id": str(job.bot_id),
        "bot_name": job.profile.name,
        "goal": job.goal,
        "status": "running",
        "step": "Abrindo o navegador…",
        "steps": [],
    }


def host_of(url: str) -> str:
    try:
        return urlsplit(url).hostname or url
    except ValueError:
        return url


SEND_WORDS = re.compile(
    r"\b(enviar|envie|send|publicar|postar|post|compartilhar|share|responder)\b", re.IGNORECASE
)
# Teclas de navegação inofensivas; Enter/submit continuam exigindo confirmação.
NAV_KEYS = {
    "Escape", "Tab", "ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight",
    "PageUp", "PageDown", "Home", "End",
}
# Ações irreversíveis/externas: mesmo num elemento "de leitura", exigem a pessoa.
DANGER_WORDS = re.compile(
    r"\b(comprar|buy|pagar|pay|checkout|excluir|apagar|deletar|delete|remover|remove|"
    r"confirmar|confirm|assinar|subscribe|curtir|like|seguir|follow|arquivar|archive|"
    r"sair|logout|denunciar|report|bloquear|block)\b", re.IGNORECASE
)
# Papéis que são inequivocamente navegação/leitura (listas, abas, linhas): clicar abre, não age.
NAV_ROLES = {"listitem", "option", "tab", "treeitem", "menuitem", "row", "gridcell", "link", "article"}
# Contêineres sem semântica de controle: clicar só revela/navega.
READ_TAGS = {"div", "li", "span", "section", "article", "p", "td", "tr", "ul", "ol"}
# Semântica de controle de ação: botão/submit exige confirmação mesmo com rótulo "inofensivo".
ACTION_KINDS = {"button", "submit"}


def reads(step: "Click", page: PageSnapshot) -> bool:
    """Clique que só navega/lê, sem efeito colateral: link, papel de navegação ou contêiner puro.

    Botões, submits e controles não classificados (ex.: "Aceitar termos", "Salvar", "Submit")
    NÃO são leitura: exigem confirmação da pessoa mesmo que o rótulo não esteja na blacklist.
    Campos de formulário e rótulos de envio/destruição idem.
    """
    element = next((e for e in page.elements if e.index == step.index), None)
    if element is None:
        return False
    if element.tag in {"input", "textarea", "select"}:
        return False
    if SEND_WORDS.search(element.label) or DANGER_WORDS.search(element.label):
        return False
    role = element.kind or ""
    if role in ACTION_KINDS:
        return False
    if element.tag == "a" or role in NAV_ROLES:
        return True
    return element.tag in READ_TAGS


def sends(step: BrowseStep, page: PageSnapshot) -> bool:
    """Passo que enviaria uma mensagem: Enter, submit ou clique num botão de enviar."""
    if isinstance(step, TypeText):
        return step.submit
    if isinstance(step, Press):
        return step.key.split("+")[-1] in {"Enter", "NumpadEnter"}
    if isinstance(step, Click):
        label = next((e.label for e in page.elements if e.index == step.index), "")
        return bool(SEND_WORDS.search(label))
    return False


def requires_handoff(step: BrowseStep, page: PageSnapshot, autonomy: bool) -> bool:
    """Ação externa sem permissão explícita fica com a pessoa."""
    if autonomy:
        return False
    return (isinstance(step, TypeText) or sends(step, page)
            or isinstance(step, Press) and step.key.split("+")[-1] not in NAV_KEYS
            or isinstance(step, Click) and not reads(step, page)
            # Clique por coordenada não tem rótulo conferível: só com autonomia explícita.
            or isinstance(step, ClickAt))


# Itens de lista mostram texto de outras pessoas ("Maria: posso pagar amanhã?"): só contam quando o
# próprio item é a ação ("Apagar conversa").
CONTENT_ROLES = {"listitem", "option", "row", "gridcell", "article"}


def final_label(element: Element) -> bool:
    found = FINAL_WORDS.search(element.label)
    return bool(found) and (element.kind not in CONTENT_ROLES or found.start() == 0)


def irreversible(step: BrowseStep, page: PageSnapshot) -> str | None:
    """Identifica a ação de pagar ou apagar, para a pessoa confirmar justamente ela."""
    host = host_of(page.url)
    if isinstance(step, Click):
        element = next((e for e in page.elements if e.index == step.index), None)
        return f"{host}: {element.label[:120]}" if element is not None and final_label(element) else None
    # Coordenada e Enter, em tecla ou no fim de um texto, não dizem o que acionam: valem os botões
    # que estão na tela.
    blind = (isinstance(step, ClickAt) or isinstance(step, Press) and step.key not in NAV_KEYS
             or isinstance(step, TypeText) and step.submit)
    label = next((e.label for e in page.elements if blind and final_label(e)), None)
    return f"{host}: tela com {label[:120]}" if label is not None else None


SCREENSHOT_WORDS = r"prints?|screenshots?|capturas? d[ae] tela"
SCREENSHOT_REQUEST = re.compile(
    rf"\b(?:tir[ae]r?|fac[ao]|faz(?:er)?|ger[ae]r?|mand[ae]r?|envi[ae]r?|anex[ae]r?|salv[ae]r?|"
    rf"quero|take|send|attach) (?:um |uma |o |a |the )?(?:{SCREENSHOT_WORDS})\b"
    r"|\b(?:captur[ae]r?|capture) (?:a |the )?(?:tela inteira|pagina inteira|full page)\b"
)
NO_SCREENSHOT = re.compile(
    rf"\b(?:sem|nao (?:tire|tira|mande|envie|quero)) (?:um |uma |o |a )?(?:{SCREENSHOT_WORDS})\b",
)


def wants_screenshot(message: str) -> bool:
    text = normalize(message)
    return bool(SCREENSHOT_REQUEST.search(text) and not NO_SCREENSHOT.search(text))


def describe(step: BrowseStep, page: PageSnapshot) -> str:
    labels = {element.index: element.label for element in page.elements}
    if isinstance(step, GoTo):
        return f"Abrindo {host_of(step.url)}"
    if isinstance(step, Click):
        label = labels.get(step.index) or f"elemento {step.index}"
        return f"Clicando em “{label[:60]}”"
    if isinstance(step, ClickAt):
        return f"Clicando na tela ({step.x:.0%}, {step.y:.0%})"
    if isinstance(step, Look):
        return "Olhando a tela…"
    if isinstance(step, Login):
        return f"Entrando na conta em {host_of(page.url)}"
    if isinstance(step, TypeText):
        text = step.text if len(step.text) <= 40 else step.text[:40] + "…"
        return f"Escrevendo “{text}”" + (" e enviando" if step.submit else "")
    if isinstance(step, Scroll):
        return "Rolando a página" + (" para cima" if step.direction == "up" else "")
    if isinstance(step, Press):
        return f"Apertando {step.key}"
    return "Esperando a página carregar"


def field_of(step: TypeText, page: PageSnapshot) -> str | None:
    """Nome do campo em que o bot escreve: separa a mensagem da busca de contatos."""
    return next((element.label for element in page.elements if element.index == step.index), None)


ACCOUNT_WORDS = re.compile(r"\b(login|logar|senha|conta|entrar|entre|acesso|usuario|credenciais)\b")


def needs_login(step: BrowseStep, page: PageSnapshot) -> bool:
    """O bot quer entrar numa conta, mesmo quando a IA tenta escrever a senha ou pergunta por ela."""
    secret = {element.index for element in page.elements if element.kind == "password"}
    return (isinstance(step, Login) or isinstance(step, TypeText) and step.index in secret
            or isinstance(step, AskUser) and bool(secret) and bool(ACCOUNT_WORDS.search(normalize(step.question))))


def collected_excerpt(reason: str, url: str, excerpt: str, notes: Sequence[str] = ()) -> str:
    """As anotações vêm antes: são o que o bot achou, de todas as páginas, e não só da última."""
    noted = "Anotações do que encontrei\n\n" + "\n".join(f"- {note}" for note in notes) if notes else ""
    room = max(800, 3300 - len(noted))
    pages = f"Trechos coletados em {url}\n\n{excerpt[:room]}"
    return "\n\n".join(part for part in (f"{reason} A coleta está parcial.", noted[:2400], pages) if part)


class Run:
    def __init__(self, job: AgentJob, conn: Connection, *, chat_turn: ChatTurn | None = None) -> None:
        self.job = job
        self.conn = conn
        self.chat_turn = chat_turn
        self.run_id: int | None = None
        self.card = card_payload(job)
        self.started = False
        self.checkpoint: dict[str, Any] = {}
        self.visited: dict[str, VisitedPage] = {}
        self.notes: list[str] = []
        # O que mudou fora daqui, para contar à pessoa no nível "Faz e me avisa".
        self.acted: list[str] = []
        self.meter = credits.Meter(conn, job.company_id, job.user_id, job.byok)
        self.calls: list[usage.UsageEvent] = []
        self.spent = Decimal(0)
        self.confirmed = job.confirmed
        self.approved_text = job.approved_text
        self.guard = send_guard.Guard(job.approved_text, job.approved_step)
        self.failed = False
        # Resposta do último passo, mensagens [conversa, texto] que já saíram e tropeços no WhatsApp.
        self.result: dict[str, Any] = {}
        self.sent: list[list[str]] = []
        self.stumbles = 0
        # Pedido à pessoa que encerra este trecho, com o ponto de retomada.
        self.request: dict[str, Any] | None = None
        self.waiting: dict[str, Any] = {}
        self.app_state: str | None = None
        # Sites em que o login guardado já foi usado agora: se pedir de novo, não serviu.
        self.logged: set[str] = set()

    def note_connection(self, page: PageSnapshot) -> None:
        """O bot está vendo o app: é a prova mais fresca de que a conta segue ligada ou caiu."""
        if page.app_state not in {"logged_in", "login_required"} or page.app_state == self.app_state:
            return
        self.app_state = page.app_state
        app = next((item.id for item in browser.APPS if host_of(page.url).endswith(item.domain)), None)
        if app is not None:
            with self.conn.transaction():
                connections.record(self.conn, self.job.bot_id, app, told=True,
                                   status="connected" if page.app_state == "logged_in" else "needs_login")

    def load_checkpoint(self) -> None:
        """Leitura interrompida ou navegação que esperou a pessoa num cartão. Uma tarefa que age e
        caiu no meio não chega aqui: ela é encerrada para não repetir um envio."""
        with self.conn.transaction():
            row = self.conn.execute(
                "SELECT payload->'browse_checkpoint' AS checkpoint FROM agent_jobs WHERE id = %s AND state = 'running'",
                (self.run_id,),
            ).fetchone()
        if row is not None and row["checkpoint"]:
            self.checkpoint = row["checkpoint"]
            self.visited = {item["url"]: VisitedPage.model_validate(item) for item in self.checkpoint["pages"]}
            self.notes = list(self.checkpoint.get("notes") or [])
            self.acted = list(self.checkpoint.get("acted") or [])
            self.sent = list(self.checkpoint.get("sent") or [])
            self.spent = Decimal(self.checkpoint["spent"])
            self.card["steps"] = list(self.checkpoint.get("steps") or [])
            if self.approved_text:
                self.notes.append(f"Texto aprovado pela pessoa, para usar sem mudar nada: {self.approved_text['text']}")

    def snapshot(self, thought: int) -> dict[str, Any]:
        return {
            "pages": [page.model_dump() for page in self.visited.values()],
            "thought": thought, "spent": str(self.spent), "notes": self.notes, "acted": self.acted,
            "sent": self.sent,
        }

    def ask_person(self, need: str, page: PageSnapshot, thought: int, text: str, **request: Any) -> tuple[str, str]:
        """Para e pede no chat o que falta. A resposta retoma daqui, com o que já foi feito."""
        if self.job.read_only:
            return "ask", text
        self.request = {"need": need, "site": host_of(page.url), "single": send_guard.messaging(page.url), **request}
        self.waiting = {**self.snapshot(thought), "steps": self.card["steps"], "url": page.url}
        return "ask", text

    def save_checkpoint(self, thought: int) -> None:
        if not self.job.read_only:
            return
        checkpoint = self.snapshot(thought)
        with self.conn.transaction():
            if self.chat_turn is not None:
                self.chat_turn.ensure(self.conn, lock=True)
            self.conn.execute(
                """UPDATE agent_jobs SET payload = coalesce(payload, '{}'::jsonb) || %s
                   WHERE id = %s AND state = 'running'""",
                (Jsonb({"browse_checkpoint": checkpoint}), self.run_id),
            )

    def update(self, **changes: Any) -> None:
        self.card.update(changes)
        with self.conn.transaction():
            if self.chat_turn is not None:
                self.chat_turn.ensure(self.conn, lock=True)
            self.conn.execute(
                "UPDATE messages SET payload = %s WHERE id = %s",
                (Jsonb(self.card), self.job.card_id),
            )
            self.conn.execute(
                "SELECT pg_notify('dot_events', %s)",
                (
                    json.dumps(
                        {
                            "type": "message",
                            "user_id": str(self.job.user_id),
                            "bot_id": str(self.job.conversation_bot_id)
                            if self.job.conversation_bot_id
                            else None,
                            "kind": "browse",
                        }
                    ),
                ),
            )

    def wait_while_paused(self) -> str | None:
        """None quando o bot pode seguir; 'stopped' quando a pessoa parou ou sumiu."""
        paused_since: float | None = None
        while True:
            if self.chat_turn is not None:
                self.chat_turn.ensure(self.conn)
            state = browser.agent_state(self.job.bot_id)
            if state.get("gone") or state.get("run_id", self.run_id) != self.run_id:
                self.started = False
                return "stopped"
            if state.get("stopped"):
                return "stopped"
            if not state.get("paused"):
                if paused_since is not None:
                    self.update(status="running", step="Voltando ao trabalho…")
                return None
            if paused_since is None:
                paused_since = time.monotonic()
                self.update(status="paused", step="Você assumiu o controle")
            elif time.monotonic() - paused_since > PAUSE_LIMIT:
                return "stopped"
            time.sleep(PAUSE_POLL)

    def autonomous(self) -> bool:
        """Revogação vale antes de cada ação, inclusive em tarefas já enfileiradas."""
        if self.job.read_only:
            return False
        if self.job.allowed:
            return True
        return self.level() != "ask"

    def permitted(self, step: BrowseStep, page: PageSnapshot) -> bool:
        """Num app de mensagem, o cartão libera só o texto ou o passo que a pessoa viu."""
        if not self.autonomous():
            return False
        return (not send_guard.messaging(page.url) or self.level() != "ask"
                or self.guard.allows(step, page, describe(step, page)))

    def level(self) -> autonomy.Level:
        return autonomy.level(self.conn, self.job.company_id, self.job.user_id, self.job.bot_id)

    def act(self, step: dict[str, Any], label: str) -> str | None:
        """Executa um passo; devolve 'stopped', 'paused' ou None."""
        self.update(step=label)
        # Não segure a trava da conversa durante a chamada ao navegador: a pessoa
        # precisa conseguir parar ou assumir o controle enquanto ela está em curso.
        self.conn.commit()
        result = self.result = browser.agent_act(self.job.bot_id, step, label)
        if result.get("stopped") or result.get("gone"):
            return "stopped"
        if result.get("paused"):
            return "paused"
        error = result.get("error")
        self.failed = bool(error)
        steps = [*self.card["steps"], label + (f" ({error})" if error else "")]
        self.update(steps=steps[-20:])
        return None

    def login(self, page: PageSnapshot, thought: int) -> tuple[str, str] | None:
        """Digita o login guardado deste site, ou pede num cartão. None quando a navegação segue."""
        job, host = self.job, host_of(page.url)
        # No computador da pessoa, quem entra é ela: a senha não sai do servidor para lá.
        site = None if browser.on_computer(job.bot_id) else site_logins.site_of(page.url)
        with self.conn.transaction():
            saved = site_logins.find(self.conn, job.company_id, job.user_id, job.bot_id, site) if site else None
        if saved and host not in self.logged and not job.read_only:
            label = f"Entrando na conta em {host}"
            outcome = self.act({"do": "login", "site": site, "username": saved[0], "password": saved[1]}, label)
            # Uma tentativa por tarefa: se não deu, o próximo pedido vai para a pessoa.
            self.logged.add(host)
            if outcome is None:
                self.acted = [*self.acted, label][-MAX_ACTED:]
            return ("stopped", "") if outcome == "stopped" else None
        return self.ask_person("login", page, thought, f"Entre na sua conta em {host} para eu continuar.",
                               form=site is not None, retry=saved is not None)

    def collected(self, reason: str, *, url: str | None = None) -> tuple[str, str] | None:
        """O parcial com o que já foi lido, ou None quando nenhuma página trouxe texto."""
        page = self.visited.get(url) if url else next(
            (item for item in reversed(self.visited.values()) if item.text), None)
        if page is None or not page.text:
            return None
        return "partial", collected_excerpt(reason, page.url, page.text, self.notes)

    def drive(self) -> tuple[str, str]:
        job = self.job
        if self.chat_turn is not None:
            self.chat_turn.ensure(self.conn)
        opening = not self.started
        if opening:
            from .enterprise import company_limits

            with self.conn.transaction():
                machines = company_limits(self.conn, job.company_id)["machines"]
                running = self.conn.execute(
                    """SELECT count(*) AS n FROM agent_jobs j
                       JOIN conversations c ON c.id = j.conversation_id
                       WHERE c.company_id = %s AND j.kind = 'browse'
                         AND j.state = 'running' AND j.id <> %s""",
                    (job.company_id, self.run_id),
                ).fetchone()["n"]
            if running >= machines:
                return "limit", (
                    f"Todas as {machines} máquinas (navegadores) do plano estão ocupadas agora. "
                    "Tente de novo em instantes ou peça máquinas extras ao administrador."
                )
            browser.agent_start(job.bot_id, job.profile.name, job.goal, self.run_id)
            self.started = True
        elif self.wait_while_paused() == "stopped":
            return "stopped", ""
        provider = job.provider_factory()
        with self.conn.transaction():
            card = memory.company_text(self.conn, job.company_id, job.user_id)
        if opening and job.start_url and self.act(
            {"do": "navigate", "url": job.start_url}, f"Abrindo {host_of(job.start_url)}"
        ) == "stopped":
            return "stopped", ""
        resume_url = self.checkpoint.get("url")
        if opening and resume_url and not str(
                browser.agent_snapshot(job.bot_id).get("url") or "").startswith(("https://", "http://")):
            # O navegador dormiu enquanto a pessoa decidia. Se a página ainda está aberta, não
            # recarrega: o que já foi preenchido nela continua lá.
            if self.act({"do": "navigate", "url": resume_url}, f"Voltando para {host_of(resume_url)}") == "stopped":
                return "stopped", ""
        thought = self.checkpoint.get("thought", 0)
        if (ended := whatsapp.resume(self, thought)) is not None:
            return ended
        misses = 0
        last_scroll = None
        blocked_scroll = None
        drive_started = time.monotonic()
        budget = MAX_STEPS * min(MAX_SEGMENTS, thought // max(1, MAX_STEPS) + 1)
        # Avanço do trecho atual: páginas novas e anotações novas, sem contar a página de partida.
        seen: set[str] = set(self.visited)
        advanced = False
        last_signature: str | None = None
        repeats = 0
        waits_used = 0
        while True:
            if thought >= budget:
                if not advanced or budget >= MAX_STEPS * MAX_SEGMENTS:
                    break
                budget += MAX_STEPS
                advanced = False
            checked = time.monotonic()
            if self.wait_while_paused() == "stopped":
                return "stopped", ""
            drive_started += time.monotonic() - checked
            if time.monotonic() - drive_started > DRIVE_BUDGET_SECONDS:
                return self.collected("Usei o tempo máximo desta leitura.") or ("limit", (
                    "Usei o tempo máximo desta leitura e parei. Abra o navegador para ver "
                    "onde parei ou me peça para continuar."
                ))
            raw = browser.agent_snapshot(job.bot_id)
            if raw.get("gone"):
                return "stopped", ""
            page = PageSnapshot.model_validate(raw)
            self.note_connection(page)
            host = host_of(page.url)
            if site_blocks.refused(page) and host in f"{job.start_url or ''} {job.goal}".lower():
                # O site pedido recusou o navegador: insistir só gasta créditos.
                return "limit", site_blocks.explain(host, on_computer=browser.on_computer(job.bot_id))
            prior_pages = list(self.visited.values())
            if page.url.startswith(("https://", "http://")):
                advanced = advanced or bool(seen) and page.url not in seen
                seen.add(page.url)
                previous = self.visited.pop(page.url, None)
                existing = previous.text if previous else ""
                current = page.viewport_text or page.text
                excerpt = "\n".join(dict.fromkeys(line for line in (existing + "\n" + current).splitlines() if line.strip()))
                if len(excerpt) > PAGE_EVIDENCE_LIMIT:
                    half = PAGE_EVIDENCE_LIMIT // 2 - 2
                    excerpt = f"{excerpt[:half]}\n…\n{excerpt[-half:]}"
                self.visited[page.url] = VisitedPage(url=page.url, title=page.title, text=excerpt)
                if len(self.visited) > MAX_VISITED_PAGES:
                    del self.visited[next(iter(self.visited))]
            unavailable: list[Literal["up", "down"]] = []
            # A mudança de texto conta como progresso para páginas com carregamento dinâmico.
            scroll_position = (page.url, page.scroll_y, page.scroll_max_y, page.viewport_text, page.text)
            measured = page.scroll_y is not None and page.scroll_max_y is not None
            if page.scroll_y is not None and page.scroll_max_y is not None:
                if page.scroll_y <= 1:
                    unavailable.append("up")
                if page.scroll_y >= page.scroll_max_y - 1:
                    unavailable.append("down")
            if measured and last_scroll is not None:
                previous_direction, previous_position = last_scroll
                if scroll_position == previous_position and previous_direction not in unavailable:
                    unavailable.append(previous_direction)
            cap = self.meter.snapshot().agent_task_cap
            free = self.autonomous()
            remaining = None if job.byok else Decimal(cap) - self.spent
            cap_message = (
                f"Cheguei no teto de {cap} créditos desta tarefa e parei para não gastar "
                "demais. Abra o navegador para ver onde parei ou me peça para continuar."
            )
            if remaining is not None and remaining <= 0:
                return self.notes and self.collected(cap_message) or ("limit", cap_message)
            self.update(step="Pensando no próximo passo…")
            # snapshot/autonomous abriram transação implícita; update seria apenas um
            # savepoint e manteria a conversa travada enquanto a IA responde.
            self.conn.commit()
            try:
                with self.meter.reserve(job.tier, maximum=remaining) as plan:
                    if plan.econ:
                        return "limit", (
                            f"Parei de usar o navegador: {plan.reason}. O modo agente volta quando o "
                            "limite renovar ou quando um admin comprar créditos extras em Uso."
                        )
                    mark = len(self.calls)
                    try:
                        step = provider.browse_step(
                            BrowseContext(
                                goal=job.goal,
                                bot=job.profile,
                                page=page,
                                done_steps=self.card["steps"][-12:],
                                step=thought,
                                max_steps=budget,
                                visited_pages=prior_pages,
                                notes=self.notes,
                                unavailable_scroll=unavailable,
                                capture_page=job.capture_page,
                                external_autonomy=free,
                                messenger=whatsapp.available(self, page),
                                company=card,
                            )
                        )
                        misses = 0
                        if step.note and step.note not in self.notes:
                            self.notes = [*self.notes, step.note][-MAX_NOTES:]
                            advanced = True
                    except ProviderError as exc:
                        # Um passo quebrado (ou a API engasgou) não derruba a tarefa: tenta de novo.
                        misses += 1
                        if misses >= MAX_MISSES:
                            raise
                        if "429" in str(exc):
                            # Limite de requisições: espera a janela renovar antes de repetir.
                            time.sleep(min(20, 5 * misses))
                        logger.warning("Passo do modo agente falhou (%s/%s): %s", misses, MAX_MISSES, exc)
                        step = None
                    thought += 1
                    spent = credits.credits_for(job.tier, self.calls[mark:], credits.TYPICAL_STEP)
                    self.spent += self.meter.charge(plan, spent, job.bot_id, "agent")
                    self.save_checkpoint(thought)
            except credits.LimitReached as exc:
                return "limit", str(exc)
            if step is None:
                self.update(step="Relendo a página…")
                continue
            if isinstance(step, Finish):
                return "done", step.summary
            if needs_login(step, page) and page.app_state != "login_required":
                if (asked := self.login(page, thought)) is not None:
                    return asked
                continue
            if isinstance(step, AskUser):
                return "ask", step.question
            if page.app_state == "login_required" and isinstance(
                    step, (TypeText, Click, Press, Login, OpenChat, Message)):
                return self.ask_person("login", page, thought, "Entre na sua conta pelo navegador para eu continuar.")
            if job.read_only and not isinstance(step, (Scroll, Wait, Look)):
                return "ask", "Esta leitura precisa de interação. Abra o navegador para continuar."
            step = whatsapp.translate(self, step, page)
            # O banco, não o modelo, decide. Releia para captar revogação durante o passo.
            external = requires_handoff(step, page, False) and not send_guard.searching(step, page)
            if self.approved_text and isinstance(step, TypeText) and field_of(step, page) == self.approved_text["field"]:
                step = step.model_copy(update={"text": self.approved_text["text"]})
                self.approved_text = None
            risky = irreversible(step, page)
            # Numa tarefa já liberada, a confirmação de pagar ou apagar basta: não são dois cartões.
            asks_anyway = risky is not None and risky != self.confirmed
            if external and not (self.autonomous() if asks_anyway else self.permitted(step, page)):
                return self.ask_person("permission", page, thought, "Preciso da sua permissão para continuar.",
                                       step=describe(step, page), draft=getattr(step, "text", None),
                                       field=field_of(step, page) if isinstance(step, TypeText) else None)
            # Pagar e apagar pedem confirmação em qualquer nível de autonomia.
            if risky is not None and risky != self.confirmed:
                return self.ask_person("confirm", page, thought, "Preciso que você confirme esta ação.",
                                       step=describe(step, page), confirm=risky,
                                       draft=getattr(step, "text", None),
                                       field=field_of(step, page) if isinstance(step, TypeText) else None)
            if risky is not None:
                self.confirmed = None
            if isinstance(step, Scroll) and step.direction in unavailable:
                blocked = (step.direction, *scroll_position[:3])
                if blocked_scroll == blocked:
                    return self.collected("A rolagem parou de avançar.", url=page.url) or (
                        "limit", "A rolagem não avançou e não consegui ler o conteúdo da página.")
                blocked_scroll = blocked
                self.update(step="A rolagem não avançou. Revendo o que encontrei…")
                continue
            blocked_scroll = None
            last_scroll = (step.direction, scroll_position) if isinstance(step, Scroll) else None
            # Repetição conta pela ação em si, sem o texto da página: app lento muda o texto a
            # cada snapshot e mascarava o loop de cliques (visto ao vivo no WhatsApp).
            signature = json.dumps(step.model_dump(exclude={"note"}), sort_keys=True, default=str)
            if signature == last_signature:
                repeats += 1
            else:
                repeats = 0
                waits_used = 0
                last_signature = signature
            if repeats >= MAX_REPEAT - 1 and not isinstance(step, Scroll):
                if waits_used == 0:
                    # Página ainda assentando (SPA abrindo conversa): espera e reavalia, sem desistir.
                    waits_used += 1
                    repeats = 0
                    if self.act({"do": "wait"}, "Aguardando a página estabilizar") == "stopped":
                        return "stopped", ""
                    continue
                self.update(step="Notei tentativas repetidas sem progresso. Encerrando…")
                return self.collected("A mesma ação se repetiu sem a página mudar.", url=page.url) or ("limit", (
                    "A mesma ação se repetiu sem a página mudar e parei para não ficar em "
                    "loop. Abra o navegador para ver onde parei ou me peça para continuar."
                ))
            if isinstance(step, (OpenChat, Message)):
                if (ended := whatsapp.handle(self, step, page, thought)) is not None:
                    return ended
                continue
            action = step.model_dump(exclude={"note"})
            if isinstance(step, TypeText) and send_guard.messaging(page.url):
                # Um rascunho esquecido no campo iria junto com o texto aprovado.
                action["replace"] = True
            outcome = self.act(action, describe(step, page))
            if outcome is None:
                self.guard.done(step, external, not self.failed)
            if outcome == "stopped":
                return "stopped", ""
            if external and risky is None and outcome is None:
                self.acted = [*self.acted, f"{describe(step, page)} em {host_of(page.url)}"][-MAX_ACTED:]
            if not job.byok and self.spent >= cap:
                return self.notes and self.collected(cap_message) or ("limit", cap_message)
        if self.visited and (job.capture_page or any(item.text for item in self.visited.values())):
            # O PNG da página inteira independe da posição. Entregue-o mesmo se a leitura
            # de todas as seções não coube no orçamento de passos da navegação.
            latest = next((item for item in reversed(self.visited.values()) if item.text), None)
            latest = latest or next(reversed(self.visited.values()))
            return "partial", collected_excerpt(
                "Cheguei ao limite de leitura.", latest.url, latest.text, self.notes)
        return "limit", (
            f"Usei {thought} passos e ainda não terminei. Abra o navegador para ver onde parei "
            "ou me peça para continuar."
        )

    def run(self, job_id: int, *, resume: bool = False, reattach: bool = False) -> ToolResult | None:
        job = self.job
        self.run_id = job_id
        self.started = reattach
        status, text = "error", ""
        image = None
        with usage.recording() as calls:
            self.calls = calls
            try:
                self.load_checkpoint()
                status, text = self.drive()
                if status in {"done", "partial"} and job.capture_page:
                    self.update(step="Capturando a página inteira…")
                    try:
                        image = browser.agent_screenshot(job.bot_id)
                    except browser.BrowserUnavailable as exc:
                        status = "partial"
                        text += f"\n\n{exc}"
            except TurnCancelled:
                return None
            except (ProviderError, browser.BrowserUnavailable) as exc:
                status, text = "error", str(exc)
            except ValidationError:
                logger.exception("Página ilegível para o modo agente")
                status, text = "error", "Não consegui ler essa página."
            except Exception:
                logger.exception("Falha no modo agente")
                status, text = "error", "Algo deu errado enquanto eu usava o navegador."
            finally:
                # Se outro trabalho já usava o navegador, ele continua; só encerra o próprio.
                if self.started:
                    browser.agent_finish(job.bot_id)
            if status == "stopped":
                text = "Parei de usar o navegador, como você pediu."
            with self.conn.transaction():
                self.update(status=status, step=None)
                usage.save(self.conn, job.company_id, job.user_id, job.conversation_bot_id, calls)
                if image is not None:
                    info = attachments.save(
                        self.conn, job.company_id, job.user_id, "captura-pagina-inteira.png", "image/png", image,
                    )
                    post(self.conn, job.conversation_id, "Captura da página inteira", job.profile.name, "text",
                         {"attachments": [info.model_dump(mode="json")]})
                    text += "\n\nA captura da página inteira foi anexada ao chat."
                if self.acted and status != "ask" and self.level() == "notify":
                    post(self.conn, job.conversation_id, "Fiz sem perguntar:\n" + "\n".join(
                        f"- {item}" for item in self.acted), job.profile.name)
                if resume and status in {"done", "partial"}:
                    if status == "partial":
                        text = f"Coleta parcial. Use somente os trechos confirmados.\n\n{text}"
                    result = ToolResult(
                        server="ZaiZai", tool="browse", result=text,
                        arguments={"goal": job.goal, "url": job.start_url, "screenshot": image is not None,
                                   "partial": status == "partial"},
                        sources=list(self.visited),
                    )
                    self.conn.execute(
                        "UPDATE agent_jobs SET payload = payload || %s WHERE id = %s",
                        (Jsonb({"result": result.model_dump(mode="json")}), job_id),
                    )
                    return result
                if status == "ask" and self.request is not None:
                    access.ask_browser(self.conn, job.conversation_id, job.bot_id, job.profile.name, job.goal,
                                       job_id, self.request, self.waiting)
                else:
                    post(self.conn, job.conversation_id, text, job.profile.name)
                self.conn.execute("UPDATE agent_jobs SET state = 'finished', payload = NULL WHERE id = %s", (job_id,))
        return None
