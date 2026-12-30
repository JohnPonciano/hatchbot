"""Primeiro acesso: ficha da empresa, equipe pronta e a primeira resposta a um cliente."""

from collections.abc import Callable
from typing import Annotated
from uuid import UUID

import psycopg
from fastapi import APIRouter, HTTPException, Response
from pydantic import Field, StringConstraints

from . import company, credits, events, first_steps, public_pages, usage
from .api import BOT_COLUMNS, DB, Bot, BotId, CurrentUser, Payload, User, WorkspaceAdmin, conversation_for, insert_bot, post
from .db import Connection
from .enterprise import audit
from .integrations import IntegrationOwner, active_integration, workspace_provider
from .providers import BotProfile, DraftContext, LLMProvider, ProviderError
from .templates import BotInput

router = APIRouter(prefix="/api/company")
TEAM_MAX = 4


def with_ai[T](
    conn: Connection, user: User, tier: credits.Tier, bot_id: UUID | None, kind: str,
    work: Callable[[LLMProvider], T],
) -> T:
    """Uma chamada de IA paga pelos créditos da empresa e registrada no extrato."""
    owner = IntegrationOwner(user.company_id, user.id)
    with conn.transaction():
        integration = active_integration(conn, owner)
    build, byok = workspace_provider(owner, integration, user.allow_external_ai)
    meter = credits.Meter(conn, user.company_id, user.id, byok)
    with usage.recording() as calls:
        try:
            with meter.reserve(tier) as plan:
                result = work(build(plan.tier))
                meter.charge(plan, credits.credits_for(plan.tier, calls, credits.TYPICAL_SUGGEST), bot_id, kind)
                return result
        except credits.LimitReached as exc:
            raise HTTPException(402, str(exc)) from exc
        except ProviderError as exc:
            raise HTTPException(502, str(exc)) from exc
        finally:
            if conn.info.transaction_status != psycopg.pq.TransactionStatus.IDLE:
                conn.rollback()
            with conn.transaction():
                usage.save(conn, user.company_id, user.id, bot_id, calls)


@router.get("/profile")
def get_profile(conn: DB, user: CurrentUser) -> dict:
    with conn.transaction():
        profile = company.load(conn, user.company_id)
    return {"profile": profile, "filled": profile.filled, "completeness": profile.completeness, "can_edit": user.role == "admin"}


@router.put("/profile", status_code=204)
def save_profile(payload: company.CompanyProfile, conn: DB, user: WorkspaceAdmin) -> Response:
    # Tela antiga, aberta durante a atualização, não manda o campo: o nome continua como está.
    if "name" in payload.model_fields_set and not payload.name:
        raise HTTPException(422, "Diga o nome da empresa.")
    with conn.transaction():
        company.save(conn, user.company_id, user.id, payload)
        audit(conn, user.company_id, user.id, "company.profile", "ficha da empresa")
    return Response(status_code=204)


class DraftInput(Payload):
    site: Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)] = ""
    notes: Annotated[str, StringConstraints(strip_whitespace=True, max_length=company.SOURCE_LIMIT)] = ""
    sells: company.Sells = ""


@router.post("/profile/draft")
def draft_profile(payload: DraftInput, conn: DB, user: WorkspaceAdmin) -> company.CompanyProfile:
    """Lê o site e o que a pessoa escreveu e devolve a ficha para ela corrigir. Não salva nada."""
    parts = []
    if payload.site:
        site = payload.site if "://" in payload.site else f"https://{payload.site}"
        try:
            page = public_pages.read_public_page(site)
        except public_pages.PageError as exc:
            # Com um texto da pessoa, o site é complemento; sem ele, não há o que ler.
            if not payload.notes:
                raise HTTPException(
                    422, "Não consegui ler este site. Confira o endereço ou conte com as suas palavras.",
                ) from exc
        else:
            parts.append(f"Site ({page.url}): {page.title}\n{page.text}")
    if payload.notes:
        parts.append(f"O que a pessoa escreveu:\n{payload.notes}" if parts else payload.notes)
    if not parts:
        raise HTTPException(422, "Cole o site ou conte o que a empresa faz.")
    source = "\n\n".join(parts)
    return with_ai(conn, user, "equilibrado", None, "suggest", lambda provider: company.draft(provider, source, payload.sells))


@router.get("/team")
def suggested_team(conn: DB, user: CurrentUser) -> list[company.Suggestion]:
    with conn.transaction():
        taken = {row["name"].casefold() for row in conn.execute(
            "SELECT name FROM bots WHERE company_id = %s AND user_id = %s", (user.company_id, user.id),
        ).fetchall()}
        return company.suggest_team(company.load(conn, user.company_id), taken)


@router.get("/tools")
def suggested_tools(conn: DB, user: CurrentUser) -> list[str]:
    """Pela ficha do espaço aberto, que pode ser de outro ramo."""
    with conn.transaction():
        return company.suggest_tools(company.load_for(conn, user.company_id, user.id))


class TeamInput(Payload):
    bots: Annotated[list[BotInput], Field(min_length=1, max_length=TEAM_MAX)]
    # A mesma chave devolve a equipe já criada, em vez de criar outra.
    idempotency_key: Annotated[str, StringConstraints(strip_whitespace=True, min_length=8, max_length=300)] | None = None


@router.post("/team", status_code=201)
def create_team(payload: TeamInput, conn: DB, user: CurrentUser, response: Response) -> list[Bot]:
    """Todos ou nenhum: se um nome repete ou o plano não comporta, nenhum bot é criado."""
    install = (user.company_id, user.id, payload.idempotency_key)
    with conn.transaction():
        if payload.idempotency_key:
            # O segundo pedido igual espera aqui o primeiro terminar.
            created = conn.execute(
                """INSERT INTO team_installs (company_id, user_id, idempotency_key) VALUES (%s, %s, %s)
                   ON CONFLICT DO NOTHING RETURNING 1""", install).fetchone()
            if created is None:
                response.status_code = 200
                return [Bot(**row) for row in conn.execute(
                    f"""SELECT {BOT_COLUMNS} FROM bots WHERE company_id = %s AND user_id = %s AND id = ANY(
                            SELECT unnest(bots) FROM team_installs
                            WHERE company_id = %s AND user_id = %s AND idempotency_key = %s)
                        ORDER BY created_at, name""", (user.company_id, user.id, *install)).fetchall()]
        bots = [first_steps.greet(conn, insert_bot(item, conn, user)) for item in payload.bots]
        if payload.idempotency_key:
            conn.execute(
                """UPDATE team_installs SET bots = %s
                   WHERE company_id = %s AND user_id = %s AND idempotency_key = %s""",
                ([bot.id for bot in bots], *install))
        events.emit(conn, user.company_id, user.person_id or user.id, "team_hatched", bots=len(bots))
        return bots


Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


class CustomerMessage(Payload):
    bot_id: BotId
    message: Text
    note: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] = ""


def bot_profile(conn: Connection, user: User, bot_id: UUID) -> BotProfile:
    row = conn.execute(
        """SELECT name, instructions, focus, tone, model_tier, skills FROM bots
           WHERE id = %s AND company_id = %s AND user_id = %s""",
        (bot_id, user.company_id, user.id),
    ).fetchone()
    if row is None:
        raise HTTPException(404, "Bot não encontrado.")
    return BotProfile(**row)


@router.post("/first-reply")
def first_reply(payload: CustomerMessage, conn: DB, user: CurrentUser) -> dict:
    """O bot responde a uma mensagem colada, com a ficha da empresa. Nada é enviado ao cliente."""
    with conn.transaction():
        profile = bot_profile(conn, user, payload.bot_id).with_skills()
        card = company.text(company.load_for(conn, user.company_id, user.id))
    context = DraftContext(
        bot=profile, url="", title="Mensagem de cliente", text=payload.message, note=payload.note, company=card,
    )
    result = with_ai(
        conn, user, profile.model_tier, payload.bot_id, "suggest", lambda provider: provider.draft_reply(context),
    )
    return {"summary": result.summary, "draft": result.draft}


class ApprovedReply(Payload):
    bot_id: BotId
    message: Text
    draft: Text
    # A pessoa mexeu no texto antes de aprovar.
    edited: bool = False


@router.post("/first-reply/keep", status_code=204)
def keep_reply(payload: ApprovedReply, conn: DB, user: CurrentUser) -> Response:
    """Guarda a resposta aprovada na conversa do bot, como exemplo do jeito certo de responder."""
    with conn.transaction():
        profile = bot_profile(conn, user, payload.bot_id)
        conversation_id = conversation_for(conn, user, payload.bot_id)
        conn.execute(
            "INSERT INTO messages (conversation_id, role, content) VALUES (%s, 'user', %s)",
            (conversation_id, f"Um cliente escreveu: “{payload.message}” Como respondo?"),
        )
        post(conn, conversation_id, payload.draft, profile.name)
        events.emit(conn, user.company_id, user.id, "draft_edited" if payload.edited else "draft_approved",
                    payload.bot_id, first_access=True)
    return Response(status_code=204)
