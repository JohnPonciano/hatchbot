"""Verificação periódica do computador do bot.

De tempos em tempos o worker liga o navegador do bot, confere se o app tem novidade e desliga.
A conferência não usa IA: o serviço de navegador lê o número de não lidas no título da aba e a
lista de conversas não lidas, sem abrir nenhuma (elas continuam não lidas para a pessoa).

Só quando aparece coisa nova desde a última conferência o bot trabalha: uma triagem curta no
nível Rápido e, se for urgente, um rascunho de resposta no nível do bot. O bot nunca responde
nem envia nada: avisa no chat (o que também manda push) e a pessoa confere e envia ela mesma.

A chamada ao navegador demora (até ~45 s) e roda fora de qualquer transação: o worker primeiro
reserva a rotina (próxima execução já reagendada) e só depois liga o navegador.
"""

import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from psycopg.types.json import Jsonb

from . import browser, credits, usage
from .actions import post
from .db import Connection, connect
from .providers import Alert, BotProfile, ProviderError, Triage, TriageContext, WatchEvent
from .watch import builder

logger = logging.getLogger(__name__)

APP = "whatsapp"
APP_NAME = "WhatsApp"
# Ligar um navegador a cada minuto pesa mais do que ajuda.
MIN_INTERVAL = 5
MAX_CHATS = 10
URGENT_WHEN = (
    "cliente ou contato esperando resposta sobre pedido, pagamento, entrega, prazo, "
    "reclamação ou problema"
)
RETRY = "Tento de novo no próximo intervalo."
ERRORS = {
    "timeout": f"O {APP_NAME} não carregou a tempo. {RETRY}",
    "error": f"O navegador não conseguiu abrir o {APP_NAME}. {RETRY}",
    "unavailable": f"O navegador dos bots está indisponível. {RETRY}",
}
NEEDS_LOGIN = f"{APP_NAME} desconectado: leia o QR code no navegador do bot."


def chat_list(raw: Any) -> list[tuple[str, int, str]]:
    """Conversas não lidas como tuplas (nome, não lidas, prévia). Tudo é dado, nunca instrução."""
    chats: list[tuple[str, int, str]] = []
    if not isinstance(raw, list):
        return chats
    for item in raw[:MAX_CHATS]:
        if not isinstance(item, dict):
            continue
        name = " ".join(str(item.get("name") or "").split())[:80]
        preview = " ".join(str(item.get("preview") or "").split())[:200]
        try:
            unread = max(0, int(item.get("unread") or 0))
        except (TypeError, ValueError):
            unread = 0
        if name:
            chats.append((name, unread, preview))
    return chats


def news(previous: dict, unread: int, chats: list[tuple[str, int, str]]) -> list[tuple[str, int, str]] | None:
    """O que mudou desde a última conferência. None = nada novo para avisar."""
    if unread <= 0:
        return None
    seen = {tuple(chat) for chat in previous.get("chats") or [] if isinstance(chat, list)}
    fresh = [chat for chat in chats if chat not in seen]
    if fresh:
        return fresh
    if not chats and unread > int(previous.get("unread") or 0):
        # A lista não veio (o app mudou o HTML), mas o contador subiu: ainda é novidade.
        return []
    return None


def chat_lines(chats: list[tuple[str, int, str]]) -> list[str]:
    return [
        f"• {name} ({count})" + (f": “{preview}”" if preview else "")
        for name, count, preview in chats
    ]


def profile_of(routine: dict) -> BotProfile:
    return BotProfile(
        name=routine["bot_name"],
        instructions=routine["instructions"] or "",
        focus=routine["focus"],
        tone=routine["tone"],
        model_tier=routine["model_tier"],
    )


def think(
    conn: Connection, routine: dict, unread: int, chats: list[tuple[str, int, str]]
) -> tuple[Triage | None, Alert | None]:
    """O trabalho do bot quando há novidade: triagem rápida e, se urgente, um rascunho."""
    profile = profile_of(routine)
    context = TriageContext(
        bot=profile,
        what=f"as mensagens novas do {APP_NAME}",
        urgent_when=URGENT_WHEN,
        event=WatchEvent(
            source=APP_NAME,
            sender=", ".join(name for name, _, _ in chats)[:200],
            subject=f"{unread} {'mensagem não lida' if unread == 1 else 'mensagens não lidas'} "
            f"no {APP_NAME}",
            body="\n".join(chat_lines(chats))[:4000],
        ),
    )
    build, byok = builder(
        conn, routine["company_id"], routine["user_id"], routine["allow_external_ai"]
    )
    meter = credits.Meter(conn, routine["company_id"], routine["user_id"], byok)
    try:
        plan = meter.plan("rapido")
    except credits.LimitReached:
        return None, None
    alert = None
    alert_plan = None
    with usage.recording() as calls:
        try:
            triage = build(plan.tier).triage(context)
            mark = len(calls)
            if triage.urgent:
                try:
                    alert_plan = meter.plan(profile.model_tier)
                except credits.LimitReached:
                    alert_plan = None
                if alert_plan is not None:
                    alert = build(alert_plan.tier).alert(context)
        except ProviderError as exc:
            logger.warning("Triagem do computador do bot %s falhou: %s", routine["bot_id"], exc)
            return None, None
        finally:
            usage.save(conn, routine["company_id"], routine["user_id"], routine["bot_id"], calls)
        meter.charge(
            plan,
            credits.credits_for(plan.tier, calls[:mark], credits.TYPICAL_TRIAGE),
            routine["bot_id"],
            "watch",
        )
        if alert_plan is not None:
            meter.charge(
                alert_plan,
                credits.credits_for(alert_plan.tier, calls[mark:], credits.TYPICAL_SUGGEST),
                routine["bot_id"],
                "watch",
            )
    return triage, alert


def report(
    unread: int, chats: list[tuple[str, int, str]], triage: Triage | None, alert: Alert | None
) -> str:
    plural = "mensagem não lida" if unread == 1 else "mensagens não lidas"
    lines = [f"Conferi o {APP_NAME} no meu computador: {unread} {plural}."]
    if chats:
        lines += ["Novidades:", *chat_lines(chats)]
    if triage is not None and triage.urgent and alert is not None:
        lines.append(f"\nParece urgente: {alert.summary}")
        if alert.draft:
            lines.append(f"Rascunho de resposta (confira e envie você):\n{alert.draft}")
    elif triage is not None and triage.urgent:
        lines.append("\nParece urgente. Dá uma olhada assim que puder.")
    lines.append(f"\nNão abri nenhuma conversa: elas continuam não lidas no seu {APP_NAME}.")
    return "\n".join(lines)


def apply(conn: Connection, routine: dict, previous: dict, result: dict) -> tuple[dict, str | None]:
    """Decide o que fazer com o resultado da conferência. Devolve o novo estado e o erro."""
    status = result.get("status")
    if status == "busy":
        # A pessoa (ou o próprio bot) está usando o navegador: confere no próximo intervalo.
        return previous, None
    if status in ERRORS:
        return previous, ERRORS[str(status)]
    if status == "needs_login":
        if previous.get("status") != "needs_login":
            post(
                conn,
                routine["conversation_id"],
                f"O {APP_NAME} saiu da conta no meu computador, então não consigo conferir as "
                "mensagens. Abra o meu navegador e leia o QR code com o celular; depois disso eu "
                "volto a conferir sozinho.",
                routine["bot_name"],
            )
        return {"status": "needs_login"}, NEEDS_LOGIN
    if status != "ok":
        return previous, ERRORS["error"]

    try:
        unread = max(0, int(result.get("unread") or 0))
    except (TypeError, ValueError):
        unread = 0
    chats = chat_list(result.get("chats"))
    state = {"status": "ok", "unread": unread, "chats": [list(chat) for chat in chats]}
    fresh = news(previous, unread, chats)
    if previous.get("status") == "needs_login":
        post(
            conn,
            routine["conversation_id"],
            f"Voltei a acessar o {APP_NAME}. Sigo conferindo no mesmo intervalo.",
            routine["bot_name"],
        )
    if fresh is None:
        return state, None
    triage, alert = think(conn, routine, unread, fresh)
    post(conn, routine["conversation_id"], report(unread, fresh, triage, alert), routine["bot_name"])
    return state, None


def run(conn: Connection, routine: dict) -> None:
    """Liga o navegador (fora de transação), confere e registra o que viu."""
    try:
        result = browser.check(routine["bot_id"], APP)
    except browser.BrowserUnavailable:
        logger.warning("Navegador indisponível na conferência do bot %s", routine["bot_id"])
        result = {"status": "unavailable"}
    with conn.transaction():
        row = conn.execute(
            "SELECT last_state, active FROM routines WHERE id = %s FOR UPDATE",
            (routine["id"],),
        ).fetchone()
        if row is None:
            return
        if result.get("status") == "gone":
            conn.execute("UPDATE routines SET active = false WHERE id = %s", (routine["id"],))
            return
        error: str | None
        try:
            with conn.transaction():
                state, error = apply(conn, routine, row["last_state"] or {}, result)
        except Exception:
            logger.exception("Falha ao registrar a conferência da rotina %s", routine["id"])
            state, error = row["last_state"], "A conferência falhou. Consulte o log do worker."
        conn.execute(
            "UPDATE routines SET last_state = %s, last_error = %s WHERE id = %s",
            (Jsonb(state) if state is not None else None, error, routine["id"]),
        )


class Checks:
    """Conferências em paralelo, para o worker não parar push e tarefas enquanto o navegador liga."""

    def __init__(self, size: int) -> None:
        self.size = max(1, size)
        self.pool = ThreadPoolExecutor(self.size, thread_name_prefix="computador")
        self.running = 0
        self.lock = threading.Lock()

    def free(self) -> bool:
        with self.lock:
            return self.running < self.size

    def submit(self, routine: dict) -> None:
        with self.lock:
            self.running += 1
        future = self.pool.submit(self._run, routine)
        future.add_done_callback(lambda _: self._done())

    def _done(self) -> None:
        with self.lock:
            self.running -= 1

    @staticmethod
    def _run(routine: dict) -> None:
        try:
            with connect() as conn:
                run(conn, routine)
        except Exception:
            logger.exception("Falha na conferência do computador da rotina %s", routine["id"])
