"""Créditos da franquia de IA: níveis de modelo por bot, limites e excedente pré-pago.

1 crédito = CREDIT_UNIT_USD de custo real de IA (padrão US$ 0,003). Cada resposta desconta o
custo dos tokens no preço do nível do bot. Os limites seguem o padrão de mercado:

- franquia do mês da empresa (companies.monthly_credits);
- limite do dia e da semana da empresa (% do mês) e limite do dia por pessoa;
- teto por tarefa do modo agente e número de tarefas do agente por dia.

Quando um limite da franquia é atingido, o gasto sai dos pacotes pré-pagos (o excedente).
Sem pacote, o bot cai para o modo econômico: nível Rápido, fora da franquia, com um teto
pequeno por pessoa no dia. Só depois disso a IA para até o limite renovar.

Na chave própria (ou IA local) nada é descontado: o extrato registra o gasto só para consulta.
"""

import math
import os
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from decimal import ROUND_DOWN, ROUND_UP, Decimal
from typing import Any, Literal, get_args
from uuid import UUID

from . import trace
from .db import Connection
from .usage import TIMEZONE, UsageEvent

Tier = Literal["rapido", "equilibrado", "avancado"]
TIERS: tuple[Tier, ...] = get_args(Tier)
TIER_RANK = {tier: rank for rank, tier in enumerate(TIERS)}
TIER_LABELS: dict[Tier, str] = {
    "rapido": "Rápido",
    "equilibrado": "Equilibrado",
    "avancado": "Avançado",
}
# Navegar sozinho com modelo fraco erra clique e gasta passos.
AGENT_MIN_TIER: Tier = "equilibrado"
# A ZaiZai orienta e encaminha; o nível do meio basta.
GUIDE_TIER = "auto"
# O nível que a pessoa escolheu pode ser "auto": o roteador decide a cada mensagem. Fora do chat
# (rotina, vigia, navegador) e quando o roteador não decide, vale o Equilibrado.
AUTO = "auto"
Chosen = Literal["auto", "rapido", "equilibrado", "avancado"]

Kind = Literal["reply", "agent", "agent_task", "suggest", "watch", "voice"]
# Uma transcrição sem contagem de tokens: uns segundos de áudio e quase nada de texto.
TYPICAL_VOICE = (800, 20)
Source = Literal["pool", "pack", "econ", "byok"]

# Preço por milhão de tokens (entrada, saída) em US$ de cada nível. Ajuste com
# CREDIT_PRICE_RAPIDO="0.5/3" etc. quando trocar o modelo por trás do nível.
DEFAULT_PRICES: dict[Tier, tuple[float, float]] = {
    "rapido": (0.5, 3.0),
    "equilibrado": (2.0, 10.0),
    "avancado": (5.0, 30.0),
}
CACHE_READ = 0.1
CACHE_WRITE = 1.25
# Quando o provedor não informa tokens (modo simulado), cobra um uso típico.
TYPICAL_REPLY = (3000, 400)
# Só para a estimativa das telas, nunca para cobrar: a média medida numa resposta comum, com as
# instruções, as ações do bot e o começo da conversa.
MEASURED_REPLY = (6950, 110)
TYPICAL_STEP = (3500, 80)
TYPICAL_SUGGEST = (2500, 250)
# Triagem de um evento do vigia: curta, no nível Rápido.
TYPICAL_TRIAGE = (900, 60)

PACK_DAYS = 90


@dataclass(frozen=True)
class Pack:
    sku: str
    credits: int
    price_cents: int
    label: str


PACKS: dict[str, Pack] = {
    pack.sku: pack
    for pack in (
        Pack("p5k", 5000, 14900, "+5.000 créditos"),
        Pack("p20k", 20000, 49000, "+20.000 créditos"),
    )
}
# Fora de venda. O nome continua nos pedidos antigos.
RETIRED = {"p2k": "+2.000 créditos", "p10k": "+10.000 créditos"}


# Um pedido sem pagamento vence neste prazo.
ORDER_DAYS = 7
OrderState = Literal["paid", "pending", "cancelled", "expired"]


def order_state(row: dict[str, Any]) -> OrderState:
    """A situação de um pedido de créditos ou de plano."""
    if row["paid_at"]:
        return "paid"
    if row["cancelled_at"]:
        return "cancelled"
    return "expired" if row["created_at"] < datetime.now(UTC) - timedelta(days=ORDER_DAYS) else "pending"


def pack_label(sku: str, credits: int) -> str:
    if sku in PACKS:
        return PACKS[sku].label
    if sku in RETIRED:
        return RETIRED[sku]
    return f"+{credits:,} créditos de cortesia".replace(",", ".")


def credit_unit_usd() -> float:
    from .platform import float_setting

    return float_setting("credit_unit_usd", "CREDIT_UNIT_USD", 0.003, 0.0001, 1.0)


def tier_prices(tier: Tier) -> tuple[float, float]:
    raw = os.getenv(f"CREDIT_PRICE_{tier.upper()}", "")
    try:
        price_in, price_out = (float(part) for part in raw.split("/"))
        if price_in >= 0 and price_out >= 0:
            return price_in, price_out
    except ValueError:
        pass
    return DEFAULT_PRICES[tier]


def base_tier(chosen: Chosen) -> Tier:
    return "equilibrado" if chosen == AUTO else chosen


def agent_tier(chosen: Chosen) -> Tier:
    tier = base_tier(chosen)
    return tier if TIER_RANK[tier] >= TIER_RANK[AGENT_MIN_TIER] else AGENT_MIN_TIER


def credits_for(
    tier: Tier, events: Sequence[UsageEvent], typical: tuple[int, int] = TYPICAL_REPLY
) -> Decimal:
    """Créditos das chamadas bem-sucedidas, com o cache no preço certo."""
    price_in, price_out = tier_prices(tier)
    usd = 0.0
    for event in events:
        if event.status >= 400:
            continue
        tokens_in, tokens_out = event.tokens_in, event.tokens_out
        cached, written = event.tokens_cached, event.tokens_cache_write
        if tokens_in == 0 and tokens_out == 0:
            (tokens_in, tokens_out), cached, written = typical, 0, 0
        plain = max(tokens_in - cached - written, 0)
        usd += (
            plain * price_in
            + cached * price_in * CACHE_READ
            + written * price_in * CACHE_WRITE
            + tokens_out * price_out
        ) / 1_000_000
    if usd <= 0:
        return Decimal(0)
    value = Decimal(str(usd / credit_unit_usd())).quantize(Decimal("0.01"), rounding=ROUND_UP)
    return max(value, Decimal("0.01"))


def reply_cost(tier: Tier) -> float:
    """Quantos créditos uma resposta comum costuma gastar. É o que as telas prometem."""
    return float(credits_for(tier, [UsageEvent("", "", 200, 0)], MEASURED_REPLY))


class LimitReached(Exception):
    """A IA parou para esta pessoa até o limite renovar ou a empresa comprar créditos."""


@dataclass(frozen=True)
class Plan:
    source: Source
    tier: Tier
    # Por que caiu para o excedente ou o modo econômico.
    reason: str | None = None
    available: Decimal | None = None
    # O roteador subiu para o Avançado sozinho: conta no teto do mês.
    auto: bool = False

    @property
    def econ(self) -> bool:
        return self.source == "econ"


@dataclass(frozen=True)
class Window:
    used: float
    limit: float

    @property
    def left(self) -> float:
        return max(self.limit - self.used, 0)

    @property
    def full(self) -> bool:
        return Decimal(str(self.limit)) - Decimal(str(self.used)) < Decimal("0.01")

    def public(self) -> dict[str, float]:
        return {"used": round(self.used, 2), "limit": round(self.limit, 2)}


OWN_KEY_REASON = "o plano da empresa usa a sua própria chave de IA e não inclui créditos"


@dataclass(frozen=True)
class Snapshot:
    month: Window
    week: Window
    day: Window
    person_day: Window
    econ_day: Window
    agent_tasks: Window
    auto_advanced: Window
    agent_task_cap: int
    packs_left: float
    users: int
    # Plano com chave própria: a mensalidade não inclui créditos.
    own_key: bool = False
    settings: dict[str, Any] = field(default_factory=dict)

    def pool_reason(self) -> str | None:
        """O primeiro limite da franquia que já foi atingido."""
        if self.own_key and not self.month.limit:
            return OWN_KEY_REASON
        if self.month.full:
            return "a franquia do mês acabou"
        if self.week.full:
            return "o limite da semana da empresa foi atingido"
        if self.day.full:
            return "o limite do dia da empresa foi atingido"
        if self.person_day.full:
            return "o seu limite do dia foi atingido"
        return None

    def warning(self) -> int | None:
        """80 ou 100 quando algum limite da franquia passou desse ponto."""
        windows = (self.month, self.week, self.day, self.person_day)
        ratio = max((w.used / w.limit if w.limit else 1.0) for w in windows)
        if ratio >= 1:
            return 100
        if ratio >= 0.8:
            return 80
        return None


WINDOWS_SQL = """
WITH bounds AS (
    SELECT date_trunc('month', now() AT TIME ZONE %(tz)s) AT TIME ZONE %(tz)s AS month0,
           date_trunc('week', now() AT TIME ZONE %(tz)s) AT TIME ZONE %(tz)s AS week0,
           date_trunc('day', now() AT TIME ZONE %(tz)s) AT TIME ZONE %(tz)s AS day0
)
SELECT c.plan, c.custom_plan, c.own_key, c.monthly_credits, c.daily_pct, c.weekly_pct, c.person_factor, c.agent_task_cap,
       c.econ_daily_credits, c.agent_tasks_daily, c.auto_advanced_pct,
       (SELECT count(*) FROM users u
        WHERE u.company_id = c.id AND u.disabled_at IS NULL AND NOT u.is_space) AS users,
       -- Um espaço de trabalho soma a parte de cada membro.
       (SELECT count(*) FROM team_space_members m JOIN team_spaces t ON t.id = m.space_id
        WHERE t.owner_id = %(user)s) AS seats,
       coalesce(sum(l.credits) FILTER (WHERE l.source = 'pool' AND l.created_at >= b.month0), 0)
           AS month_used,
       coalesce(sum(l.credits) FILTER (WHERE l.source = 'pool' AND l.created_at >= b.week0), 0)
           AS week_used,
       coalesce(sum(l.credits) FILTER (WHERE l.source = 'pool' AND l.created_at >= b.day0), 0)
           AS day_used,
       coalesce(sum(l.credits) FILTER (WHERE l.source = 'pool' AND l.created_at >= b.day0
           AND l.user_id = %(user)s), 0) AS person_day_used,
       coalesce(sum(l.credits) FILTER (WHERE l.source = 'econ' AND l.created_at >= b.day0
           AND l.user_id = %(user)s), 0) AS econ_day_used,
       coalesce(sum(l.credits) FILTER (WHERE l.auto AND l.created_at >= b.month0), 0) AS auto_used,
       count(l.id) FILTER (WHERE l.kind = 'agent_task' AND l.created_at >= b.day0)
           AS agent_tasks_today
FROM companies c CROSS JOIN bounds b
LEFT JOIN credit_ledger l ON l.company_id = c.id AND l.created_at >= least(b.month0, b.week0)
WHERE c.id = %(company)s
GROUP BY c.id, b.month0, b.week0, b.day0
"""


def snapshot(conn: Connection, company_id: UUID, user_id: UUID) -> Snapshot:
    row = conn.execute(
        WINDOWS_SQL, {"tz": TIMEZONE, "company": company_id, "user": user_id}
    ).fetchone()
    if row is None:
        raise LookupError("Empresa não encontrada.")
    packs = conn.execute(
        """SELECT coalesce(sum(credits - used), 0) AS left FROM credit_packs
           WHERE company_id = %s AND paid_at IS NOT NULL AND expires_at > now()
               AND used < credits""",
        (company_id,),
    ).fetchone()
    from .enterprise import PLANS, base_plan

    monthly = float(row["monthly_credits"])
    included = base_plan(row)["monthly_credits"] or PLANS["equipe"]["monthly_credits"]
    users = max(int(row["users"]), 1)
    daily = monthly * row["daily_pct"] / 100
    weekly = monthly * row["weekly_pct"] / 100
    person_daily = min(daily, math.ceil(daily / users * max(int(row["seats"]), 1) * float(row["person_factor"])))
    return Snapshot(
        month=Window(float(row["month_used"]), monthly),
        week=Window(float(row["week_used"]), weekly),
        day=Window(float(row["day_used"]), daily),
        person_day=Window(float(row["person_day_used"]), person_daily),
        econ_day=Window(float(row["econ_day_used"]), float(row["econ_daily_credits"])),
        agent_tasks=Window(float(row["agent_tasks_today"]), float(row["agent_tasks_daily"])),
        # Sem créditos no plano, o teto do Avançado automático segue a versão com IA inclusa.
        auto_advanced=Window(float(row["auto_used"]), (included if row["own_key"] and not monthly else monthly) * row["auto_advanced_pct"] / 100),
        agent_task_cap=int(row["agent_task_cap"]),
        packs_left=float(packs["left"]) if packs else 0.0,
        users=users,
        own_key=row["own_key"],
        # A tela devolve isto inteiro ao salvar: só entra o que CreditSettings aceita.
        settings={
            "daily_pct": row["daily_pct"],
            "weekly_pct": row["weekly_pct"],
            "person_factor": float(row["person_factor"]),
            "agent_task_cap": row["agent_task_cap"],
            "econ_daily_credits": row["econ_daily_credits"],
            "agent_tasks_daily": row["agent_tasks_daily"],
            "auto_advanced_pct": row["auto_advanced_pct"],
        },
    )


def blocked_text(reason: str | None) -> str:
    if reason == OWN_KEY_REASON:
        return (f"Parei por aqui: {reason}. Quem administra pode conectar a chave em Integrações "
                "ou comprar créditos extras em Uso e limites.")
    because = f" ({reason})" if reason else ""
    return (
        f"Parei por aqui: os créditos de IA acabaram{because} e o modo econômico de hoje também. "
        "A IA volta quando o limite renovar ou quando um admin comprar créditos extras em Uso."
    )


@dataclass
class Meter:
    """Escolhe de onde sai o gasto de cada chamada e registra o extrato."""

    conn: Connection
    company_id: UUID
    user_id: UUID
    byok: bool = False

    def snapshot(self) -> Snapshot:
        # A conexão não é autocommit: a leitura não pode deixar uma transação aberta.
        with self.conn.transaction():
            return snapshot(self.conn, self.company_id, self.user_id)

    def plan(self, chosen: Chosen) -> Plan:
        tier = base_tier(chosen)
        if self.byok:
            return Plan("byok", tier)
        state = self.snapshot()
        reason = state.pool_reason()
        if reason is None:
            return Plan("pool", tier, available=min(
                Decimal(str(window.limit)) - Decimal(str(window.used))
                for window in (state.month, state.week, state.day, state.person_day)
            ))
        if state.packs_left > 0:
            return Plan("pack", tier, reason, Decimal(str(state.packs_left)))
        # O econômico roda na IA do ZaiZai, que este plano não paga.
        if reason != OWN_KEY_REASON and not state.econ_day.full:
            return Plan(
                "econ", "rapido", reason,
                Decimal(str(state.econ_day.limit)) - Decimal(str(state.econ_day.used)),
            )
        raise LimitReached(blocked_text(reason))

    def agent_plan(self, chosen: Chosen) -> Plan:
        """O modo agente não roda no econômico e tem limite de tarefas por dia."""
        tier = agent_tier(chosen)
        if self.byok:
            state = self.snapshot()
            if state.agent_tasks.full:
                raise LimitReached(
                    "Hoje a empresa já usou todas as tarefas do modo agente. "
                    "Amanhã o limite renova."
                )
            return Plan("byok", tier)
        plan = self.plan(tier)
        if plan.econ:
            raise LimitReached(
                f"O modo agente ficou pausado: {plan.reason}. Ele volta quando o limite renovar "
                "ou quando um admin comprar créditos extras em Uso."
            )
        if self.snapshot().agent_tasks.full:
            raise LimitReached(
                "Hoje a empresa já usou todas as tarefas do modo agente. Amanhã o limite renova."
            )
        return plan

    def lock_company(self) -> None:
        self.conn.execute("SELECT id FROM companies WHERE id = %s FOR NO KEY UPDATE", (self.company_id,))

    @contextmanager
    def reserve(self, tier: Chosen, *, maximum: Decimal | None = None) -> Iterator[Plan]:
        # Segura o saldo disponível por empresa até concluir ou desfazer a transação.
        with self.conn.transaction():
            if not self.byok:
                self.lock_company()
            plan = self.plan(tier)
            if maximum is not None and plan.available is not None:
                plan = replace(plan, available=min(plan.available, maximum))
            yield plan

    def admit_agent(self, tier: Chosen, bot_id: UUID) -> None:
        with self.conn.transaction():
            self.lock_company()
            plan = self.agent_plan(tier)
            self.charge(plan, Decimal(0), bot_id, "agent_task")

    def charge(self, plan: Plan, credits: Decimal, bot_id: UUID | None, kind: Kind) -> Decimal:
        with self.conn.transaction():
            if plan.available is not None:
                available = plan.available.quantize(Decimal("0.01"), rounding=ROUND_DOWN)
                credits = min(credits, max(Decimal(0), available))
            if plan.source == "pack" and credits > 0:
                credits = self._spend_packs(credits)
            self.conn.execute(
                """INSERT INTO credit_ledger
                       (company_id, user_id, bot_id, kind, tier, source, credits, auto)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""",
                (self.company_id, self.user_id, bot_id, kind, plan.tier, plan.source, credits, plan.auto),
            )
            trace.spent(credits, plan.source)
            return credits

    def _spend_packs(self, credits: Decimal) -> Decimal:
        """Desconta dos pacotes que vencem primeiro."""
        left = credits
        packs = self.conn.execute(
            """SELECT id, credits - used AS left FROM credit_packs
               WHERE company_id = %s AND paid_at IS NOT NULL AND expires_at > now()
                   AND used < credits
               ORDER BY expires_at, created_at, id FOR UPDATE""",
            (self.company_id,),
        ).fetchall()
        for pack in packs:
            if left <= 0:
                break
            take = min(left, Decimal(pack["left"]))
            self.conn.execute(
                "UPDATE credit_packs SET used = used + %s WHERE id = %s", (take, pack["id"])
            )
            left -= take
        return credits - left


ProviderFor = Callable[[Tier], Any]


@dataclass
class TurnBilling:
    """Cobrança de um turno do chat: um provedor por nível e o gasto de cada bot."""

    meter: Meter
    build: ProviderFor
    calls: list[UsageEvent]
    bot_ids: dict[int, UUID]
    providers: dict[Tier, Any] = field(default_factory=dict)
    # Nível da ZaiZai: a pessoa escolhe na conversa.
    guide_tier: Chosen = GUIDE_TIER

    @contextmanager
    def provider(self, bot: Any, wanted: str | None = None) -> Iterator[tuple[Any, Plan]]:
        chosen: Chosen = self.guide_tier if bot is None else bot.model_tier
        tier = base_tier(chosen)
        target = next((option for option in TIERS if option == wanted), tier)
        # Descer numa mensagem simples vale para todos. Subir, só no Automático.
        rises = chosen == AUTO and TIER_RANK[target] > TIER_RANK[tier]
        with self.meter.reserve(target if TIER_RANK[target] < TIER_RANK[tier] else tier) as plan:
            # Decidido com a empresa travada: outra conversa pode ter gasto o teto enquanto esta esperava.
            if rises and self.can_rise(plan, target):
                plan = replace(plan, tier=target, auto=True)
            mark = len(self.calls)
            yield self.provider_for(plan.tier), plan
            spent = credits_for(plan.tier, self.calls[mark:])
            bot_id = None if bot is None else self.bot_ids.get(id(bot))
            self.meter.charge(plan, spent, bot_id, "reply")

    def provider_for(self, tier: Tier) -> Any:
        if tier not in self.providers:
            self.providers[tier] = self.build(tier)
        return self.providers[tier]

    def can_rise(self, plan: Plan, target: Tier) -> bool:
        """O roteador só sobe com a franquia em dia, dentro do teto do mês e se houver modelo melhor."""
        if plan.source not in ("pool", "byok") or self.meter.snapshot().auto_advanced.full:
            return False
        better, usual = (getattr(self.provider_for(tier), "model", None) for tier in (target, plan.tier))
        # Sem modelo próprio no Avançado, subir cobraria mais caro pela mesma resposta.
        return better is not None and better != usual

    def for_parts(self, provider: Any, plan: Plan) -> tuple[Any, Plan]:
        """Subagentes rodam fora da reserva, então a subida automática não vale para eles: ficam no
        Equilibrado, e só a resposta final usa o Avançado."""
        if not plan.auto:
            return provider, plan
        tier = base_tier(AUTO)
        return self.provider_for(tier), replace(plan, tier=tier, auto=False)

    def affords(self, tier: Tier, mark: int) -> bool:
        """O saldo ainda cobre o que já rodou desde mark, sem travar a empresa?"""
        try:
            plan = self.meter.plan(tier)
        except LimitReached:
            return False
        return not plan.econ and (
            plan.available is None or plan.available > credits_for(tier, self.calls[mark:]))

    def settle(self, bot: Any, tier: Tier, mark: int) -> None:
        """Cobra as chamadas feitas fora da reserva (subagentes), a partir da posição mark."""
        spent = credits_for(tier, self.calls[mark:])
        if spent <= 0:
            return
        try:
            with self.meter.reserve(tier) as plan:
                self.meter.charge(plan, spent, None if bot is None else self.bot_ids.get(id(bot)), "reply")
        except LimitReached:
            # O saldo acabou durante o trabalho. A próxima etapa do turno já para e avisa.
            pass


def public_status(conn: Connection, company_id: UUID, user_id: UUID, byok: bool) -> dict:
    state = snapshot(conn, company_id, user_id)
    reason = state.pool_reason()
    if byok:
        mode = "byok"
    elif reason is None:
        mode = "normal"
    elif state.packs_left > 0:
        mode = "pack"
    elif reason != OWN_KEY_REASON and not state.econ_day.full:
        mode = "econ"
    else:
        mode = "blocked"
    packs = conn.execute(
        """SELECT id, sku, credits, used, price_cents, created_at, paid_at, expires_at, cancelled_at
           FROM credit_packs WHERE company_id = %s
               AND ((paid_at IS NULL AND created_at > now() - interval '30 days') OR expires_at > now() - interval '30 days')
           ORDER BY created_at DESC LIMIT 20""",
        (company_id,),
    ).fetchall()
    return {
        "mode": mode,
        "own_key": state.own_key,
        "reason": reason,
        "warning": None if byok else state.warning(),
        "month": state.month.public(),
        "week": state.week.public(),
        "day": state.day.public(),
        "person_day": state.person_day.public(),
        "econ_day": state.econ_day.public(),
        "agent_tasks": state.agent_tasks.public(),
        "auto_advanced": state.auto_advanced.public(),
        "agent_task_cap": state.agent_task_cap,
        "packs_left": round(state.packs_left, 2),
        "packs": [
            {**row, "used": float(row["used"]), "label": pack_label(row["sku"], row["credits"]),
             "state": order_state(row)}
            for row in packs
        ],
        "catalog": [
            {"sku": p.sku, "credits": p.credits, "price_cents": p.price_cents, "label": p.label}
            for p in PACKS.values()
        ],
        "tiers": [
            {
                "id": tier,
                "label": TIER_LABELS[tier],
                "per_reply": reply_cost(tier),
            }
            for tier in TIERS
        ],
        "settings": state.settings,
        "users": state.users,
    }


def buy_pack(conn: Connection, company_id: UUID, user_id: UUID, sku: str, *, paid: bool) -> dict:
    pack = PACKS[sku]
    row = conn.execute(
        """INSERT INTO credit_packs (company_id, sku, credits, price_cents, bought_by, paid_at,
               expires_at)
           VALUES (%s, %s, %s, %s, %s,
               CASE WHEN %s THEN clock_timestamp() END,
               CASE WHEN %s THEN clock_timestamp() + %s * interval '1 day' END)
           RETURNING id, sku, credits, price_cents, created_at, paid_at, expires_at""",
        (company_id, sku, pack.credits, pack.price_cents, user_id, paid, paid, PACK_DAYS),
    ).fetchone()
    assert row is not None
    return row


def confirm_pack(conn: Connection, pack_id: UUID) -> bool:
    """Chamado quando o pagamento do pacote é confirmado. Idempotente.

    Vale também para pedido vencido ou cancelado: quem pagou recebe os créditos."""
    row = conn.execute(
        """UPDATE credit_packs SET paid_at = clock_timestamp(), cancelled_at = NULL,
               expires_at = clock_timestamp() + %s * interval '1 day'
           WHERE id = %s AND paid_at IS NULL RETURNING id""",
        (PACK_DAYS, pack_id),
    ).fetchone()
    if row is not None:
        return True
    return (
        conn.execute("SELECT 1 FROM credit_packs WHERE id = %s", (pack_id,)).fetchone() is not None
    )
