"""As fichas da empresa: a principal e as que ela criou para outra marca ou negócio.

Cada espaço usa uma ficha. Os bots pessoais e os espaços sem escolha usam a principal, que aqui tem id nulo.
"""

from uuid import UUID

from fastapi import APIRouter, HTTPException, Response
from psycopg.types.json import Jsonb

from . import company
from .api import DB, CurrentUser, WorkspaceAdmin
from .enterprise import audit

# Em spaces.PERSONAL: quem lê e edita é a pessoa, esteja ela em qual espaço estiver.
router = APIRouter(prefix="/api/company/profiles")
CARDS_MAX = 20
NOT_FOUND = "Ficha não encontrada."


def named(profile: company.CompanyProfile) -> company.CompanyProfile:
    if not profile.name:
        raise HTTPException(422, "Diga o nome da empresa.")
    return profile


@router.get("")
def list_cards(conn: DB, user: CurrentUser) -> dict:
    admin = user.role == "admin"
    with conn.transaction():
        main = company.load(conn, user.company_id)
        extra = conn.execute(
            "SELECT id, profile FROM company_cards WHERE company_id = %s ORDER BY created_at, id", (user.company_id,),
        ).fetchall()
        spaces = conn.execute(
            """SELECT t.id, t.name, t.card_id, t.card_chosen FROM team_spaces t WHERE t.company_id = %s AND (%s OR EXISTS (
                   SELECT 1 FROM team_space_members m WHERE m.space_id = t.id AND m.user_id = %s)) ORDER BY lower(t.name)""",
            (user.company_id, admin, user.id)).fetchall()
    # Ficha salva antes de um campo existir: sai completa, com o campo vazio.
    cards = [{"id": None, "profile": main},
             *({"id": row["id"], "profile": company.CompanyProfile(**row["profile"])} for row in extra)]
    return {"can_edit": admin, "cards": [
        {**card, "spaces": [{"id": space["id"], "name": space["name"]} for space in spaces
                            if space["card_chosen"] and space["card_id"] == card["id"]]}
        for card in cards]}


@router.post("", status_code=201)
def add_card(payload: company.CompanyProfile, conn: DB, user: WorkspaceAdmin) -> dict:
    named(payload)
    with conn.transaction():
        conn.execute("SELECT 1 FROM companies WHERE id = %s FOR UPDATE", (user.company_id,))
        count = conn.execute("SELECT count(*) AS n FROM company_cards WHERE company_id = %s", (user.company_id,)).fetchone()
        assert count is not None
        if count["n"] >= CARDS_MAX:
            raise HTTPException(409, f"Dá para ter até {CARDS_MAX} fichas além da principal.")
        row = conn.execute(
            "INSERT INTO company_cards (company_id, profile, updated_by) VALUES (%s, %s, %s) RETURNING id",
            (user.company_id, Jsonb(payload.model_dump()), user.id)).fetchone()
        assert row is not None
        audit(conn, user.company_id, user.id, "company.profile", payload.name)
    return {"id": row["id"]}


@router.put("/{card_id}", status_code=204)
def edit_card(card_id: UUID, payload: company.CompanyProfile, conn: DB, user: WorkspaceAdmin) -> Response:
    named(payload)
    with conn.transaction():
        row = conn.execute(
            """UPDATE company_cards SET profile = %s, updated_by = %s, updated_at = clock_timestamp()
               WHERE id = %s AND company_id = %s RETURNING id""",
            (Jsonb(payload.model_dump()), user.id, card_id, user.company_id)).fetchone()
        if row is None:
            raise HTTPException(404, NOT_FOUND)
        audit(conn, user.company_id, user.id, "company.profile", payload.name)
    return Response(status_code=204)


@router.delete("/{card_id}", status_code=204)
def delete_card(card_id: UUID, conn: DB, user: WorkspaceAdmin) -> Response:
    with conn.transaction():
        row = conn.execute("SELECT profile FROM company_cards WHERE id = %s AND company_id = %s FOR UPDATE",
                           (card_id, user.company_id)).fetchone()
        if row is None:
            raise HTTPException(404, NOT_FOUND)
        space = conn.execute("SELECT name FROM team_spaces WHERE card_id = %s AND company_id = %s LIMIT 1",
                             (card_id, user.company_id)).fetchone()
        if space:
            # Sem ela, os bots do espaço passariam a falar pela empresa principal sem ninguém perceber.
            raise HTTPException(409, f"O espaço {space['name']} usa esta ficha. Apague o espaço antes.")
        conn.execute("DELETE FROM company_cards WHERE id = %s AND company_id = %s", (card_id, user.company_id))
        audit(conn, user.company_id, user.id, "company.profile_deleted", row["profile"]["name"])
    return Response(status_code=204)
