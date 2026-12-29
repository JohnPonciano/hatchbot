"""Metas: onde a pessoa quer chegar, com número, prazo, fonte e próximo passo.

- A meta nasce de um cartão no chat ou da tela Metas. O bot propõe; só a pessoa cria.
- O número traz sempre de onde veio e quando. Sem medição, a tela diz que falta o dado.
- Com um bot e uma fonte, uma rotina confere toda segunda às 8h. Nela o bot só lê e registra: não
  envia nada, e quem decide se vale um aviso é `notices`.
"""

import re
from collections.abc import Callable
from datetime import date, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from typing import Annotated, Any
from uuid import UUID
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError, model_validator

from . import customer_tools, google_plugins, mcp, notices, routines
from .actions import post
from .chat import ToolHooks
from .db import Connection
from .integrations import IntegrationOwner
from .providers import BotProfile, ToolResult, ToolSpec, UseTool, normalize
from .turns import ChatTurn
from .usage import TIMEZONE

SERVER = "ZaiZai"
PROPOSE, UPDATE, ADJUST = "meta_propor", "meta_atualizar", "avisos_ajustar"
# As ferramentas de clientes seguem as mesmas regras: só numa mensagem da pessoa, e o cartão decide.
TOOLS = (PROPOSE, UPDATE, ADJUST, *customer_tools.TOOLS)
MAX_GOALS = 20
CHECK_AT = "08:00"
MAX_CHECK_TOOLS = 24
# As ferramentas só entram no contexto quando o assunto é esse: nas outras mensagens não custam nada.
WANTED = re.compile(
    r"\b(metas?|objetivos?|faturar|faturamento|vender mais|aumentar|crescer|dobrar|avis(a|e|ar|os?|em)|"
    r"me (chama|chame|chamar))\b")
Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=120)]
Amount = Annotated[float, Field(ge=-1e12, le=1e12, allow_inf_nan=False)]


class GoalError(Exception):
    def __init__(self, status: int, detail: str) -> None:
        super().__init__(detail)
        self.status = status
        self.detail = detail


class GoalInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: Title
    target: Amount
    due: date
    starts: date | None = None
    unit: Annotated[str, StringConstraints(strip_whitespace=True, max_length=20)] = ""
    start_value: Amount = 0
    current: Amount | None = None
    source: Annotated[str, StringConstraints(strip_whitespace=True, max_length=300)] = ""
    next_step: Annotated[str, StringConstraints(strip_whitespace=True, max_length=300)] = ""

    @model_validator(mode="after")
    def coherent(self) -> "GoalInput":
        if round(self.target, 2) == round(self.start_value, 2):
            raise ValueError("O alvo precisa ser diferente do ponto de partida.")
        if self.due <= (self.starts or today()):
            raise ValueError("O prazo precisa ser depois do começo.")
        return self


class Proposal(GoalInput):
    bot: Annotated[str, StringConstraints(strip_whitespace=True, max_length=50)] = ""


class Progress(BaseModel):
    model_config = ConfigDict(extra="forbid")

    goal: Annotated[int, Field(ge=1, le=MAX_GOALS)] = 1
    current: Amount | None = None
    next_step: Annotated[str, StringConstraints(strip_whitespace=True, max_length=300)] | None = None


def today(now: datetime | None = None) -> date:
    return (now or datetime.now(ZoneInfo(TIMEZONE))).astimezone(ZoneInfo(TIMEZONE)).date()


def amount(value: float | Decimal, unit: str) -> str:
    text = f"{value:,.2f}".replace(",", " ").replace(".", ",").replace(" ", ".").removesuffix(",00")
    if unit == "R$":
        return f"R$ {text}"
    return f"{text}%" if unit == "%" else f"{text} {unit}".strip()


# ---------------------------------------------------------------- leitura


def describe(row: dict[str, Any], late_percent: int, now: datetime | None = None) -> dict[str, Any]:
    """A meta como a tela e os avisos a veem. O ritmo é o do dia da medição, não o de hoje:
    número velho não vira atraso inventado."""
    day = today(now)
    start, target, current = float(row["start_value"]), float(row["target"]), row["current_value"]
    current = None if current is None else float(current)
    starts, due = row["starts_on"], row["due_on"]
    progress = expected = behind = None
    if current is None:
        state = "soon" if day < starts else "ended" if day > due else "unmeasured"
    else:
        measured = min(max(today(row["measured_at"]), starts), due)
        progress = (current - start) / (target - start)
        expected = (measured - starts).days / (due - starts).days
        gap = (expected - progress) * 100
        behind = abs(expected - progress) * abs(target - start) if gap > 0 else 0.0
        state = ("reached" if progress >= 1 else "ended" if day > due else "soon" if day < starts
                 else "late" if gap >= late_percent else "behind" if gap >= 1 else "on_track")
    unit = row["unit"]
    return {
        "id": row["id"], "title": row["title"], "unit": unit, "bot_id": row["bot_id"], "bot_name": row["bot_name"],
        "target": target, "start_value": start, "current": current, "source": row["source"],
        "next_step": row["next_step"], "starts": starts, "due": due, "days_left": (due - day).days,
        "measured_at": row["measured_at"], "measured_by": row["measured_by"], "checked": row["routine_id"] is not None,
        "state": state, "progress": progress, "expected": expected,
        "current_text": None if current is None else amount(current, unit), "target_text": amount(target, unit),
        "behind_text": None if not behind else amount(round(behind) if behind >= 10 else behind, unit),
    }


SELECT = "SELECT g.*, b.name AS bot_name FROM goals g LEFT JOIN bots b ON b.id = g.bot_id"


def listing(conn: Connection, company_id: UUID, user_id: UUID, now: datetime | None = None) -> list[dict[str, Any]]:
    late = notices.prefs(conn, company_id, user_id)["late_percent"]
    rows = conn.execute(
        f"{SELECT} WHERE g.company_id = %s AND g.user_id = %s ORDER BY g.due_on < %s, g.due_on, g.created_at, g.id",
        (company_id, user_id, today(now)),
    ).fetchall()
    return [describe(row, late, now) for row in rows]


def one(conn: Connection, company_id: UUID, user_id: UUID, goal_id: UUID) -> dict[str, Any]:
    found = next((goal for goal in listing(conn, company_id, user_id) if goal["id"] == goal_id), None)
    if found is None:
        raise GoalError(404, "Meta não encontrada.")
    return found


def line(goal: dict[str, Any]) -> str:
    now = "sem medição" if goal["current"] is None else f"hoje {goal['current_text']}"
    return f"{goal['title']}: {now} de {goal['target_text']}, até {goal['due']:%d/%m/%Y}"


# ---------------------------------------------------------------- criação e mudança


def next_monday(now: datetime) -> datetime:
    local = now.astimezone(ZoneInfo(TIMEZONE))
    moment = datetime.combine(local.date() + timedelta(days=-local.weekday() % 7), routines.parse_at(CHECK_AT), local.tzinfo)
    return moment if moment > local else moment + timedelta(days=7)


def check_text(title: str, source: str) -> str:
    return (f"Conferir a meta “{title}” em: {source}. Ler o número de hoje, registrar com {UPDATE} e deixar um próximo "
            "passo concreto para a semana. Se não conseguir ler, dizer o que falta, sem estimar. Não enviar nada.")


def follow(conn: Connection, company_id: UUID, user_id: UUID, bot_id: UUID | None, title: str, source: str) -> UUID | None:
    """Liga a conferência semanal, quando há quem leia e o que ler."""
    from .api import conversation_for

    if bot_id is None or not source:
        return None
    conversation = conversation_for(conn, SimpleNamespace(id=user_id, company_id=company_id), bot_id)
    try:
        routine = routines.create(conn, conversation, check_text(title, source), 10080, CHECK_AT)
    except routines.RoutineError as exc:
        raise GoalError(exc.status, exc.detail) from exc
    conn.execute("UPDATE routines SET next_run_at = %s WHERE id = %s", (next_monday(routines.now_utc()), routine))
    return routine


def own_bot(conn: Connection, company_id: UUID, user_id: UUID, bot_id: UUID | None) -> None:
    if bot_id is not None and conn.execute(
        "SELECT 1 FROM bots WHERE id = %s AND company_id = %s AND user_id = %s", (bot_id, company_id, user_id),
    ).fetchone() is None:
        raise GoalError(404, "Bot não encontrado.")


def create(
    conn: Connection, company_id: UUID, user_id: UUID, data: GoalInput, bot_id: UUID | None, by: str,
) -> UUID:
    # A linha da pessoa serializa duas criações ao mesmo tempo: o limite vale.
    conn.execute("SELECT 1 FROM users WHERE id = %s AND company_id = %s FOR UPDATE", (user_id, company_id))
    own_bot(conn, company_id, user_id, bot_id)
    count = conn.execute(
        "SELECT count(*) AS n FROM goals WHERE company_id = %s AND user_id = %s", (company_id, user_id)).fetchone()
    if count and count["n"] >= MAX_GOALS:
        raise GoalError(409, f"São até {MAX_GOALS} metas. Apague uma para criar outra.")
    routine = follow(conn, company_id, user_id, bot_id, data.title, data.source)
    row = conn.execute(
        """INSERT INTO goals (company_id, user_id, bot_id, routine_id, title, unit, start_value, target, current_value,
                              measured_at, measured_by, source, next_step, starts_on, due_on)
           VALUES (%(company)s, %(user)s, %(bot)s, %(routine)s, %(title)s, %(unit)s, %(start)s, %(target)s, %(current)s,
                   CASE WHEN %(current)s::numeric IS NULL THEN NULL ELSE clock_timestamp() END, %(by)s,
                   %(source)s, %(next)s, %(starts)s, %(due)s) RETURNING id""",
        {"company": company_id, "user": user_id, "bot": bot_id, "routine": routine, "title": data.title,
         "unit": data.unit, "start": data.start_value, "target": data.target, "current": data.current,
         "by": by if data.current is not None else None, "source": data.source, "next": data.next_step,
         "starts": data.starts or today(), "due": data.due},
    ).fetchone()
    assert row is not None
    return row["id"]


def edit(conn: Connection, company_id: UUID, user_id: UUID, goal_id: UUID, data: GoalInput, bot_id: UUID | None) -> None:
    row = conn.execute(
        """SELECT bot_id, title, source, starts_on, routine_id FROM goals
           WHERE id = %s AND company_id = %s AND user_id = %s FOR UPDATE""",
        (goal_id, company_id, user_id)).fetchone()
    if row is None:
        raise GoalError(404, "Meta não encontrada.")
    own_bot(conn, company_id, user_id, bot_id)
    routine = row["routine_id"]
    if (row["bot_id"], row["title"], row["source"]) != (bot_id, data.title, data.source):
        conn.execute("DELETE FROM routines WHERE id = %s", (routine,))
        routine = follow(conn, company_id, user_id, bot_id, data.title, data.source)
    conn.execute(
        """UPDATE goals SET bot_id = %s, routine_id = %s, title = %s, unit = %s, start_value = %s, target = %s,
               source = %s, next_step = %s, starts_on = %s, due_on = %s WHERE id = %s AND company_id = %s AND user_id = %s""",
        (bot_id, routine, data.title, data.unit, data.start_value, data.target, data.source, data.next_step,
         data.starts or row["starts_on"], data.due, goal_id, company_id, user_id))


def remove(conn: Connection, company_id: UUID, user_id: UUID, goal_id: UUID) -> None:
    row = conn.execute(
        "DELETE FROM goals WHERE id = %s AND company_id = %s AND user_id = %s RETURNING routine_id",
        (goal_id, company_id, user_id)).fetchone()
    if row is None:
        raise GoalError(404, "Meta não encontrada.")
    conn.execute("DELETE FROM routines WHERE id = %s", (row["routine_id"],))


def record(
    conn: Connection, company_id: UUID, user_id: UUID, goal_id: UUID, by: str,
    current: float | None = None, next_step: str | None = None,
) -> None:
    updated = conn.execute(
        """UPDATE goals SET current_value = coalesce(%(current)s, current_value),
               measured_at = CASE WHEN %(current)s::numeric IS NULL THEN measured_at ELSE clock_timestamp() END,
               measured_by = CASE WHEN %(current)s::numeric IS NULL THEN measured_by ELSE %(by)s END,
               next_step = coalesce(%(next)s, next_step)
           WHERE id = %(goal)s AND company_id = %(company)s AND user_id = %(user)s RETURNING id""",
        {"current": current, "by": by, "next": next_step, "goal": goal_id, "company": company_id, "user": user_id},
    ).fetchone()
    if updated is None:
        raise GoalError(404, "Meta não encontrada.")


# ---------------------------------------------------------------- cartão no chat


def answer(
    conn: Connection, company_id: UUID, user_id: UUID, message_id: int, data: GoalInput | None, bot_id: UUID | None = None,
) -> UUID | None:
    """O toque da pessoa no cartão: cria a meta com o que ela viu ou ajustou, ou descarta (data None)."""
    message = conn.execute(
        """SELECT m.payload, m.conversation_id, m.bot_name FROM messages m JOIN conversations c ON c.id = m.conversation_id
           WHERE m.id = %s AND m.payload->>'action' = 'goal_proposal' AND c.company_id = %s AND c.user_id = %s
               AND m.id > c.cleared_through_message_id FOR UPDATE OF m""",
        (message_id, company_id, user_id)).fetchone()
    if message is None:
        raise GoalError(404, "Proposta de meta não encontrada.")
    if message["payload"]["status"] != "proposed":
        raise GoalError(409, "Essa proposta já foi respondida.")
    goal_id = None if data is None else create(conn, company_id, user_id, data, bot_id, message["bot_name"] or "ZaiZai")
    conn.execute("UPDATE messages SET payload = payload || jsonb_build_object('status', %s::text) WHERE id = %s",
                 ("cancelled" if data is None else "active", message_id))
    if goal_id is not None:
        goal = one(conn, company_id, user_id, goal_id)
        when = "Confiro toda segunda, às 8h." if goal["checked"] else "Me diga o número quando ele mudar."
        post(conn, message["conversation_id"], f"Meta criada. {line(goal)}. {when} Ela fica em Metas.", message["bot_name"])
    return goal_id


# ---------------------------------------------------------------- ferramentas dos bots

PROGRESS_SCHEMA = {
    "current": {"type": "number", "description": "Valor de hoje, informado pela pessoa ou lido na fonte. Nunca estime."},
    "next_step": {"type": "string", "maxLength": 300, "description": "Uma ação concreta para esta semana."},
}


def specs(conn: Connection, company_id: UUID, user_id: UUID, text: str) -> list[ToolSpec]:
    if not WANTED.search(normalize(text)):
        return []
    with conn.transaction():
        saved = listing(conn, company_id, user_id)
    offered = [
        ToolSpec(
            server=SERVER, name=PROPOSE,
            description=(
                "Mostra um cartão para a pessoa criar uma meta com número e prazo. Só passe números que ela disse ou que "
                "você leu; se faltar o alvo ou o prazo, pergunte antes. A meta só existe depois do toque dela."),
            input_schema={"type": "object", "properties": {
                "title": {"type": "string", "description": "Ex.: Faturar R$ 30.000 em janeiro"},
                "target": {"type": "number"}, "due": {"type": "string", "description": "Prazo, AAAA-MM-DD"},
                "starts": {"type": "string", "description": "Começo, AAAA-MM-DD. Vazio = hoje"},
                "unit": {"type": "string", "description": "R$, % ou uma palavra, como avaliações"},
                "start_value": {"type": "number", "description": "Valor no começo. Faturar no mês começa em 0"},
                "current": {"type": "number", "description": "Valor de hoje, se souber"},
                "source": {"type": "string", "description": "Onde conferir, ex.: planilha Vendas. Vazio = a pessoa informa"},
                "next_step": {"type": "string"},
                "bot": {"type": "string", "description": "Colega que cuida, se não for você"},
            }, "required": ["title", "target", "due"], "additionalProperties": False}),
        ToolSpec(
            server=SERVER, name=ADJUST,
            description=(
                "Muda quando a equipe chama a pessoa sem ela pedir. Só use quando ela pedir essa mudança. Assuntos: goal = "
                "meta atrasada, waiting = cliente esperando, approval = pedido parado, idea = ideias para o negócio."),
            input_schema={"type": "object", "properties": {
                "enabled": {"type": "boolean"},
                "late_percent": {"type": "integer", "minimum": 1, "maximum": 90,
                                 "description": "Avisar da meta só com esse atraso, em %"},
                "allow": {"type": "string", "enum": list(notices.TOPICS)},
                "block": {"type": "string", "enum": list(notices.TOPICS)},
                "never": {"type": "string", "maxLength": 60, "description": "Tema para nunca citar"},
            }, "additionalProperties": False}),
    ]
    if saved:
        offered.append(ToolSpec(
            server=SERVER, name=UPDATE,
            description="Registra o número de hoje ou o próximo passo de uma meta. Metas: "
                        + "; ".join(f"{n}. {line(goal)}" for n, goal in enumerate(saved, 1)),
            input_schema={"type": "object", "properties": {
                "goal": {"type": "integer", "description": "Número da meta"}, **PROGRESS_SCHEMA,
            }, "required": ["goal"], "additionalProperties": False}))
    return offered


def outcome(decision: UseTool, text: str, error: bool = False) -> ToolResult:
    return ToolResult(server=SERVER, tool=decision.tool, arguments=decision.arguments, result=text, error=error)


def explain(exc: ValidationError) -> str:
    return "; ".join(f"{'.'.join(map(str, item['loc'])) or 'meta'}: {item['msg']}" for item in exc.errors()[:3])


def propose(
    conn: Connection, company_id: UUID, user_id: UUID, conversation_id: UUID, bot_id: UUID | None, bot_name: str,
    arguments: dict[str, Any],
) -> str:
    data = Proposal.model_validate(arguments)
    if data.bot:
        mate = conn.execute(
            "SELECT id FROM bots WHERE company_id = %s AND user_id = %s AND lower(name) = lower(%s)",
            (company_id, user_id, data.bot)).fetchone()
        bot_id = mate["id"] if mate else bot_id
    goal = data.model_dump(mode="json", exclude={"bot"})
    goal["starts"] = goal["starts"] or today().isoformat()
    post(conn, conversation_id, f"Proposta de meta: {data.title}", bot_name, "text", {
        "action": "goal_proposal", "status": "proposed", "goal": goal, "bot_id": str(bot_id) if bot_id else None})
    return "Mostrei o cartão. A meta só vale depois do toque em Criar meta: não diga que já criou."


def run(
    conn: Connection, company_id: UUID, user_id: UUID, conversation_id: UUID, bot_id: UUID | None, bot_name: str,
    decision: UseTool, ensure: Callable[[], None],
) -> ToolResult:
    try:
        with conn.transaction():
            ensure()
            if decision.tool == PROPOSE:
                return outcome(decision, propose(
                    conn, company_id, user_id, conversation_id, bot_id, bot_name, decision.arguments))
            if decision.tool == ADJUST:
                text = notices.adjust(conn, company_id, user_id, notices.Adjust.model_validate(decision.arguments))
            else:
                data = Progress.model_validate(decision.arguments)
                saved = listing(conn, company_id, user_id)
                if data.goal > len(saved):
                    return outcome(decision, f"Não existe a meta {data.goal}.", error=True)
                goal_id = saved[data.goal - 1]["id"]
                record(conn, company_id, user_id, goal_id, bot_name, data.current, data.next_step)
                text = f"Meta atualizada. {line(one(conn, company_id, user_id, goal_id))}"
            post(conn, conversation_id, text, bot_name, "status")
            return outcome(decision, text)
    except ValidationError as exc:
        return outcome(decision, f"Não deu certo. {explain(exc)}", error=True)


class ChatGoals:
    """As ferramentas de meta e de clientes em um turno do chat. Fora dele não existem."""

    def __init__(
        self, conn: Connection, owner: IntegrationOwner, conversation_id: UUID, turn: ChatTurn | None, lock: bool,
    ) -> None:
        self.conn, self.owner, self.conversation_id, self.turn, self.lock = conn, owner, conversation_id, turn, lock
        self.asked: str | None = None

    def specs(self) -> list[ToolSpec]:
        if self.turn is None:
            return []
        if self.asked is None:
            with self.conn.transaction():
                row = self.conn.execute("SELECT content FROM messages WHERE id = %s AND conversation_id = %s",
                                        (self.turn.message_id, self.conversation_id)).fetchone()
            self.asked = row["content"] if row else ""
        who = (self.conn, self.owner.company_id, self.owner.user_id)
        return specs(*who, self.asked) + customer_tools.specs(*who, self.asked)

    def run(self, bot_id: UUID | None, bot_name: str, decision: UseTool) -> ToolResult:
        turn = self.turn
        if turn is None or all(spec.name != decision.tool for spec in self.specs()):
            return outcome(decision, "Essa ferramenta não está disponível nesta mensagem.", error=True)
        if decision.tool in customer_tools.TOOLS:
            return customer_tools.run(self.conn, self.owner.company_id, self.owner.user_id, self.conversation_id, bot_id, bot_name,
                                      decision, self.asked or "", lambda: turn.ensure(self.conn, lock=self.lock))
        return run(self.conn, self.owner.company_id, self.owner.user_id, self.conversation_id, bot_id, bot_name, decision,
                   lambda: turn.ensure(self.conn, lock=self.lock))


# ---------------------------------------------------------------- conferência semanal


def for_routine(conn: Connection, company_id: UUID, user_id: UUID, routine_id: str | None) -> dict[str, Any] | None:
    if not routine_id:
        return None
    row = conn.execute(
        "SELECT id FROM goals WHERE routine_id = %s AND company_id = %s AND user_id = %s",
        (routine_id, company_id, user_id)).fetchone()
    return one(conn, company_id, user_id, row["id"]) if row else None


def check_hooks(
    conn: Connection, owner: IntegrationOwner, bot_id: UUID, goal: dict[str, Any],
    tools: Callable[[bool], ToolHooks],
) -> ToolHooks:
    """Na conferência o bot só lê e registra o número desta meta. Nenhuma ferramenta que altera entra aqui."""
    with conn.transaction():
        company = conn.execute("SELECT allow_external_ai FROM companies WHERE id = %s", (owner.company_id,)).fetchone()
    external = bool(company and company["allow_external_ai"])
    base = tools(external)

    def readable(bot: BotProfile | None) -> list[ToolSpec]:
        google = google_plugins.specs(conn, owner.company_id, owner.user_id, bot_id) if external else []
        # Aqui não há search_tools: entram também as ferramentas que o chat deixa atrás da busca.
        with conn.transaction():
            connected = mcp.tools_for_bot(conn, owner, bot_id, external)
        found = {(spec.server, spec.name): spec for spec in [*base.specs(bot), *(connected.specs if connected else []), *google]
                 if spec.read_only and spec.server != SERVER}
        return list(found.values())

    def offered(bot: BotProfile | None) -> list[ToolSpec]:
        from .jobs import search_specs

        every = readable(bot)
        if len(every) > MAX_CHECK_TOOLS:
            # As que combinam com a fonte da meta vêm primeiro.
            best = {(spec.server, spec.name) for spec in search_specs(every, goal["source"], MAX_CHECK_TOOLS)}
            every.sort(key=lambda spec: (spec.server, spec.name) not in best)
        return [update, *every[:MAX_CHECK_TOOLS]]

    update = ToolSpec(
        server=SERVER, name=UPDATE, description=f"Registra o número de hoje e o próximo passo. {line(goal)}",
        input_schema={"type": "object", "properties": PROGRESS_SCHEMA, "additionalProperties": False})

    def run_check(bot: BotProfile | None, decision: UseTool, bot_name: str) -> ToolResult | None:
        if (decision.server, decision.tool) == (SERVER, UPDATE):
            try:
                data = Progress.model_validate({**decision.arguments, "goal": 1})
            except ValidationError as exc:
                return outcome(decision, f"Não deu certo. {explain(exc)}", error=True)
            with conn.transaction():
                record(conn, owner.company_id, owner.user_id, goal["id"], bot_name, data.current, data.next_step)
                return outcome(decision, f"Registrei. {line(one(conn, owner.company_id, owner.user_id, goal['id']))}")
        if all((spec.server, spec.name) != (decision.server, decision.tool) for spec in readable(bot)):
            return outcome(decision, "Na conferência da meta só dá para ler. Registre o que conseguiu.", error=True)
        return base.run(bot, decision, bot_name)

    return ToolHooks(offered, run_check)
