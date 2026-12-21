"""Fotos e arquivos enviados no chat. O texto dos arquivos e as imagens entram no contexto da IA."""

import base64
import io
import logging
from collections.abc import Sequence
from pathlib import Path
from uuid import UUID

from pydantic import BaseModel

from . import miaobi, office, python_sandbox
from .db import Connection
from .providers import AttachmentText, FileContent, ImageInput, MakeFile

logger = logging.getLogger(__name__)

MAX_BYTES = 10 * 1024 * 1024
MAX_PER_MESSAGE = 6
# Quanto texto de cada arquivo vai para a IA: o bastante para ler uma planilha ou um contrato
# sem estourar a janela de contexto de modelos locais.
TEXT_LIMIT = 12_000
# Arquivos de mensagens anteriores entram mais curtos: até três deles vão junto de cada pedido.
RECENT_LIMIT = 8_000
IMAGE_TYPES = {"image/png", "image/jpeg", "image/webp", "image/gif"}
TEXT_TYPES = {
    "text/plain",
    "text/csv",
    "text/markdown",
    "text/html",
    "text/xml",
    "application/json",
    "application/xml",
    "text/tab-separated-values",
}
PDF = "application/pdf"
TEXT_SUFFIXES = {".txt", ".csv", ".md", ".json", ".xml", ".tsv", ".log", ".html", ".htm"}
CUT = "\n[… arquivo cortado: só os primeiros {} mil caracteres]"


class AttachmentError(Exception):
    pass


class AttachmentInfo(BaseModel):
    id: UUID
    name: str
    mime: str
    size: int


def clean_name(raw: str) -> str:
    name = "".join(char for char in raw.replace("\\", "/").split("/")[-1] if char.isprintable())
    return name.strip()[:200] or "arquivo"


def kind_of(name: str, mime: str) -> str:
    mime = mime.split(";")[0].strip().lower()
    if mime in IMAGE_TYPES:
        return mime
    if mime == PDF or name.lower().endswith(".pdf"):
        return PDF
    try:
        office_type = office.office_mime(name, mime)
    except office.OfficeError as exc:
        raise AttachmentError(str(exc)) from exc
    if office_type:
        return office_type
    if mime in TEXT_TYPES or mime.startswith("text/"):
        return mime
    suffix = "." + name.lower().rsplit(".", 1)[-1] if "." in name else ""
    if suffix in TEXT_SUFFIXES:
        return "text/csv" if suffix == ".csv" else "text/plain"
    raise AttachmentError(
        "Envie imagens (PNG, JPG, WEBP, GIF), PDF, documentos e planilhas (Word, Excel, "
        "PowerPoint, LibreOffice, CSV) ou arquivos de texto."
    )


def cut(text: str, limit: int = TEXT_LIMIT) -> str:
    return text if len(text) <= limit else text[:limit] + CUT.format(limit // 1000)


def extract_text(mime: str, data: bytes) -> str | None:
    if mime in IMAGE_TYPES:
        return None
    if mime in office.OFFICE_TYPES:
        try:
            return office.read_text(mime, data, TEXT_LIMIT)
        except office.OfficeError as exc:
            raise AttachmentError(str(exc)) from exc
        except Exception:  # noqa: BLE001 - arquivo quebrado ou protegido por senha.
            logger.warning("Não consegui ler o arquivo de escritório enviado", exc_info=True)
            return ""
    if mime == PDF:
        try:
            from pypdf import PdfReader

            reader = PdfReader(io.BytesIO(data))
            pages = []
            total = 0
            for page in reader.pages:
                text = page.extract_text() or ""
                pages.append(text)
                total += len(text)
                if total > TEXT_LIMIT:
                    break
            return cut("\n".join(pages))
        except Exception:  # noqa: BLE001 - PDF quebrado ou protegido: segue sem o texto.
            logger.warning("Não consegui ler o PDF enviado", exc_info=True)
            return ""
    return cut(data.decode("utf-8-sig", errors="replace"))


def image_signature_ok(mime: str, data: bytes) -> bool:
    """O MIME declarado bate com os primeiros bytes? Texto arbitrário como PNG não entra."""
    if mime == "image/png":
        return data.startswith(b"\x89PNG\r\n\x1a\n")
    if mime == "image/jpeg":
        return data.startswith(b"\xff\xd8\xff")
    if mime == "image/gif":
        return data.startswith((b"GIF87a", b"GIF89a"))
    if mime == "image/webp":
        return len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    return False


def save(
    conn: Connection, company_id: UUID, user_id: UUID, name: str, mime: str, data: bytes
) -> AttachmentInfo:
    if not data:
        raise AttachmentError("O arquivo está vazio.")
    if len(data) > MAX_BYTES:
        raise AttachmentError("O arquivo passa de 10 MB.")
    name = clean_name(name)
    mime = kind_of(name, mime)
    if mime in IMAGE_TYPES and not image_signature_ok(mime, data):
        raise AttachmentError("A imagem enviada está quebrada ou não é uma imagem de verdade.")
    row = conn.execute(
        """INSERT INTO attachments (company_id, user_id, name, mime, size, data, text_content)
           VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING id, name, mime, size""",
        (company_id, user_id, name, mime, len(data), data, extract_text(mime, data)),
    ).fetchone()
    assert row is not None
    return AttachmentInfo(**row)


def owned(
    conn: Connection, company_id: UUID, user_id: UUID, ids: Sequence[UUID]
) -> list[dict]:
    """Anexos da própria pessoa, na ordem pedida. Qualquer id de outra pessoa é recusado."""
    if not ids:
        return []
    rows = conn.execute(
        """SELECT id, name, mime, size, data, text_content FROM attachments
           WHERE company_id = %s AND user_id = %s AND id = ANY(%s)""",
        (company_id, user_id, list(ids)),
    ).fetchall()
    found = {row["id"]: row for row in rows}
    if len(found) != len(set(ids)):
        raise AttachmentError("Um dos anexos não foi encontrado.")
    return [found[attachment_id] for attachment_id in ids]


def for_context(rows: Sequence[dict]) -> tuple[list[AttachmentText], list[ImageInput]]:
    texts: list[AttachmentText] = []
    images: list[ImageInput] = []
    for row in rows:
        texts.append(AttachmentText(name=row["name"], mime=row["mime"], text=row["text_content"]))
        if row["mime"] in IMAGE_TYPES:
            images.append(
                ImageInput(
                    name=row["name"],
                    mime=row["mime"],
                    data=base64.b64encode(bytes(row["data"])).decode(),
                )
            )
    return texts, images


def for_sandbox(rows: Sequence[dict]) -> list[python_sandbox.SandboxFile]:
    return [python_sandbox.SandboxFile(name=row["name"], data=bytes(row["data"])) for row in rows]


def deliver_artifacts(
    conn: Connection, company_id: UUID, conversation_id: UUID,
    artifacts: list[python_sandbox.SandboxFile], bot_name: str,
) -> str:
    from .actions import post

    items = save_artifacts(conn, company_id, conversation_id, artifacts)
    text = f"Arquivo pronto: {items[0]['name']}." if len(items) == 1 else "Arquivos prontos para baixar."
    post(conn, conversation_id, text, bot_name, "text", {"attachments": items})
    return text


def save_artifacts(
    conn: Connection, company_id: UUID, conversation_id: UUID, artifacts: list[python_sandbox.SandboxFile],
) -> list[dict]:
    owner = conn.execute(
        "SELECT user_id FROM conversations WHERE id = %s AND company_id = %s",
        (conversation_id, company_id),
    ).fetchone()
    assert owner is not None
    items = []
    for artifact in artifacts:
        mime = python_sandbox.MIME_TYPES[Path(artifact.name).suffix.lower()]
        info = save(conn, company_id, owner["user_id"], artifact.name, mime, artifact.data)
        items.append(info.model_dump(mode="json"))
    return items


def public(rows: Sequence[dict]) -> list[dict]:
    return [
        {"id": str(row["id"]), "name": row["name"], "mime": row["mime"], "size": row["size"]}
        for row in rows
    ]


LIBRARY_KINDS = {
    "image": "a.mime LIKE 'image/%'",
    "doc": "a.name ~* '\\.(pdf|docx?|odt)$'",
    "sheet": "a.name ~* '\\.(xlsx?|ods|csv|tsv)$'",
    "slides": "a.name ~* '\\.(pptx?|odp)$'",
    "media": "a.mime LIKE 'audio/%' OR a.mime LIKE 'video/%'",
    "text": "a.mime LIKE 'text/%' OR a.name ~* '\\.(md|json|xml|log|py|html?|txt)$'",
}


def library(
    conn: Connection, company_id: UUID, user_id: UUID, *,
    query: str = "", kind: str = "", limit: int = 60, offset: int = 0,
) -> dict:
    """Biblioteca da pessoa: todo arquivo enviado ou gerado, com origem e bot da conversa."""
    conditions = ["a.company_id = %s", "a.user_id = %s"]
    params: list = [company_id, user_id]
    if query.strip():
        conditions.append("a.name ILIKE %s")
        params.append(f"%{query.strip()[:120]}%")
    if kind in LIBRARY_KINDS:
        conditions.append(LIBRARY_KINDS[kind])
    origin_role = {"generated": "assistant", "sent": "user"}.get(kind)
    latest = """LEFT JOIN LATERAL (
        SELECT m.role, b.name AS bot_name FROM messages m
        JOIN conversations c ON c.id = m.conversation_id
        LEFT JOIN bots b ON b.id = c.bot_id
        WHERE c.company_id = %s AND c.user_id = %s
          AND EXISTS (
              SELECT 1 FROM jsonb_array_elements(
                  CASE WHEN jsonb_typeof(m.payload->'attachments') = 'array'
                       THEN m.payload->'attachments' ELSE '[]'::jsonb END
              ) el WHERE el->>'id' = a.id::text
          )
        ORDER BY m.id DESC LIMIT 1
    ) latest ON true"""
    base_where = " AND ".join(conditions)
    where = base_where
    count_where = base_where
    count_params = list(params)
    if origin_role:
        where += " AND latest.role = %s"
        count_where = base_where + """ AND EXISTS (
            SELECT 1 FROM messages m JOIN conversations c ON c.id = m.conversation_id
            WHERE c.company_id = %s AND c.user_id = %s AND m.role = %s
              AND EXISTS (
                  SELECT 1 FROM jsonb_array_elements(
                      CASE WHEN jsonb_typeof(m.payload->'attachments') = 'array'
                           THEN m.payload->'attachments' ELSE '[]'::jsonb END
                  ) el WHERE el->>'id' = a.id::text
              ))"""
        count_params = [*params, company_id, user_id, origin_role]
    total_row = conn.execute(
        f"SELECT count(*) AS n FROM attachments a WHERE {count_where}", count_params,
    ).fetchone()
    rows = conn.execute(
        f"""SELECT a.id, a.name, a.mime, a.size, a.created_at,
                   latest.role AS origin_role, latest.bot_name
            FROM attachments a {latest}
            WHERE {where}
            ORDER BY a.created_at DESC, a.id DESC LIMIT %s OFFSET %s""",
        # Ordem textual dos placeholders: lateral (empresa, pessoa) antes do WHERE.
        [company_id, user_id, *params, *([origin_role] if origin_role else []), limit, offset],
    ).fetchall()
    return {
        "items": [
            {
                "id": str(row["id"]), "name": row["name"], "mime": row["mime"],
                "size": row["size"], "created_at": row["created_at"].isoformat(),
                "origin": (
                    "generated" if row["origin_role"] == "assistant"
                    else "sent" if row["origin_role"] == "user" else None
                ),
                "bot_name": row["bot_name"],
            }
            for row in rows
        ],
        "total": int(total_row["n"]) if total_row else 0,
        "limit": limit,
        "offset": offset,
    }


def recent_files(
    conn: Connection, company_id: UUID, user_id: UUID, conversation_id: UUID, limit: int = 3,
    *, after_message_id: int = 0,
) -> list[AttachmentText]:
    """Os últimos arquivos (não imagens) que passaram pela conversa, para o bot ler ou editar."""
    rows = conn.execute(
        """SELECT a.id, a.name, a.mime, a.text_content
           FROM messages m
           CROSS JOIN LATERAL jsonb_array_elements(
               CASE WHEN jsonb_typeof(m.payload->'attachments') = 'array'
                    THEN m.payload->'attachments' ELSE '[]'::jsonb END
           ) WITH ORDINALITY AS item(value, position)
           JOIN attachments a ON a.id::text = item.value->>'id'
               AND a.company_id = %s AND a.user_id = %s
           WHERE m.conversation_id = %s AND m.id > %s AND a.text_content IS NOT NULL
           ORDER BY m.id DESC, item.position DESC LIMIT %s""",
        (company_id, user_id, conversation_id, after_message_id, limit),
    ).fetchall()
    return [
        AttachmentText(name=row["name"], mime=row["mime"], attachment_id=row["id"],
                       text=cut(row["text_content"], RECENT_LIMIT))
        for row in rows
    ]


def recent_for_sandbox(
    conn: Connection, company_id: UUID, conversation_id: UUID, recent: list[AttachmentText],
) -> list[python_sandbox.SandboxFile]:
    ids = list(dict.fromkeys(item.attachment_id for item in recent if item.attachment_id))
    if not ids:
        return []
    rows = conn.execute(
        """SELECT a.name, a.data FROM attachments a
           JOIN conversations c ON a.company_id = c.company_id AND a.user_id = c.user_id
           WHERE c.id = %s AND c.company_id = %s AND a.id = ANY(%s)
           ORDER BY array_position(%s::uuid[], a.id)""",
        (conversation_id, company_id, ids, ids),
    ).fetchall()
    available = python_sandbox.MAX_INPUT
    files = []
    for row in rows:
        if len(row["data"]) <= available:
            files.append(row)
            available -= len(row["data"])
    return for_sandbox(files)


def deliver(
    conn: Connection,
    company_id: UUID,
    conversation_id: UUID,
    decision: MakeFile,
    content: FileContent | str,
    bot_name: str,
) -> str:
    """Monta o arquivo que o bot escreveu, guarda como anexo da dona da conversa e posta no chat.

    content é o texto de erro quando a IA não conseguiu escrever o arquivo.
    """
    from .actions import post

    text, info = prepare_delivery(conn, company_id, conversation_id, decision, content)
    if info is None:
        post(conn, conversation_id, text, bot_name)
        return text
    post(conn, conversation_id, text, bot_name, "text", {"attachments": [info]})
    return f"{text} (arquivo {info['name']} entregue no chat)"


def prepare_delivery(
    conn: Connection, company_id: UUID, conversation_id: UUID, decision: MakeFile, content: FileContent | str,
) -> tuple[str, dict | None]:
    if isinstance(content, str):
        return content, None
    owner = conn.execute(
        "SELECT user_id FROM conversations WHERE id = %s", (conversation_id,)
    ).fetchone()
    assert owner is not None
    name = office.file_name(decision.name, decision.format)
    try:
        # Slides: se o motor Miaobi estiver configurado, tentamos ele; senão (ou se falhar),
        # a engine própria. try_generate devolve None quando não configurado/indisponível.
        external = miaobi.try_generate(content) if decision.format == "pptx" else None
        if external is not None:
            data, mime = external, office.PPTX
        else:
            data, mime = office.build(
                decision.format, content.text, [sheet.model_dump() for sheet in content.sheets],
                [slide.model_dump() for slide in content.slides],
            )
        info = save(conn, company_id, owner["user_id"], name, mime, data)
    except (office.OfficeError, AttachmentError) as exc:
        return f"Não consegui gerar {name}: {exc}", None
    except Exception:  # noqa: BLE001 - conteúdo que a biblioteca do formato recusou.
        logger.warning("Não consegui montar o arquivo %s", decision.format, exc_info=True)
        return f"Não consegui montar {name}. Tente pedir de novo com menos conteúdo.", None
    text = content.message.strip() or f"Pronto! Gerei {info.name}."
    return text, info.model_dump(mode="json")
