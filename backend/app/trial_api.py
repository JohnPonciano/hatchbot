"""Plataforma: situação do teste e do pagamento de cada empresa."""

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Response
from pydantic import AwareDatetime, Field, StringConstraints

from . import platform, trial
from .api import DB, Payload, PlatformAdmin

router = APIRouter(prefix="/api/platform/companies")


class BillingInput(Payload):
    status: Literal["trial", "active", "past_due", "cancelled"]
    # O corpo JSON traz a data como texto; o resto do Payload é estrito.
    trial_ends_at: Annotated[AwareDatetime, Field(strict=False)] | None = None
    # https:// vira botão. Sem dois-pontos é Pix copia e cola. Nenhum outro endereço passa.
    payment_link: Annotated[str, StringConstraints(
        strip_whitespace=True, max_length=1000, pattern=r"^(https://\S+|[^:\r\n]*)$")] = ""


@router.post("/{company_id}/billing", status_code=204)
def change_billing(company_id: UUID, payload: BillingInput, conn: DB, user: PlatformAdmin) -> Response:
    if company_id == user.home_company_id and payload.status == "cancelled":
        raise HTTPException(409, "Você não pode cancelar a sua própria empresa.")
    with conn.transaction():
        name = trial.change(conn, company_id, payload.status, payload.trial_ends_at, payload.payment_link)
        platform.audit(conn, user.id, company_id, "company.billing", f"{name}: {payload.status}")
    return Response(status_code=204)
