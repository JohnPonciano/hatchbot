"""Baixar um arquivo da conversa em outro formato: o texto em PDF ou Word, a tabela em Excel."""

import csv
import logging
import re
from pathlib import Path
from typing import Literal
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, HTTPException, Response

from . import attachments, office
from .api import DB, CurrentUser

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/attachments")
MAX_TEXT = 300_000
EXPORTS = {
    ".md": {"pdf", "docx"}, ".markdown": {"pdf", "docx"}, ".txt": {"pdf", "docx"},
    ".csv": {"xlsx"}, ".tsv": {"xlsx"},
}


def decode(data: bytes) -> str:
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", "replace")


def table(text: str) -> list[list[str]]:
    # Vírgula dentro de aspas faz parte do nome da coluna, não separa.
    head = re.sub(r'"[^"]*"', "", text.split("\n", 1)[0])
    delimiter = max((",", ";", "\t"), key=head.count)
    rows = list(csv.reader(text.splitlines(keepends=True), delimiter=delimiter))
    if len(rows) > office.MAX_ROWS or max(map(len, rows), default=0) > office.MAX_COLUMNS:
        raise HTTPException(422, "A tabela é grande demais para virar Excel. Baixe o arquivo original.")
    return rows


@router.get("/{attachment_id}/export")
def export(attachment_id: UUID, format: Literal["pdf", "docx", "xlsx"], conn: DB, user: CurrentUser) -> Response:
    try:
        with conn.transaction():
            [row] = attachments.owned(conn, user.company_id, user.id, [attachment_id])
    except attachments.AttachmentError as exc:
        raise HTTPException(404, str(exc)) from exc
    if format not in EXPORTS.get(Path(row["name"]).suffix.lower(), set()):
        raise HTTPException(422, "Este arquivo não pode ser baixado nesse formato.")
    text = decode(bytes(row["data"]))
    if len(text) > MAX_TEXT and format != "xlsx":
        raise HTTPException(422, "O texto é grande demais para converter. Baixe o arquivo original.")
    try:
        sheets = [{"name": Path(row["name"]).stem, "rows": table(text)}] if format == "xlsx" else []
        data, mime = office.build(format, "" if sheets else text, sheets)
    except (office.OfficeError, csv.Error) as exc:
        logger.warning("Exportação falhou: %s", type(exc).__name__)
        raise HTTPException(422, "Não consegui converter este arquivo. Baixe o original.") from exc
    name = quote(office.file_name(row["name"], format), safe="")
    return Response(data, media_type=mime, headers={
        "Content-Disposition": f"attachment; filename*=UTF-8''{name}", "X-Content-Type-Options": "nosniff"})
