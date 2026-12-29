"""Acompanhamento com freio: lembrar um pagamento, chamar quem sumiu e pedir avaliação.

O worker escolhe um cliente por vez, dentro do horário e dos limites. O navegador abre a conversa e confere
as condições de parada antes de pedir a aprovação e outra vez antes de enviar. Nada aqui passa pela IA: os
textos são os que a pessoa aprovou no cartão, e sem certeza do que está na conversa nada sai.
"""

import re
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any
from uuid import UUID
from zoneinfo import ZoneInfo

from . import customers, manifest
from .actions import post
from .customers import CustomerError
from .db import Connection
from .providers import PageSnapshot, normalize
from .usage import TIMEZONE

if TYPE_CHECKING:
    from .agent import Run

TOOL = manifest.FOLLOWUPS
MAX_ACTIVE = 30
MAX_DAILY = 30
MAX_FAILURES = 3
# O mesmo cliente não recebe duas mensagens do bot em menos tempo que isso, seja qual for o motivo.
CUSTOMER_GAP = timedelta(days=3)
# Entre um cliente e outro: rajada é o que faz o WhatsApp bloquear um número.
SPACING = timedelta(minutes=10)
OPENS, CLOSES = 9, 18
EVERY_SECONDS = 20
last_look = 0.0
last_expired = 0.0


@dataclass(frozen=True)
class Rule:
    label: str
    goal: str
    every: int
    most: int


KINDS = {
    "payment": Rule("Lembrar pagamento", "Lembrar {name} do pagamento", 3, 3),
    "back": Rule("Chamar de volta", "Chamar {name} de volta", 7, 2),
    "review": Rule("Pedir avaliação", "Pedir avaliação para {name}", 7, 2),
}
REASONS = {"paid": "O pagamento entrou", "optout": "Pediu para não receber mais", "manual": "Você parou"}
STOP_ASKED = re.compile(
    r"\b(?:(?:par[ae]|parem|parar) de (?:me )?(?:mand|envi|cham|cobr|escrev|perturb|encher)\w*"
    r"|nao (?:me )?(?:mand|envi|cham|escrev|perturb)\w*(?: \w+){0,3} (?:mais|mensage\w*)|nao (?:quero|desejo)(?: mais)? receber"
    r"|(?:me )?(?:remov|descadastr|tir[ae])\w*(?: \w+){0,2} (?:da |dessa |desta )?lista|descadastr\w*|me deixa em paz)\b"
    r"|^\s*(?:sair|pare|parar|stop|cancelar)\s*[.!]*\s*$", re.MULTILINE)
LOST = "Não confirmei o último envio"
PAID = re.compile(r"(?<!nao )\b(?:paguei|ja (?:foi |esta |ta )?pag[oa]|(?:foi|esta|ta) pag[oa]|pix (?:feito|enviado)|fiz o pix|comprovante|transferi)\b")


def clock() -> datetime:
    return datetime.now(ZoneInfo(TIMEZONE))


def local(now: datetime | None = None) -> datetime:
    return (now or clock()).astimezone(ZoneInfo(TIMEZONE))


def open_now(now: datetime | None = None) -> bool:
    moment = local(now)
    return moment.weekday() < 6 and OPENS <= moment.hour < CLOSES


def lost(name: str) -> str:
    """O processo caiu entre contar a última tentativa e saber o resultado: nunca reenvia."""
    return f"Não consegui confirmar se a última mensagem para {name} saiu. Parei o acompanhamento e não reenvio: confira a conversa."


# ---------------------------------------------------------------- criar e parar


def shape(text: str, name: str) -> str:
    """O texto sem o nome: igual para dois clientes é disparo em massa."""
    said = customers.key(text)
    for part in sorted({customers.key(name), *customers.key(name).split()}, key=len, reverse=True):
        said = re.sub(rf"(?<!\w){re.escape(part)}(?!\w)", "", said)
    return " ".join(re.findall(r"\w+", said))


def clean(kind: str, name: str, texts: list[str]) -> list[str]:
    rule = KINDS.get(kind)
    if rule is None:
        raise CustomerError(422, "Tipo de acompanhamento desconhecido.")
    texts = [text.strip() for text in texts if text.strip()]
    if not texts:
        raise CustomerError(422, "Escreva a mensagem.")
    if len(texts) > rule.most:
        raise CustomerError(422, f"{rule.label} tem até {rule.most} mensagens por cliente.")
    for text in texts:
        if not 10 <= len(text) <= 600:
            raise CustomerError(422, "Cada mensagem tem de 10 a 600 letras.")
        if re.search(r"\[[^\]]+\]", text):
            raise CustomerError(422, "Troque o que está entre colchetes pelo dado certo antes de continuar.")
    if len({shape(text, name) for text in texts}) < len(texts):
        raise CustomerError(422, "Cada tentativa precisa de um texto diferente.")
    return texts


def create(conn: Connection, company_id: UUID, user_id: UUID, bot_id: UUID | None, name: str, kind: str, texts: list[str],
           starts: datetime | None = None) -> UUID:
    texts = clean(kind, name, texts)
    bot = conn.execute("SELECT 1 FROM bots WHERE id = %s AND company_id = %s AND user_id = %s",
                       (bot_id, company_id, user_id)).fetchone()
    if bot is None:
        raise CustomerError(422, "Escolha qual bot vai acompanhar.")
    customer = customers.ensure(conn, company_id, user_id, name)
    if customers.opted_out(conn, company_id, user_id, name):
        raise CustomerError(409, f"{name} pediu para não receber mais. Se mudou de ideia, libere em Clientes.")
    active = conn.execute(
        """SELECT f.customer_id, f.kind, f.texts, c.name FROM followups f JOIN customers c ON c.id = f.customer_id
           WHERE f.company_id = %s AND f.user_id = %s AND f.status = 'active'""", (company_id, user_id)).fetchall()
    if any((row["customer_id"], row["kind"]) == (customer, kind) for row in active):
        raise CustomerError(409, f"{name} já tem este acompanhamento em andamento.")
    if len(active) >= MAX_ACTIVE:
        raise CustomerError(409, f"São até {MAX_ACTIVE} acompanhamentos ao mesmo tempo. Pare algum para criar outro.")
    mine = {shape(text, name) for text in texts}
    if any(row["customer_id"] != customer and mine & {shape(text, row["name"]) for text in row["texts"]} for row in active):
        raise CustomerError(422, "Este texto é igual ao de outro cliente. Escreva um para cada pessoa: "
                                 "o mesmo texto para vários é o que faz o WhatsApp bloquear o número.")
    row = conn.execute(
        """INSERT INTO followups (company_id, user_id, customer_id, bot_id, kind, texts, next_at)
           VALUES (%s, %s, %s, %s, %s, %s, coalesce(%s, clock_timestamp())) RETURNING id""",
        (company_id, user_id, customer, bot_id, kind, texts, starts)).fetchone()
    assert row is not None
    return row["id"]


def close_cards(conn: Connection, which: str, params: Any) -> None:
    """Fecha a aprovação aberta e o envio na fila: o que parou não pode sair com um toque atrasado."""
    from .jobs import update_card

    found = conn.execute(
        f"""UPDATE approvals a SET status = 'rejected', decided_at = clock_timestamp(), payload = a.payload - 'resume'
            WHERE a.status = 'pending' AND a.payload->>'followup' IN (SELECT f.id::text FROM followups f WHERE {which})
            RETURNING a.message_id""", params).fetchall()
    for row in found:
        update_card(conn, row["message_id"], "rejected")
    # Já aprovado e ainda não enviado também não sai mais.
    conn.execute(
        f"""UPDATE message_sends s SET status = 'failed', reason = 'O acompanhamento parou antes do envio.', updated_at = clock_timestamp()
            FROM approvals a WHERE a.id = s.approval_id AND s.status = 'queued'
                AND a.payload->>'followup' IN (SELECT f.id::text FROM followups f WHERE {which})""", params)


def finish(conn: Connection, followup_id: UUID, status: str, reason: str | None = None) -> None:
    close_cards(conn, "f.id = %s", (followup_id,))
    conn.execute("""UPDATE followups SET status = %s, stop_reason = %s, updated_at = clock_timestamp()
                    WHERE id = %s AND status = 'active'""", (status, reason, followup_id))


def stop(conn: Connection, company_id: UUID, user_id: UUID, followup_id: UUID, reason: str) -> str:
    row = conn.execute(
        """SELECT f.status, c.name FROM followups f JOIN customers c ON c.id = f.customer_id
           WHERE f.id = %s AND f.company_id = %s AND f.user_id = %s FOR UPDATE OF f""",
        (followup_id, company_id, user_id)).fetchone()
    if row is None:
        raise CustomerError(404, "Acompanhamento não encontrado.")
    if reason == "optout":
        block(conn, company_id, user_id, row["name"])
    finish(conn, followup_id, "stopped", REASONS[reason])
    return row["name"]


def block(conn: Connection, company_id: UUID, user_id: UUID, name: str) -> None:
    """Pediu para parar: vale para todos os acompanhamentos deste cliente, agora e depois."""
    customers.set_optout(conn, company_id, user_id, name, True)
    for row in conn.execute(
        """SELECT f.id FROM followups f JOIN customers c ON c.id = f.customer_id
           WHERE c.company_id = %s AND c.user_id = %s AND c.key = %s AND f.status = 'active'""",
        (company_id, user_id, customers.key(name))).fetchall():
        finish(conn, row["id"], "stopped", REASONS["optout"])


# ---------------------------------------------------------------- limites


def last_message(conn: Connection, row: dict[str, Any], now: datetime) -> datetime | None:
    """A última mensagem que qualquer bot deste dono mandou ao cliente dentro do intervalo mínimo."""
    names = {customers.key(name) for name in (row["name"], row["chat"]) if name}
    sent = conn.execute(
        """SELECT recipient, created_at FROM message_sends WHERE company_id = %s AND user_id = %s
               AND status NOT IN ('queued', 'failed') AND created_at > %s ORDER BY created_at DESC""",
        (row["company_id"], row["user_id"], now - CUSTOMER_GAP)).fetchall()
    return next((item["created_at"] for item in sent if customers.key(item["recipient"]) in names), None)


def usage_today(conn: Connection, company_id: UUID, now: datetime, but: UUID | None = None) -> tuple[int, int]:
    """(já usados hoje, limite). Conversa aberta conta: aprovação pendente também é mensagem a caminho."""
    start = local(now).replace(hour=0, minute=0, second=0, microsecond=0)
    row = conn.execute("SELECT count(*) AS n FROM followups WHERE company_id = %s AND fired_at >= %s AND id IS DISTINCT FROM %s",
                       (company_id, start, but)).fetchone()
    sent = conn.execute(f"SELECT used FROM tool_uses WHERE company_id = %s AND tool = %s AND day = {manifest.TODAY}",
                        (company_id, TOOL)).fetchone()
    return max(row["n"] if row else 0, sent["used"] if sent else 0), manifest.daily(conn, company_id, TOOL)


# ---------------------------------------------------------------- worker


def run_due(conn: Connection, demo: bool, now: datetime | None = None) -> bool:
    """Põe na fila do navegador, no máximo, um acompanhamento por vez."""
    global last_look, last_expired
    tick = time.monotonic()
    if now is None:
        if last_look and tick - last_look < EVERY_SECONDS:
            return False
        last_look = tick
        if not last_expired or tick - last_expired > 3600:
            last_expired = tick
            with conn.transaction():
                customers.expire(conn)
    moment = now or clock()
    if not open_now(moment):
        return False
    with conn.transaction():
        rows = conn.execute(
            """SELECT f.*, c.name, b.name AS bot_name, l.plan_status FROM followups f
               JOIN customers c ON c.id = f.customer_id JOIN bots b ON b.id = f.bot_id
               JOIN users u ON u.id = f.user_id JOIN companies l ON l.id = f.company_id
               WHERE f.status = 'active' AND f.next_at <= %(now)s AND u.disabled_at IS NULL AND l.suspended_at IS NULL
                   AND NOT company_closed(l.plan_status, l.trial_ends_at) AND (NOT l.is_demo OR %(demo)s)
                   AND NOT EXISTS (SELECT 1 FROM agent_jobs j WHERE j.bot_id = f.bot_id AND j.kind = 'browse' AND j.state <> 'finished')
                   AND NOT EXISTS (SELECT 1 FROM followups o WHERE o.company_id = f.company_id 
                                   AND greatest(o.fired_at, o.sent_at) > %(recent)s)
                   AND NOT EXISTS (SELECT 1 FROM approvals a JOIN conversations v ON v.id = a.conversation_id
                                   WHERE a.payload->>'followup' = f.id::text AND a.status = 'pending'
                                       AND a.message_id > v.cleared_through_message_id)
               ORDER BY f.deferred_send IS NULL, f.next_at, f.id LIMIT 50 FOR UPDATE OF f SKIP LOCKED""",
            {"now": moment, "demo": demo, "recent": moment - SPACING}).fetchall()
        return any(fire(conn, row, moment) for row in rows)


def fire(conn: Connection, row: dict[str, Any], now: datetime) -> bool:
    from types import SimpleNamespace

    from . import whatsapp
    from .api import conversation_for
    from .enterprise import company_limits
    from .jobs import enqueue

    # A linha da empresa serializa dois workers: o limite do dia e o intervalo entre clientes valem.
    conn.execute("SELECT 1 FROM companies WHERE id = %s FOR NO KEY UPDATE", (row["company_id"],))
    if conn.execute("SELECT 1 FROM followups WHERE company_id = %s AND greatest(fired_at, sent_at) > %s LIMIT 1",
                    (row["company_id"], now - SPACING)).fetchone():
        return False
    used, limit = usage_today(conn, row["company_id"], now, row["id"])
    if used >= limit:
        return False
    running = conn.execute(
        """SELECT count(*) AS n FROM agent_jobs j JOIN conversations c ON c.id = j.conversation_id
           WHERE c.company_id = %s AND j.kind = 'browse' AND j.state = 'running'""", (row["company_id"],)).fetchone()
    if running and running["n"] >= company_limits(conn, row["company_id"])["machines"]:
        return False
    if previous := last_message(conn, row, now):
        conn.execute("UPDATE followups SET next_at = %s WHERE id = %s", (previous + CUSTOMER_GAP, row["id"]))
        return False
    conversation = conversation_for(conn, SimpleNamespace(id=row["user_id"], company_id=row["company_id"]), row["bot_id"])  # type: ignore[arg-type]
    if row["attempts"] >= len(row["texts"]):
        finish(conn, row["id"], "stopped", LOST)
        post(conn, conversation, lost(row["name"]), row["bot_name"])
        return False
    if row["failures"] >= MAX_FAILURES:
        finish(conn, row["id"], "stopped", "Não consegui abrir a conversa")
        post(conn, conversation, f"Tentei {MAX_FAILURES} vezes e não consegui abrir a conversa com {row['name']}. "
             "Parei este acompanhamento. Confira a conexão do WhatsApp e crie outro em Clientes.", row["bot_name"])
        return False
    conn.execute("""UPDATE followups SET fired_at = %s, next_at = %s, failures = failures + 1, updated_at = clock_timestamp()
                    WHERE id = %s""", (now, now + timedelta(days=1), row["id"]))
    goal = f"{KINDS[row['kind']].goal.format(name=row['name'])} ({row['attempts'] + 1} de {len(row['texts'])})"
    card = post(conn, conversation, goal, row["bot_name"], "browse", {
        "bot_id": str(row["bot_id"]), "bot_name": row["bot_name"], "goal": goal, "status": "queued",
        "step": "Conferindo a conversa…", "steps": []})
    enqueue(conn, conversation, card, row["bot_id"], row["bot_name"], "browse", goal, whatsapp.HOME,
            payload={"followup": str(row["id"])})
    return True


# ---------------------------------------------------------------- no navegador


def verdict(row: dict[str, Any], seen: dict[str, Any]) -> tuple[str, str] | None:
    """(motivo guardado, o que a pessoa lê) quando a conversa mostra que é hora de parar."""
    name = row["chat"] or row["name"]
    said = normalize("\n".join(str(text) for text in seen.get("waiting") or []))
    if STOP_ASKED.search(said):
        return REASONS["optout"], f"{name} pediu para não receber mais mensagens. Parei e não chamo de novo."
    if seen.get("empty"):
        return "Não há conversa anterior", (f"Não achei nenhuma mensagem anterior com {name}. Não começo conversa com quem nunca "
                                            "falou com a empresa: isso pode bloquear o número.")
    if row["kind"] == "payment" and PAID.search(said):
        return "Disse que já pagou", f"{name} escreveu que já pagou. Parei o lembrete: confira se o pagamento entrou."
    if row["baseline"] is None:
        if row["kind"] == "back" and said:
            return "Está esperando resposta", f"A última mensagem é de {name} e está sem resposta. Responda antes de chamar de volta."
    elif seen.get("inbound") and seen["inbound"] != row["baseline"]:
        return "Respondeu", f"{name} respondeu. Parei o acompanhamento: a conversa agora é com você."
    return None


def handle(run: "Run", thought: int) -> tuple[str, str] | None:
    """None: esta navegação não é um acompanhamento."""
    conn, job = run.conn, run.job
    with conn.transaction():
        asked = conn.execute("SELECT payload->>'followup' AS id FROM agent_jobs WHERE id = %s", (run.run_id,)).fetchone()
    if asked is None or not asked["id"]:
        return None
    approved, run.approved_text = run.approved_text, None
    run.guard.text = run.guard.step = None
    ended = attend(run, UUID(asked["id"]), approved, thought)
    with conn.transaction():
        # Aprovado e não usado: fecha já, para nunca sair depois. Só fica o que espera o horário.
        conn.execute(
            """UPDATE message_sends s SET status = 'failed', reason = %s, updated_at = clock_timestamp()
               FROM approvals a WHERE a.id = s.approval_id AND a.payload->>'followup' = %s AND s.status = 'queued'
                   AND s.company_id = %s AND s.user_id = %s
                   AND NOT EXISTS (SELECT 1 FROM followups f WHERE f.deferred_send = s.id AND f.status = 'active')""",
            (ended[1][:300] or "Parou antes do envio.", asked["id"], job.company_id, job.user_id))
    return ended


def load(conn: Connection, job: Any, followup_id: UUID) -> dict[str, Any] | None:
    return conn.execute(
        """SELECT f.*, c.name FROM followups f JOIN customers c ON c.id = f.customer_id
           WHERE f.id = %s AND f.company_id = %s AND f.user_id = %s AND f.bot_id = %s AND f.status = 'active' FOR UPDATE OF f""",
        (followup_id, job.company_id, job.user_id, job.bot_id)).fetchone()


def attend(run: "Run", followup_id: UUID, approved: dict[str, Any] | None, thought: int) -> tuple[str, str]:
    from . import whatsapp

    conn, job = run.conn, run.job
    with conn.transaction():
        row = load(conn, job, followup_id)
    if row is None:
        return "done", "Este acompanhamento já tinha parado. Nada foi enviado."
    name = row["chat"] or row["name"]
    if row["attempts"] >= len(row["texts"]):
        with conn.transaction():
            finish(conn, followup_id, "stopped", LOST)
        return "done", lost(name)
    result = peek(run, name)
    if result is None:
        return "stopped", ""
    page = PageSnapshot(url=whatsapp.HOME, title="WhatsApp", text="", elements=[])
    if result.get("status") != "open":
        if result.get("status") in {"not_found", "ambiguous"}:
            with conn.transaction():
                finish(conn, followup_id, "stopped", "Não achei a conversa certa")
        return whatsapp.stop(run, result, page, thought, f"Não enviei nada para {name}. ") or ("ask", str(result.get("error")))
    seen, chat = result.get("seen"), str(result["chat"])
    if not isinstance(seen, dict):
        return "ask", f"Não consegui ver se {name} respondeu, então não enviei nada. Tento de novo no próximo dia útil."
    now = clock()
    with conn.transaction():
        row = load(conn, job, followup_id)
        if row is None:
            return "done", "Este acompanhamento já tinha parado. Nada foi enviado."
        if over := verdict(row, seen):
            if over[0] == REASONS["optout"]:
                block(conn, job.company_id, job.user_id, row["name"])
            finish(conn, followup_id, "stopped", over[0])
            return "done", over[1]
        if customers.opted_out(conn, job.company_id, job.user_id, row["name"]):
            finish(conn, followup_id, "stopped", REASONS["optout"])
            return "done", f"{name} pediu para não receber mais. Nada foi enviado."
        row = {**row, "chat": chat}
        approved = approved or waiting(conn, row, now)
        conn.execute("UPDATE followups SET chat = %s, baseline = coalesce(baseline, %s), failures = 0, deferred_send = NULL WHERE id = %s",
                     (chat, str(seen.get("inbound") or ""), followup_id))
        if previous := last_message(conn, row, now):
            conn.execute("UPDATE followups SET next_at = %s WHERE id = %s", (previous + CUSTOMER_GAP, followup_id))
            return "done", f"{name} já recebeu uma mensagem há menos de {CUSTOMER_GAP.days} dias. Deixei para depois."
    text = row["texts"][row["attempts"]]
    field = whatsapp.FIELD + chat
    if approved and approved.get("field") == field:
        text = approved["text"]
    # Um nome parecido não basta para enviar sem perguntar, nem com autonomia ligada.
    elif not (run.autonomous() and run.level() != "ask" and result.get("exact") is True):
        return run.ask_person("permission", page, thought, "Preciso da sua permissão para continuar.",
                              step=f"Enviar para {chat} no WhatsApp", draft=text, field=field)
    else:
        approved = None
    # Conta a tentativa antes de enviar: se o processo cair no meio, o texto não sai de novo.
    with conn.transaction():
        if load(conn, job, followup_id) is None:
            return "done", "Este acompanhamento já tinha parado. Nada foi enviado."
        if why := closed(conn, row, clock()):
            defer(conn, row, approved)
            return "done", f"Ainda não enviei para {chat}: {why}. " + (
                "Sua aprovação continua valendo e a mensagem sai no próximo horário livre." if approved else "Volto no próximo horário livre.")
        if manifest.take(conn, job.company_id, TOOL):
            return "ask", f"A empresa chegou ao limite de acompanhamentos de hoje. Não enviei para {name}. Tento no próximo dia útil."
        conn.execute("UPDATE followups SET attempts = attempts + 1, sent_at = %s WHERE id = %s", (clock(), followup_id))
    run.approved_text = approved
    ended = whatsapp.deliver(run, chat, text, thought)
    with conn.transaction():
        return settle(conn, row, ended, [chat, text] in run.sent)


def closed(conn: Connection, row: dict[str, Any], now: datetime) -> str | None:
    """O horário e o intervalo valem na hora de enviar: a aprovação pode chegar tarde, ou várias de uma vez."""
    # A linha da empresa serializa dois envios ao mesmo tempo.
    conn.execute("SELECT 1 FROM companies WHERE id = %s FOR NO KEY UPDATE", (row["company_id"],))
    if not open_now(now):
        return f"só chamo clientes de segunda a sábado, das {OPENS}h às {CLOSES}h"
    if conn.execute("SELECT 1 FROM followups WHERE company_id = %s AND id <> %s AND sent_at > %s LIMIT 1",
                    (row["company_id"], row["id"], now - SPACING)).fetchone():
        return "outro cliente acabou de receber uma mensagem, e espero alguns minutos entre um e outro"
    return None


def defer(conn: Connection, row: dict[str, Any], approved: dict[str, Any] | None) -> None:
    """Guarda a mesma autorização, de uso único. Antes de sair, a conversa é conferida outra vez."""
    conn.execute(
        """UPDATE followups SET next_at = %s, deferred_send = (
               SELECT s.id FROM message_sends s JOIN approvals a ON a.id = s.approval_id
               WHERE a.payload->>'followup' = %s AND s.status = 'queued' AND s.body = %s AND s.recipient = %s LIMIT 1)
           WHERE id = %s""", (clock(), str(row["id"]), approved["text"] if approved else None, row["chat"], row["id"]))


def waiting(conn: Connection, row: dict[str, Any], now: datetime) -> dict[str, Any] | None:
    """O texto que a pessoa já aprovou e que esperava o horário. Aprovação velha não vale: pede outra."""
    from . import whatsapp

    send = conn.execute("""SELECT recipient, body FROM message_sends WHERE id = %s AND status = 'queued' AND created_at > %s""",
                        (row["deferred_send"], now - CUSTOMER_GAP)).fetchone()
    return {"text": send["body"], "field": whatsapp.FIELD + send["recipient"]} if send else None


def settle(conn: Connection, row: dict[str, Any], ended: tuple[str, str] | None, sent: bool) -> tuple[str, str]:
    if not sent:
        conn.execute("UPDATE followups SET attempts = %s, sent_at = %s WHERE id = %s", (row["attempts"], row["sent_at"], row["id"]))
        return ended or ("ask", "Não enviei a mensagem.")
    rule, count = KINDS[row["kind"]], row["attempts"] + 1
    last = count >= len(row["texts"])
    conn.execute(
        """UPDATE followups SET updated_at = clock_timestamp(),
               next_at = clock_timestamp() + %s * interval '1 day', status = CASE WHEN %s AND status = 'active' THEN 'done' ELSE status END
           WHERE id = %s""", (rule.every, last, row["id"]))
    return ended or ("done", f"Enviei para {row['chat']} ({count} de {len(row['texts'])}). " + (
        "Era a última mensagem deste acompanhamento." if last
        else f"Se não houver resposta, volto a falar em {rule.every} dias. Se responder, eu paro."))


def peek(run: "Run", name: str) -> dict[str, Any] | None:
    """Abre a conversa e lê só o necessário para as condições de parada. None: a pessoa parou."""
    from . import whatsapp

    retried = False
    while True:
        outcome = run.act({"do": "open_chat", "to": name, "peek": True}, f"Conferindo a conversa com {name}")
        if outcome == "paused" and run.wait_while_paused() is None:
            continue
        if outcome is not None:
            return None
        if run.result.get("status") in whatsapp.RETRY and not retried:
            retried = True
            if run.result["status"] == "elsewhere" and run.act({"do": "navigate", "url": whatsapp.HOME}, "Abrindo o WhatsApp") == "stopped":
                return None
            continue
        return run.result
