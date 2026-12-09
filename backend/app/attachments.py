import base64
import io
import logging
from dataclasses import dataclass
from pathlib import PurePosixPath
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile

from PIL import Image
from pypdf import PdfReader
from pypdf.errors import PyPdfError

MAX_FILES = 3
MAX_BYTES = 5 * 1024 * 1024
MAX_TEXT = 8_000
MAX_PIXELS = 24_000_000
MAX_DOCX_XML = 2 * 1024 * 1024
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
IMAGES = {".png": ("PNG", "image/png"), ".jpg": ("JPEG", "image/jpeg"),
          ".jpeg": ("JPEG", "image/jpeg"), ".webp": ("WEBP", "image/webp")}
logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Attachment:
    name: str
    mime_type: str
    data: bytes
    text: str | None = None

    @property
    def is_image(self) -> bool:
        return self.mime_type.startswith("image/")

    def inline_data(self) -> str:
        return base64.b64encode(self.data).decode("ascii")


def pdf_text(data: bytes) -> str:
    if not data.startswith(b"%PDF-"):
        raise ValueError
    reader = PdfReader(io.BytesIO(data))
    if reader.is_encrypted:
        raise ValueError
    # Anexos longos entram no contexto como excertos limitados.
    pages = []
    remaining = MAX_TEXT
    for page in reader.pages[:20]:
        text = (page.extract_text() or "")[:remaining]
        pages.append(text)
        remaining -= len(text) + 1
        if remaining <= 0:
            break
    return "\n".join(pages).strip()[:MAX_TEXT]


def docx_text(data: bytes) -> str:
    with ZipFile(io.BytesIO(data)) as archive:
        document = archive.getinfo("word/document.xml")
        if document.file_size > MAX_DOCX_XML:
            raise ValueError
        root = ElementTree.fromstring(archive.read(document))
    namespace = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    if root.tag != namespace + "document":
        raise ValueError
    return "\n".join(
        "".join(node.text or "" for node in paragraph.iter(namespace + "t"))
        for paragraph in root.iter(namespace + "p")
    ).strip()[:MAX_TEXT]


def prepare_attachment(filename: str, data: bytes) -> Attachment:
    basename = PurePosixPath(filename.replace("\\", "/")).name
    name = "".join(char for char in basename if char.isprintable()).strip()
    if not name or len(name) > 180 or not data:
        raise ValueError("Envie um arquivo não vazio com um nome de até 180 caracteres.")
    suffix = PurePosixPath(name).suffix.lower()
    try:
        if suffix in IMAGES:
            format_name, mime_type = IMAGES[suffix]
            with Image.open(io.BytesIO(data), formats=[format_name]) as image:
                if image.width * image.height > MAX_PIXELS:
                    raise ValueError
                image.verify()
            return Attachment(name, mime_type, data)
        if suffix == ".pdf":
            return Attachment(name, "application/pdf", data, pdf_text(data))
        if suffix == ".docx":
            return Attachment(name, DOCX, data, docx_text(data))
        if suffix in {".txt", ".csv", ".md"}:
            text = data.decode("utf-8-sig")[:MAX_TEXT].strip()
            return Attachment(name, "text/plain", data, text)
    except (ValueError, OSError, KeyError, NotImplementedError, RuntimeError, RecursionError,
            BadZipFile, ElementTree.ParseError, PyPdfError, Image.DecompressionBombError) as exc:
        logger.info("Anexo inválido (%s).", type(exc).__name__)
        raise ValueError(
            f'Não foi possível abrir "{name}". Confira o formato, o conteúdo e se há senha.'
        ) from None
    raise ValueError("Use PNG, JPG, WebP, PDF, DOCX, TXT, CSV ou Markdown.")
