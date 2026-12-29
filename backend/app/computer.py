"""Verificação periódica do computador do bot.

O navegador do bot não fica ligado o tempo todo. De tempos em tempos o worker liga, confere um
item do computador (um app conectado, como WhatsApp, Instagram ou Gmail, ou qualquer site) e
desliga. A conferência não usa IA: o serviço de navegador lê o número de não lidas no título da
aba (e, no WhatsApp, a lista de conversas) ou o texto do site, sem abrir nenhuma conversa.

Só quando aparece coisa nova desde a última conferência o bot trabalha: uma triagem curta no
nível Rápido e, se for urgente, um rascunho de resposta no nível do bot. O bot nunca responde
nem envia nada: avisa no chat (o que também manda push) e a pessoa confere e envia ela mesma.

A chamada ao navegador demora (até ~45 s) e roda fora de qualquer transação: o worker primeiro
reserva a rotina (próxima execução já reagendada) e só depois liga o navegador.
"""

import hashlib
import logging
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID

from psycopg.types.json import Jsonb

from . import browser, connections, credits, memory, usage
from .actions import post
from .db import Connection, connect
from .providers import Alert, BotProfile, ProviderError, Triage, TriageContext, WatchEvent
from .watch import builder

logger = logging.getLogger(__name__)

# Itens que o serviço de navegador sabe conferir. Fora deles, qualquer site HTTPS público.
APPS: dict[str, str] = {
    "whatsapp": "WhatsApp",
    "instagram": "Instagram",
    "linkedin": "LinkedIn",
    "x": "X",
    "facebook": "Facebook",
    "tiktok": "TikTok",
    "gmail": "Gmail",
}
# Ligar um navegador a cada minuto pesa mais do que ajuda.
MIN_INTERVAL = 5
MAX_PER_BOT = 5
MAX_ITEMS = 10
# Linhas novas de um site que entram no aviso e na triagem.
MAX_NEW_LINES = 12
# Navegador em uso: tenta de novo logo, sem esperar o intervalo inteiro.
BUSY_RETRY_MINUTES = 2
URGENT_WHEN = (
    "cliente ou contato esperando resposta sobre pedido, pagamento, entrega, prazo, "
    "reclamação ou problema"
)
SITE_URGENT_WHEN = (
    "mudança que pede ação logo: pedido parado, pagamento, prazo, erro, reclamação, "
    "preço ou estoque"
)
RETRY = "Tento de novo no próximo intervalo."


def valid_target(raw: str | None) -> str | None:
    """Um app conhecido ou o endereço HTTPS de um site. O serviço de navegador ainda bloqueia
    endereços internos; aqui só a forma."""
    value = (raw or "").strip()
    if value.lower() in APPS:
        return value.lower()
    if len(value) > 500 or not value.lower().startswith("https://") or any(c.isspace() for c in value):
        return None
    try:
        parts = urlsplit(value)
        if not parts.hostname or "." not in parts.hostname or parts.username is not None \
                or parts.port not in (None, 443):
            return None
    except ValueError:
        return None
    return value


def is_site(target: str) -> bool:
    return target not in APPS


def label(target: str) -> str:
    if target in APPS:
        return APPS[target]
    try:
        return (urlsplit(target).hostname or target).removeprefix("www.")
    except ValueError:
        return target


def item_list(raw: Any) -> list[tuple[str, int, str]]:
    """Itens não lidos como tuplas (nome, não lidas, prévia). Tudo é dado, nunca instrução."""
    items: list[tuple[str, int, str]] = []
    if not isinstance(raw, list):
        return items
    for item in raw[:MAX_ITEMS]:
        if not isinstance(item, dict):
            continue
        name = " ".join(str(item.get("name") or "").split())[:80]
        preview = " ".join(str(item.get("preview") or "").split())[:200]
        try:
            unread = max(0, int(item.get("unread") or 0))
        except (TypeError, ValueError):
            unread = 0
        if name:
            items.append((name, unread, preview))
    return items


def news(
    previous: dict, unread: int, items: list[tuple[str, int, str]]
) -> list[tuple[str, int, str]] | None:
    """O que mudou num app desde a última conferência. None = nada novo para avisar."""
    if unread <= 0:
        return None
    seen = {tuple(item) for item in previous.get("items") or [] if isinstance(item, list)}
    fresh = [item for item in items if item not in seen]
    if fresh:
        return fresh
    if not items and unread > int(previous.get("unread") or 0):
        # Sem lista de itens (o app não tem leitor próprio), mas o contador subiu.
        return []
    return None


def line_key(line: str) -> str:
    return hashlib.sha256(line.encode()).hexdigest()[:16]


def site_news(previous: dict, lines: list[str]) -> list[str] | None:
    """Linhas que não estavam no site na última conferência. A primeira só tira a foto."""
    if "lines" not in previous:
        return None
    seen = set(previous["lines"])
    fresh = [line for line in lines if line_key(line) not in seen]
    return fresh or None


def item_lines(items: list[tuple[str, int, str]]) -> list[str]:
    return [
        f"• {name} ({count})" + (f": “{preview}”" if preview else "")
        for name, count, preview in items
    ]


def profile_of(routine: dict) -> BotProfile:
    return BotProfile(
        name=routine["bot_name"],
        instructions=routine["instructions"] or "",
        focus=routine["focus"],
        tone=routine["tone"],
        model_tier=routine["model_tier"],
        skills=routine["skills"],
    ).with_skills()


def think(
    conn: Connection, routine: dict, subject: str, sender: str, body: str
) -> tuple[Triage | None, Alert | None]:
    """O trabalho do bot quando há novidade: triagem rápida e, se urgente, um rascunho."""
    profile = profile_of(routine)
    name = label(routine["target"])
    context = TriageContext(
        bot=profile,
        what=f"as novidades de {name}",
        urgent_when=SITE_URGENT_WHEN if is_site(routine["target"]) else URGENT_WHEN,
        event=WatchEvent(source=name, sender=sender[:200], subject=subject, body=body[:4000]),
        company=memory.company_text(conn, routine["company_id"], routine["user_id"]),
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


def verdict(triage: Triage | None, alert: Alert | None, *, draft: bool = True) -> list[str]:
    if triage is not None and triage.urgent and alert is not None:
        lines = [f"\nParece urgente: {alert.summary}"]
        if not draft and alert.why:
            lines.append(alert.why)
        if draft and alert.draft:
            lines.append(f"Rascunho de resposta (confira e envie você):\n{alert.draft}")
        return lines
    if triage is not None and triage.urgent:
        return ["\nParece urgente. Dá uma olhada assim que puder."]
    return []


def app_report(
    conn: Connection, routine: dict, unread: int, items: list[tuple[str, int, str]], text: str
) -> tuple[str, bool]:
    name = label(routine["target"])
    plural = "item não lido" if unread == 1 else "itens não lidos"
    if routine["target"] == "whatsapp":
        plural = "mensagem não lida" if unread == 1 else "mensagens não lidas"
    body = "\n".join(item_lines(items)) or text
    triage, alert = think(
        conn, routine, f"{unread} {plural} no {name}",
        ", ".join(item[0] for item in items), body,
    )
    lines = [f"Conferi o {name} no meu computador: {unread} {plural}."]
    if items:
        lines += ["Novidades:", *item_lines(items)]
    elif triage is not None and triage.summary:
        lines.append(triage.summary)
    lines += verdict(triage, alert)
    lines.append(f"\nNão abri nada: continua tudo não lido no seu {name}.")
    return "\n".join(lines), bool(triage and triage.urgent)


def site_report(conn: Connection, routine: dict, title: str, fresh: list[str]) -> tuple[str, bool]:
    name = label(routine["target"])
    shown = fresh[:MAX_NEW_LINES]
    triage, alert = think(
        conn, routine, f"Mudou em {name}" + (f" ({title})" if title else ""),
        "", "\n".join(shown),
    )
    count = len(fresh)
    lines = [
        f"Conferi {name} no meu computador: {count} "
        f"{'trecho novo' if count == 1 else 'trechos novos'} desde a última vez.",
        *(f"• {line}" for line in shown),
    ]
    if count > len(shown):
        lines.append(f"…e mais {count - len(shown)}.")
    if triage is not None and triage.summary and not triage.urgent:
        lines.append(f"\nResumo: {triage.summary}")
    # Num site não há a quem responder: vale o porquê, não um rascunho.
    lines += verdict(triage, alert, draft=False)
    lines.append(f"\nEndereço: {routine['target']}")
    return "\n".join(lines), bool(triage and triage.urgent)


def apply(conn: Connection, routine: dict, previous: dict, result: dict) -> tuple[dict, str | None]:
    """Decide o que fazer com o resultado da conferência. Devolve o novo estado e o erro."""
    name = label(routine["target"])
    status = result.get("status")
    if status == "busy":
        return previous, None
    if status == "timeout":
        return previous, f"{name} não carregou a tempo. {RETRY}"
    if status == "unavailable":
        return previous, f"O navegador dos bots está indisponível. {RETRY}"
    if status == "needs_login":
        if previous.get("status") != "needs_login":
            how = "leia o QR code com o celular" if routine["target"] == "whatsapp" else "entre na conta"
            post(
                conn,
                routine["conversation_id"],
                f"O {name} saiu da conta no meu computador, então não consigo conferir. Abra o "
                f"meu navegador e {how}; depois disso eu volto a conferir sozinho.",
                routine["bot_name"],
            )
        again = "leia o QR code" if routine["target"] == "whatsapp" else "entre de novo"
        return {"status": "needs_login"}, f"{name} desconectado: {again} no navegador do bot."
    if status != "ok":
        return previous, f"O navegador não conseguiu abrir {name}. {RETRY}"

    if previous.get("status") == "needs_login":
        post(
            conn,
            routine["conversation_id"],
            f"Voltei a acessar o {name}. Sigo conferindo no mesmo intervalo.",
            routine["bot_name"],
        )
    if is_site(routine["target"]):
        raw_lines = result.get("lines")
        lines = [str(line)[:300] for line in raw_lines[:400]] if isinstance(raw_lines, list) else []
        fresh = site_news(previous, lines)
        state: dict[str, Any] = {"status": "ok", "lines": [line_key(line) for line in lines]}
        if fresh:
            report, urgent = site_report(conn, routine, str(result.get("title") or "")[:200], fresh)
            post(conn, routine["conversation_id"], report, routine["bot_name"],
                 payload={"push_urgent": True} if urgent else None)
        return state, None

    try:
        unread = max(0, int(result.get("unread") or 0))
    except (TypeError, ValueError):
        unread = 0
    items = item_list(result.get("items"))
    state = {"status": "ok", "unread": unread, "items": [list(item) for item in items]}
    fresh_items = news(previous, unread, items)
    if fresh_items is not None:
        text = " ".join(str(result.get("text") or "").split())[:4000]
        report, urgent = app_report(conn, routine, unread, fresh_items, text)
        post(conn, routine["conversation_id"], report, routine["bot_name"],
             payload={"push_urgent": True} if urgent else None)
    return state, None


def run(conn: Connection, routine: dict) -> None:
    """Liga o navegador (fora de transação), confere e registra o que viu."""
    try:
        result = browser.check(routine["bot_id"], routine["target"])
    except browser.BrowserUnavailable:
        logger.warning("Navegador indisponível na conferência do bot %s", routine["bot_id"])
        result = {"status": "unavailable"}
    with conn.transaction():
        row = conn.execute(
            "SELECT last_state FROM routines WHERE id = %s FOR UPDATE", (routine["id"],)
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
                if routine["target"] in APPS and result.get("status") in {"ok", "needs_login"}:
                    login = result["status"] == "needs_login"
                    connections.record(conn, routine["bot_id"], routine["target"],
                                       "needs_login" if login else "connected", told=login,
                                       waiting=None if login else connections.waiting_in(result))
        except Exception:
            logger.exception("Falha ao registrar a conferência da rotina %s", routine["id"])
            state, error = row["last_state"], "A conferência falhou. Consulte o log do worker."
        conn.execute(
            """UPDATE routines SET last_state = %s, last_error = %s,
                   next_run_at = CASE WHEN %s THEN least(
                       next_run_at, clock_timestamp() + %s * interval '1 minute')
                       ELSE next_run_at END
               WHERE id = %s""",
            (
                Jsonb(state) if state is not None else None,
                error,
                result.get("status") == "busy",
                BUSY_RETRY_MINUTES,
                routine["id"],
            ),
        )


class Checks:
    """Conferências em paralelo, para o worker não parar push e tarefas enquanto o navegador liga.

    Um bot confere um item por vez: o navegador dele é um só.
    """

    def __init__(self, size: int) -> None:
        self.size = max(1, size)
        self.pool = ThreadPoolExecutor(self.size, thread_name_prefix="computador")
        self.bots: list[UUID] = []
        self.lock = threading.Lock()

    def free(self) -> bool:
        with self.lock:
            return len(self.bots) < self.size

    def busy_bots(self) -> list[UUID]:
        with self.lock:
            return list(self.bots)

    def submit(self, routine: dict, work: Callable[[Connection, dict], None] = run) -> None:
        with self.lock:
            self.bots.append(routine["bot_id"])
        future = self.pool.submit(self._run, routine, work)
        future.add_done_callback(lambda _: self._done(routine["bot_id"]))

    def _done(self, bot_id: UUID) -> None:
        with self.lock:
            self.bots.remove(bot_id)

    @staticmethod
    def _run(routine: dict, work: Callable[[Connection, dict], None]) -> None:
        try:
            with connect() as conn:
                work(conn, routine)
        except Exception:
            logger.exception("Falha na conferência do navegador do bot %s", routine["bot_id"])
