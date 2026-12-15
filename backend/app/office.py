"""Arquivos de escritório: ler o texto de Word, Excel, PowerPoint e LibreOffice, e gerar arquivos
novos (docx, xlsx, csv, pdf, pptx, md, txt) a partir do que o bot escreveu.

O texto que o bot escreve segue um markdown simples: # títulos, - listas, 1. listas numeradas,
**negrito** e tabelas com | coluna | coluna |. Planilhas vêm como linhas e colunas.
"""

import csv
import io
import os
import re
import zipfile
from collections.abc import Iterator, Sequence
from typing import Any

DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
PPTX = "application/vnd.openxmlformats-officedocument.presentationml.presentation"
ODT = "application/vnd.oasis.opendocument.text"
ODS = "application/vnd.oasis.opendocument.spreadsheet"
ODP = "application/vnd.oasis.opendocument.presentation"
PDF = "application/pdf"
CSV = "text/csv"
MARKDOWN = "text/markdown"
TEXT = "text/plain"
HTML = "text/html"

OFFICE_SUFFIXES = {
    ".docx": DOCX, ".xlsx": XLSX, ".xlsm": XLSX, ".pptx": PPTX,
    ".odt": ODT, ".ods": ODS, ".odp": ODP,
}
OFFICE_TYPES = set(OFFICE_SUFFIXES.values())
# Formatos antigos (binários) que não dá para ler direito: a pessoa salva no formato novo.
LEGACY_SUFFIXES = {".doc": ".docx", ".xls": ".xlsx", ".ppt": ".pptx"}

FORMATS = {
    "docx": DOCX, "xlsx": XLSX, "pptx": PPTX, "pdf": PDF, "csv": CSV, "md": MARKDOWN,
    "txt": TEXT, "html": HTML,
}

# Um docx ou xlsx de 10 MB pode descompactar em muito mais: acima disso é recusado antes de ler.
MAX_UNZIPPED = 150 * 1024 * 1024
MAX_ENTRIES = 5000
MAX_ROWS = 5000
MAX_COLUMNS = 60
MAX_SLIDES = 60
FONT_DIR = os.getenv("DOT_FONT_DIR", "/usr/share/fonts/truetype/dejavu")


class OfficeError(Exception):
    pass


def office_mime(name: str, mime: str) -> str | None:
    """O tipo de escritório do arquivo pelo nome ou pelo tipo que o navegador mandou."""
    suffix = "." + name.lower().rsplit(".", 1)[-1] if "." in name else ""
    if suffix in LEGACY_SUFFIXES:
        raise OfficeError(
            f"Arquivos {suffix} são do formato antigo do Office. Salve como "
            f"{LEGACY_SUFFIXES[suffix]} e envie de novo."
        )
    if suffix in OFFICE_SUFFIXES:
        return OFFICE_SUFFIXES[suffix]
    return mime if mime in OFFICE_TYPES else None


# ---------------------------------------------------------------- leitura


def safe_zip(data: bytes) -> zipfile.ZipFile:
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise OfficeError("O arquivo está corrompido ou não é do formato que o nome diz.") from exc
    entries = archive.infolist()
    if len(entries) > MAX_ENTRIES or sum(entry.file_size for entry in entries) > MAX_UNZIPPED:
        raise OfficeError("O arquivo descompactado é grande demais para ler.")
    return archive


def table_line(cells: Sequence[Any]) -> str:
    return " | ".join(" ".join(str(cell).split()) for cell in cells)


def csv_line(cells: Sequence[Any]) -> str:
    out = io.StringIO()
    csv.writer(out, lineterminator="").writerow(["" if cell is None else cell for cell in cells])
    return out.getvalue()


def limited(lines: Iterator[str], limit: int) -> str:
    """Junta as linhas até `limit` caracteres e avisa quando cortou, para o bot saber que falta
    coisa. Uma linha que não cabe inteira entra até onde couber (um parágrafo ou uma linha de
    planilha gigante não some do contexto)."""
    parts: list[str] = []
    total = 0  # tamanho do texto já juntado, com as quebras de linha
    for line in lines:
        separator = 1 if parts else 0
        if total + separator + len(line) > limit:
            room = limit - total - separator
            if room > 0:
                parts.append(line[:room])
            parts.append(f"[… arquivo cortado: só os primeiros {limit // 1000} mil caracteres]")
            break
        parts.append(line)
        total += separator + len(line)
    return "\n".join(parts)


def docx_lines(data: bytes) -> Iterator[str]:
    from docx import Document
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    safe_zip(data)
    document = Document(io.BytesIO(data))
    for element in document.element.body.iterchildren():
        tag = element.tag.rsplit("}", 1)[-1]
        if tag == "p":
            paragraph = Paragraph(element, document)
            text = paragraph.text.strip()
            if not text:
                continue
            style = (paragraph.style.name if paragraph.style is not None else "") or ""
            level = re.search(r"(\d)$", style)
            if style.startswith("Heading") or style.startswith("Título"):
                yield "#" * int(level.group(1) if level else 1) + " " + text
            elif style == "Title":
                yield "# " + text
            elif "List" in style or "Lista" in style:
                yield "- " + text
            else:
                yield text
        elif tag == "tbl":
            for row in Table(element, document).rows:
                yield "| " + table_line([cell.text for cell in row.cells]) + " |"


def xlsx_lines(data: bytes) -> Iterator[str]:
    """Cada aba como CSV. Vale o valor calculado que o Excel guardou; sem ele (arquivo gerado aqui
    ou por outro programa que não calcula), vai a própria fórmula, para não perder totais."""
    from itertools import zip_longest

    from openpyxl import load_workbook  # type: ignore[import-untyped]

    safe_zip(data)
    values = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    formulas = load_workbook(io.BytesIO(data), read_only=True, data_only=False)
    try:
        for sheet, source in zip(values.worksheets, formulas.worksheets):
            yield f"## Planilha: {sheet.title}"
            empty = 0
            rows = zip_longest(
                sheet.iter_rows(values_only=True), source.iter_rows(values_only=True), fillvalue=()
            )
            for count, (row, raw) in enumerate(rows):
                if count >= MAX_ROWS:
                    break
                cells = [
                    formula if value is None and isinstance(formula, str)
                    and formula.startswith("=") else value
                    for value, formula in zip_longest(
                        row[:MAX_COLUMNS], raw[:MAX_COLUMNS], fillvalue=None
                    )
                ]
                while cells and cells[-1] in (None, ""):
                    cells.pop()
                if not cells:
                    empty += 1
                    continue
                yield from [""] * min(empty, 1)
                empty = 0
                yield csv_line(cells)
    finally:
        values.close()
        formulas.close()


def pptx_lines(data: bytes) -> Iterator[str]:
    from pptx import Presentation

    safe_zip(data)
    deck = Presentation(io.BytesIO(data))
    for number, slide in enumerate(deck.slides, start=1):
        yield f"## Slide {number}"
        for shape in slide.shapes:
            if getattr(shape, "has_text_frame", False) and shape.has_text_frame:
                for paragraph in shape.text_frame.paragraphs:
                    text = "".join(run.text for run in paragraph.runs).strip()
                    if text:
                        yield ("  " * paragraph.level) + "- " + text
            if getattr(shape, "has_table", False) and shape.has_table:
                for row in shape.table.rows:
                    yield "| " + table_line([cell.text for cell in row.cells]) + " |"
        if slide.has_notes_slide:
            notes = slide.notes_slide.notes_text_frame.text.strip() if slide.notes_slide.notes_text_frame else ""
            if notes:
                yield f"Notas: {notes}"


ODF_TEXT = "urn:oasis:names:tc:opendocument:xmlns:text:1.0"
ODF_TABLE = "urn:oasis:names:tc:opendocument:xmlns:table:1.0"
ODF_DRAW = "urn:oasis:names:tc:opendocument:xmlns:drawing:1.0"


def odf_lines(data: bytes, mime: str) -> Iterator[str]:
    from defusedxml import ElementTree  # type: ignore[import-untyped]

    archive = safe_zip(data)
    try:
        root = ElementTree.fromstring(archive.read("content.xml"))
    except KeyError as exc:
        raise OfficeError("O arquivo do LibreOffice está sem conteúdo.") from exc

    def text_of(element: Any) -> str:
        return " ".join("".join(element.itertext()).split())

    if mime == ODS:
        for table in root.iter(f"{{{ODF_TABLE}}}table"):
            yield f"## Planilha: {table.get(f'{{{ODF_TABLE}}}name', '')}"
            for count, row in enumerate(table.iter(f"{{{ODF_TABLE}}}table-row")):
                if count >= MAX_ROWS:
                    break
                cells: list[str] = []
                for cell in row:
                    if not cell.tag.endswith("table-cell"):
                        continue
                    repeat = int(cell.get(f"{{{ODF_TABLE}}}number-columns-repeated", "1") or 1)
                    cells.extend([text_of(cell)] * min(repeat, MAX_COLUMNS))
                    if len(cells) >= MAX_COLUMNS:
                        break
                while cells and not cells[-1]:
                    cells.pop()
                if cells:
                    yield csv_line(cells[:MAX_COLUMNS])
        return
    if mime == ODP:
        for number, page in enumerate(root.iter(f"{{{ODF_DRAW}}}page"), start=1):
            yield f"## Slide {number}"
            for paragraph in page.iter(f"{{{ODF_TEXT}}}p"):
                text = text_of(paragraph)
                if text:
                    yield "- " + text
        return
    for element in root.iter():
        if element.tag == f"{{{ODF_TEXT}}}h":
            level = int(element.get(f"{{{ODF_TEXT}}}outline-level", "1") or 1)
            yield "#" * min(level, 6) + " " + text_of(element)
        elif element.tag == f"{{{ODF_TEXT}}}p":
            text = text_of(element)
            if text:
                yield text


def read_text(mime: str, data: bytes, limit: int) -> str:
    """Texto de um arquivo de escritório, cortado em `limit` caracteres."""
    readers = {DOCX: docx_lines, XLSX: xlsx_lines, PPTX: pptx_lines}
    if mime in readers:
        return limited(readers[mime](data), limit)
    if mime in (ODT, ODS, ODP):
        return limited(odf_lines(data, mime), limit)
    raise OfficeError("Formato de escritório desconhecido.")


# ---------------------------------------------------------------- geração

Cell = str | int | float | bool | None
TABLE_ROW = re.compile(r"^\s*\|(.*)\|\s*$")
TABLE_RULE = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$")
HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
BULLET = re.compile(r"^(\s*)[-*•]\s+(.*)$")
NUMBERED = re.compile(r"^(\s*)\d{1,3}[.)]\s+(.*)$")
BOLD = re.compile(r"\*\*(.+?)\*\*")
# Fórmulas que chamam programas ou buscam dados de fora não entram como fórmula, só como texto.
RISKY_FORMULA = re.compile(r"(?i)\||\b(cmd|powershell|mshta|dde|webservice|call|register|exec)\b")


def blocks(text: str) -> Iterator[tuple[str, Any]]:
    """O markdown do bot em blocos: ("heading", (nível, texto)), ("bullet", (nível, texto)),
    ("number", (nível, texto)), ("table", linhas), ("text", parágrafo) e ("break", None)."""
    lines = text.replace("\r\n", "\n").split("\n")
    index = 0
    paragraph: list[str] = []

    def flush() -> Iterator[tuple[str, Any]]:
        if paragraph:
            yield "text", " ".join(part.strip() for part in paragraph)
            paragraph.clear()

    while index < len(lines):
        line = lines[index]
        if TABLE_ROW.match(line):
            yield from flush()
            rows: list[list[str]] = []
            while index < len(lines) and TABLE_ROW.match(lines[index]):
                if not TABLE_RULE.match(lines[index]):
                    inner = TABLE_ROW.match(lines[index])
                    assert inner is not None
                    rows.append([cell.strip() for cell in inner.group(1).split("|")])
                index += 1
            if rows:
                yield "table", rows
            continue
        stripped = line.strip()
        heading = HEADING.match(stripped)
        bullet = BULLET.match(line)
        numbered = NUMBERED.match(line)
        if not stripped:
            yield from flush()
        elif stripped in ("---", "***", "___"):
            yield from flush()
            yield "break", None
        elif heading:
            yield from flush()
            yield "heading", (len(heading.group(1)), heading.group(2).strip())
        elif bullet:
            yield from flush()
            yield "bullet", (min(len(bullet.group(1)) // 2, 3), bullet.group(2).strip())
        elif numbered:
            yield from flush()
            yield "number", (min(len(numbered.group(1)) // 2, 3), numbered.group(2).strip())
        else:
            paragraph.append(line)
        index += 1
    yield from flush()


def plain(text: str) -> str:
    return BOLD.sub(r"\1", text)


def sheet_cell(value: Cell) -> Cell:
    if isinstance(value, str) and value.startswith("=") and RISKY_FORMULA.search(value):
        return "'" + value
    return value


def csv_safe(value: Cell) -> Cell:
    """Texto que começa com = + @ ou - vira fórmula ao abrir o CSV no Excel: vai com aspas simples."""
    if isinstance(value, str) and value[:1] in ("=", "+", "@", "\t", "\r") or (
        isinstance(value, str) and value.startswith("-") and not re.fullmatch(r"-[\d.,]+", value)
    ):
        return "'" + value
    return value


def sheet_title(raw: str, taken: set[str]) -> str:
    title = re.sub(r"[\[\]:*?/\\]", " ", raw).strip()[:31] or "Planilha"
    base, number = title, 2
    while title.casefold() in taken:
        suffix = f" {number}"
        title = base[: 31 - len(suffix)] + suffix
        number += 1
    taken.add(title.casefold())
    return title


def rows_of(sheet: dict[str, Any]) -> list[list[Cell]]:
    return [list(row[:MAX_COLUMNS]) for row in sheet.get("rows", [])[:MAX_ROWS]]


def build_xlsx(sheets: Sequence[dict[str, Any]], text: str) -> bytes:
    from openpyxl import Workbook  # type: ignore[import-untyped]
    from openpyxl.styles import Alignment, Font, PatternFill  # type: ignore[import-untyped]
    from openpyxl.utils import get_column_letter  # type: ignore[import-untyped]

    workbook = Workbook()
    workbook.remove(workbook.active)
    taken: set[str] = set()
    if not sheets:
        sheets = [{"name": "Planilha1", "rows": [row for kind, row in tables_in(text)]}]
    for sheet in sheets:
        worksheet = workbook.create_sheet(sheet_title(str(sheet.get("name") or "Planilha"), taken))
        rows = rows_of(sheet)
        widths: dict[int, int] = {}
        for row in rows:
            worksheet.append([sheet_cell(value) for value in row])
            for column, value in enumerate(row, start=1):
                widths[column] = max(widths.get(column, 0), len(str(value or "")))
        if rows:
            for cell in worksheet[1]:
                cell.font = Font(bold=True, color="FFFFFF")
                cell.fill = PatternFill("solid", fgColor="123E43")
                cell.alignment = Alignment(vertical="center", wrap_text=True)
            worksheet.row_dimensions[1].height = 24
            worksheet.auto_filter.ref = worksheet.dimensions
            worksheet.freeze_panes = "A2"
            for row_index in range(2, len(rows) + 1):
                for cell in worksheet[row_index]:
                    cell.alignment = Alignment(vertical="top", wrap_text=True)
                    if row_index % 2 == 0:
                        cell.fill = PatternFill("solid", fgColor="F0F6F4")
                if any(len(str(value or "")) > 65 for value in rows[row_index - 1]):
                    worksheet.row_dimensions[row_index].height = 36
        for column, width in widths.items():
            worksheet.column_dimensions[get_column_letter(column)].width = min(max(width + 2, 8), 60)
    out = io.BytesIO()
    workbook.save(out)
    return out.getvalue()


def tables_in(text: str) -> Iterator[tuple[str, list[Cell]]]:
    """As linhas da primeira tabela do texto, para planilhas pedidas só com markdown."""
    for kind, value in blocks(text):
        if kind == "table":
            for row in value:
                yield "row", row
            return


def build_csv(sheets: Sequence[dict[str, Any]], text: str) -> bytes:
    rows = rows_of(sheets[0]) if sheets else [row for _, row in tables_in(text)]
    if not rows and text.strip():
        return text.encode("utf-8-sig")
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\r\n")
    for row in rows:
        writer.writerow(["" if value is None else csv_safe(value) for value in row])
    # Com BOM: o Excel abre acentos certinho.
    return out.getvalue().encode("utf-8-sig")


def add_runs(paragraph: Any, text: str) -> None:
    parts = BOLD.split(text)
    for index, part in enumerate(parts):
        if part:
            run = paragraph.add_run(part)
            run.bold = index % 2 == 1


def build_docx(text: str, sheets: Sequence[dict[str, Any]]) -> bytes:
    from docx import Document

    from docx.shared import Pt, RGBColor

    document = Document()
    normal = document.styles["Normal"]
    normal.font.name = "Calibri"
    normal.font.size = Pt(11)
    normal.paragraph_format.space_after = Pt(8)
    for style, size, color in [("Title", 32, "102B35"), ("Heading 1", 22, "123E43"),
                               ("Heading 2", 16, "00796D"), ("Heading 3", 13, "123E43")]:
        heading = document.styles[style]
        heading.font.size = Pt(size)
        heading.font.color.rgb = RGBColor.from_string(color)
        heading.paragraph_format.keep_with_next = True
    for kind, value in blocks(text):
        if kind == "heading":
            level, content = value
            document.add_heading(plain(content), level=0 if level == 1 and not document.paragraphs else min(level, 4))
        elif kind in ("bullet", "number"):
            level, content = value
            style = "List Bullet" if kind == "bullet" else "List Number"
            if level:
                style += f" {min(level + 1, 3)}"
            add_runs(document.add_paragraph(style=style), content)
        elif kind == "table":
            docx_table(document, value)
        elif kind == "break":
            document.add_page_break()
        else:
            add_runs(document.add_paragraph(), value)
    for sheet in sheets:
        if sheet.get("name"):
            document.add_heading(str(sheet["name"]), level=2)
        docx_table(document, rows_of(sheet))
    out = io.BytesIO()
    document.save(out)
    return out.getvalue()


def docx_table(document: Any, rows: Sequence[Sequence[Cell]]) -> None:
    if not rows:
        return
    width = max(len(row) for row in rows)
    table = document.add_table(rows=0, cols=width)
    table.style = "Table Grid"
    for number, row in enumerate(rows):
        cells = table.add_row().cells
        for column, value in enumerate(row):
            cells[column].text = "" if value is None else plain(str(value))
            if number == 0:
                for run in cells[column].paragraphs[0].runs:
                    run.bold = True


def pdf_fonts(pdf: Any) -> str:
    regular = os.path.join(FONT_DIR, "DejaVuSans.ttf")
    if not os.path.exists(regular):
        return "Helvetica"
    bold = os.path.join(FONT_DIR, "DejaVuSans-Bold.ttf")
    italic = os.path.join(FONT_DIR, "DejaVuSans-Oblique.ttf")
    pdf.add_font("Texto", "", regular)
    pdf.add_font("Texto", "B", bold if os.path.exists(bold) else regular)
    pdf.add_font("Texto", "I", italic if os.path.exists(italic) else regular)
    pdf.add_font("Texto", "BI", bold if os.path.exists(bold) else regular)
    return "Texto"


def build_pdf(text: str, sheets: Sequence[dict[str, Any]]) -> bytes:
    from fpdf import FPDF
    from fpdf.enums import XPos, YPos

    pdf = FPDF(format="A4")
    pdf.set_auto_page_break(auto=True, margin=18)
    pdf.set_margins(18, 18, 18)
    family = pdf_fonts(pdf)
    unicode_font = family != "Helvetica"

    def fit(value: str) -> str:
        # Sem a fonte DejaVu, só cabe latin-1: o resto vira "?" em vez de quebrar o arquivo.
        return value if unicode_font else value.encode("latin-1", "replace").decode("latin-1")

    def write(content: str, size: float = 11, indent: float = 0, prefix: str = "") -> None:
        pdf.set_text_color(30, 45, 50)
        pdf.set_font(family, "", size)
        pdf.set_x(pdf.l_margin + indent)
        pdf.multi_cell(0, size * 0.55, fit(prefix + content.replace("__", "_")), markdown=True,
                       new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    def table(rows: Sequence[Sequence[Cell]]) -> None:
        if not rows:
            return
        width = max(len(row) for row in rows)
        pdf.set_text_color(30, 45, 50)
        pdf.set_font(family, "", 9)
        with pdf.table(first_row_as_headings=True, line_height=5) as grid:
            for row in rows:
                out = grid.row()
                for column in range(width):
                    value = row[column] if column < len(row) else ""
                    out.cell(fit(plain("" if value is None else str(value))))
        pdf.ln(3)

    pdf.add_page()
    counter = 0
    for kind, value in blocks(text):
        if kind == "heading":
            level, content = value
            pdf.ln(2)
            pdf.set_text_color(*((16, 43, 53) if level == 1 else (0, 105, 94)))
            pdf.set_font(family, "B", {1: 24, 2: 16, 3: 13}.get(level, 12))
            pdf.multi_cell(0, 8, fit(plain(content)), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
            pdf.ln(1)
            counter = 0
        elif kind == "bullet":
            level, content = value
            write(content, indent=4 + level * 6, prefix="• ")
        elif kind == "number":
            level, content = value
            counter += 1
            write(content, indent=4 + level * 6, prefix=f"{counter}. ")
        elif kind == "table":
            table(value)
        elif kind == "break":
            pdf.add_page()
        else:
            write(value)
            pdf.ln(2)
            counter = 0
    for sheet in sheets:
        if sheet.get("name"):
            pdf.set_text_color(0, 105, 94)
            pdf.set_font(family, "B", 13)
            pdf.multi_cell(0, 8, fit(str(sheet["name"])), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        table(rows_of(sheet))
    return bytes(pdf.output())


def build_pptx(text: str) -> bytes:
    from pptx import Presentation
    from pptx.dml.color import RGBColor
    from pptx.enum.shapes import MSO_SHAPE
    from pptx.enum.text import MSO_ANCHOR, MSO_AUTO_SIZE
    from pptx.util import Inches, Pt

    deck = Presentation()
    slides: list[tuple[str, list[tuple[int, str]]]] = []
    for kind, value in blocks(text):
        if kind == "heading" or (kind == "break" and slides):
            if kind == "heading":
                slides.append((plain(value[1]), []))
            continue
        if not slides:
            slides.append(("", []))
        if kind in ("bullet", "number"):
            slides[-1][1].append((value[0], plain(value[1])))
        elif kind == "table":
            slides[-1][1].extend((0, table_line(row)) for row in value)
        elif kind == "text":
            slides[-1][1].append((0, plain(value)))
    deck.slide_width, deck.slide_height = Inches(40 / 3), Inches(7.5)
    ink, paper, teal, mint = "102B35", "F6F5EF", "00796D", "9CF2CD"

    def shape(x: float, y: float, w: float, h: float, color: str, circle: bool = False) -> None:
        kind = MSO_SHAPE.OVAL if circle else MSO_SHAPE.RECTANGLE
        obj = slide.shapes.add_shape(kind, Inches(x), Inches(y), Inches(w), Inches(h))
        obj.fill.solid()
        obj.fill.fore_color.rgb = RGBColor.from_string(color)
        obj.line.fill.background()
        obj.shadow.inherit = False

    def label(x: float, y: float, w: float, h: float, text: str, size: int,
              color: str, bold: bool = False) -> None:
        box = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
        frame = box.text_frame
        frame.margin_left = frame.margin_right = frame.margin_top = frame.margin_bottom = 0
        frame.word_wrap = True
        frame.vertical_anchor = MSO_ANCHOR.MIDDLE
        frame.auto_size = MSO_AUTO_SIZE.TEXT_TO_FIT_SHAPE
        frame.text = text
        for para in frame.paragraphs:
            para.font.name = "Calibri"
            para.font.size = Pt(size)
            para.font.bold = bold
            para.font.color.rgb = RGBColor.from_string(color)

    pages = [(title, items[i:i + 6]) for title, items in slides
             for i in range(0, max(1, len(items)), 6)]
    if len(pages) > MAX_SLIDES:
        raise OfficeError(f"Divida a apresentação em até {MAX_SLIDES} slides.")
    for number, (title, items) in enumerate(pages, 1):
        cover = number == 1 and len(items) <= 1
        dark = cover or not items
        slide = deck.slides.add_slide(deck.slide_layouts[6])
        fill = slide.background.fill
        fill.solid()
        fill.fore_color.rgb = RGBColor.from_string(ink if dark else paper)
        accent = mint if dark else teal
        shape(.75, .62, .82, .08, accent)
        label(11.35, .43, 1.4, .45, f"{number:02}  /  {len(pages):02}", 12, accent, True)
        if dark:
            for i, color in enumerate(("185059", "00796D", "48B69B", mint)):
                diameter = 4.4 - i * .91
                shape(8.22 + i * .455, 5.99 - diameter, diameter, diameter, color, True)
            label(.75, 1.2, 7.1, 3.4, title, 44 if len(title) <= 44 else 30, paper, True)
            if items:
                label(.78, 4.8, 6.9, 1.65, items[0][1], 20, mint)
            continue
        label(.75, .93, 11.8, 1.45, title, 34 if len(title) < 60 else 26, ink, True)
        if len(items) == 1:
            shape(.77, 2.95, .09, 3.22, teal)
            label(1.28, 2.7, 10.7, 3.72, items[0][1], 31, teal)
        elif len(items) <= 3 and all(len(t) <= 105 and not level for level, t in items):
            width = 12 / len(items)
            for i, (_, content) in enumerate(items):
                x = .75 + i * width
                shape(x, 3, width - .32, .04, teal)
                label(x, 3.22, 1.3, .58, f"{i + 1:02}", 21, teal, True)
                label(x, 3.92, width - .36, 2.55, content, 19, ink)
        else:
            height = 4.45 / len(items)
            for i, (level, content) in enumerate(items):
                y = 2.55 + i * height
                shape(.75, y, 11.8, .015, "BCCDC9")
                label(.76, y, .7, height, f"{i + 1:02}", 13, teal, True)
                label(1.54 + level * .3, y, 11 - level * .3, height, content,
                      18 if len(content) <= 78 else 14, ink)
    out = io.BytesIO()
    deck.save(out)
    return out.getvalue()


def build_structured_pptx(slides: Sequence[dict[str, Any]]) -> bytes:
    """Layouts editáveis: cartões, destaques, passos e tabelas reais, sem achatar em imagem."""
    from math import ceil

    from pptx import Presentation
    from pptx.chart.data import CategoryChartData
    from pptx.dml.color import RGBColor
    from pptx.enum.chart import XL_CHART_TYPE, XL_LABEL_POSITION
    from pptx.enum.shapes import MSO_SHAPE
    from pptx.enum.text import MSO_ANCHOR
    from pptx.util import Inches, Pt

    deck = Presentation()
    deck.slide_width, deck.slide_height = Inches(40 / 3), Inches(7.5)
    ink, paper, teal, mint = "102B35", "FFFFFF", "00796D", "9CF2CD"
    pages: list[tuple[dict[str, Any], list[list[str]] | None]] = []
    for spec in slides:
        layout = spec["layout"]
        title = spec["title"].strip()
        items = spec.get("items") or []
        rows = spec.get("table") or []
        if not title:
            raise OfficeError("Um slide veio sem título.")
        if layout == "cover" and (items or rows or spec.get("chart")):
            raise OfficeError("A capa só aceita título e subtítulo.")
        if layout == "statement" and (len(items) != 1 or rows or spec.get("chart")):
            raise OfficeError("O destaque precisa de uma única ideia.")
        if layout == "cards" and (len(items) not in (2, 3) or rows or spec.get("chart")):
            raise OfficeError("Os cartões precisam de dois ou três argumentos.")
        if layout == "steps" and (not 2 <= len(items) <= 5 or rows or spec.get("chart")):
            raise OfficeError("A sequência precisa de dois a cinco passos.")
        if layout == "table":
            if items or spec.get("chart") or len(rows) < 2 or not 2 <= len(rows[0]) <= 5:
                raise OfficeError("A tabela precisa de cabeçalho e até cinco colunas.")
            width = len(rows[0])
            if any(len(row) != width for row in rows):
                raise OfficeError("Todas as linhas da tabela precisam ter o mesmo número de colunas.")
            def row_height(row: list[str]) -> float:
                chars_per_line = max(14, 74 // width)
                lines = max(ceil(len(str(value)) / chars_per_line) for value in row)
                return max(.48, .20 + .22 * lines)

            header = [str(value) for value in rows[0]]
            chunk: list[list[str]] = [header]
            used = row_height(header)
            for row in rows[1:]:
                next_row = [str(value) for value in row]
                height = row_height(next_row)
                if height > 3.9:
                    raise OfficeError("Uma célula da tabela é longa demais para um slide legível.")
                if used + height > 4.55 and len(chunk) > 1:
                    pages.append((spec, chunk))
                    chunk, used = [header], row_height(header)
                chunk.append(next_row)
                used += height
            pages.append((spec, chunk))
        elif layout == "chart":
            chart = spec.get("chart")
            if rows or len(items) > 1 or not isinstance(chart, dict):
                raise OfficeError("O gráfico precisa de categorias, valores e no máximo uma conclusão.")
            labels, values = chart.get("labels") or [], chart.get("values") or []
            if not 2 <= len(labels) == len(values) <= 8:
                raise OfficeError("O gráfico precisa de dois a oito valores conferidos.")
            pages.append((spec, None))
        elif layout in {"cover", "statement", "cards", "steps"}:
            pages.append((spec, None))
        else:
            raise OfficeError("Layout de slide desconhecido.")
    if len(pages) > MAX_SLIDES:
        raise OfficeError(f"Divida a apresentação em até {MAX_SLIDES} slides.")

    def color(value: str) -> RGBColor:
        return RGBColor.from_string(value)

    for number, (spec, rows) in enumerate(pages, 1):
        layout = spec["layout"]
        slide = deck.slides.add_slide(deck.slide_layouts[6])
        dark = layout == "cover"
        slide.background.fill.solid()
        slide.background.fill.fore_color.rgb = color(ink if dark else paper)

        def box(x: float, y: float, w: float, h: float, fill: str, *, rounded: bool = False) -> None:
            shape = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE if rounded else MSO_SHAPE.RECTANGLE,
                                           Inches(x), Inches(y), Inches(w), Inches(h))
            shape.fill.solid()
            shape.fill.fore_color.rgb = color(fill)
            shape.line.fill.background()
            shape.shadow.inherit = False

        def label(x: float, y: float, w: float, h: float, value: str, size: int,
                  shade: str, *, bold: bool = False) -> None:
            shape = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
            frame = shape.text_frame
            frame.margin_left = frame.margin_right = frame.margin_top = frame.margin_bottom = 0
            frame.word_wrap = True
            frame.vertical_anchor = MSO_ANCHOR.MIDDLE
            frame.text = value
            for paragraph in frame.paragraphs:
                paragraph.font.name = "Calibri"
                paragraph.font.size = Pt(size)
                paragraph.font.bold = bold
                paragraph.font.color.rgb = color(shade)

        label(.75, .42, 9.5, .3, "ZAIZAI  /  APRESENTAÇÃO", 10, mint if dark else teal, bold=True)
        label(11.5, .42, 1.1, .3, f"{number:02} / {len(pages):02}", 10, mint if dark else teal)
        if dark:
            box(9.4, 1.6, 2.8, 2.8, "185059", rounded=True)
            box(10.1, 2.3, 1.4, 1.4, teal, rounded=True)
            label(.75, 1.4, 8.1, 3.5, spec["title"], 40 if len(spec["title"]) <= 48 else 31,
                  paper, bold=True)
            if spec.get("subtitle"):
                label(.8, 5.1, 9.5, 1, spec["subtitle"], 18, mint)
            continue
        title = spec["title"] + (" · continuação" if rows and rows[1] != spec["table"][1] else "")
        label(.75, .85, 11.8, 1.15, title, 30 if len(title) <= 60 else 26, ink, bold=True)
        if spec.get("subtitle"):
            label(.78, 2.0, 11.6, .43, spec["subtitle"], 13, teal)
        if layout == "statement":
            box(.75, 2.75, 11.8, 3.5, "EAF5F1", rounded=True)
            label(1.25, 3.04, 10.8, 2.9, spec["items"][0], 30 if len(spec["items"][0]) < 95 else 22,
                  ink, bold=True)
        elif layout == "cards":
            width = 11.8 / len(spec["items"])
            for index, item in enumerate(spec["items"]):
                x = .75 + index * width
                box(x, 2.85, width - .28, 3.55, "EAF5F1", rounded=True)
                label(x + .25, 3.04, width - .75, .52, f"{index + 1:02}", 23, teal, bold=True)
                label(x + .25, 3.75, width - .78, 2.35, item, 18 if len(item) < 110 else 16, ink)
        elif layout == "steps":
            height = 4.3 / len(spec["items"])
            for index, item in enumerate(spec["items"]):
                y = 2.45 + index * height
                box(.75, y + .09, .55, .55, teal, rounded=True)
                label(.86, y + .12, .4, .47, str(index + 1), 17, paper, bold=True)
                label(1.6, y, 10.6, height, item, 18 if len(item) < 100 else 15, ink)
        elif layout == "chart":
            chart_spec = spec["chart"]
            chart_data = CategoryChartData()
            chart_data.categories = chart_spec["labels"]
            chart_data.add_series(chart_spec.get("unit") or "Valor", chart_spec["values"])
            kind = XL_CHART_TYPE.BAR_CLUSTERED if chart_spec["kind"] == "bar" else XL_CHART_TYPE.COLUMN_CLUSTERED
            chart = slide.shapes.add_chart(kind, Inches(.9), Inches(2.55), Inches(8.25), Inches(4.25),
                                           chart_data).chart
            chart.has_legend = False
            chart.chart_style = 10
            chart.plots[0].has_data_labels = True
            chart.plots[0].data_labels.position = XL_LABEL_POSITION.OUTSIDE_END
            chart.plots[0].data_labels.font.size = Pt(12)
            chart.series[0].format.fill.solid()
            chart.series[0].format.fill.fore_color.rgb = color(teal)
            if spec.get("items"):
                box(9.48, 2.75, 2.85, 3.95, "EAF5F1", rounded=True)
                label(9.74, 3.0, 2.3, 3.3, spec["items"][0], 16, ink, bold=True)
        elif rows:
            width = len(rows[0])
            table_shape = slide.shapes.add_table(len(rows), width, Inches(.75), Inches(2.55),
                                                 Inches(11.8), Inches(4.4))
            table = table_shape.table
            for index, row in enumerate(rows):
                chars_per_line = max(14, 74 // width)
                lines = max(ceil(len(value) / chars_per_line) for value in row)
                table.rows[index].height = Inches(max(.48, .20 + .22 * lines))
                for column, value in enumerate(row):
                    cell = table.cell(index, column)
                    cell.text = value
                    cell.fill.solid()
                    cell.fill.fore_color.rgb = color(teal if index == 0 else
                                                     ("F0F6F4" if index % 2 == 0 else paper))
                    for paragraph in cell.text_frame.paragraphs:
                        paragraph.font.name = "Calibri"
                        paragraph.font.size = Pt(12)
                        paragraph.font.bold = index == 0
                        paragraph.font.color.rgb = color(paper if index == 0 else ink)
    out = io.BytesIO()
    deck.save(out)
    return out.getvalue()


def file_name(raw: str, fmt: str) -> str:
    name = "".join(char for char in raw.replace("\\", "/").split("/")[-1] if char.isprintable())
    name = name.strip().strip(".") or "arquivo"
    stem = name.rsplit(".", 1)[0] if "." in name and len(name.rsplit(".", 1)[1]) <= 5 else name
    return f"{stem.strip()[:110] or 'arquivo'}.{fmt}"


def build(fmt: str, text: str, sheets: Sequence[dict[str, Any]],
          slides: Sequence[dict[str, Any]] = ()) -> tuple[bytes, str]:
    """Monta o arquivo. Devolve os bytes e o tipo (mime)."""
    if fmt not in FORMATS:
        raise OfficeError("Formato de arquivo desconhecido.")
    has_rows = any(sheet.get("rows") for sheet in sheets) or any(True for _ in tables_in(text))
    if fmt == "xlsx" and not has_rows:
        raise OfficeError("A planilha veio sem linhas.")
    if fmt != "xlsx" and not has_rows and not text.strip() and not (fmt == "pptx" and slides):
        raise OfficeError("O arquivo veio sem conteúdo.")
    builders = {
        "xlsx": lambda: build_xlsx(sheets, text),
        "csv": lambda: build_csv(sheets, text),
        "docx": lambda: build_docx(text, sheets),
        "pdf": lambda: build_pdf(text, sheets),
        "pptx": lambda: build_structured_pptx(slides) if slides else build_pptx(text),
        "md": lambda: text.encode("utf-8"),
        "txt": lambda: plain(text).encode("utf-8"),
        "html": lambda: text.encode("utf-8"),
    }
    data = builders[fmt]()
    validate_generated(fmt, data)
    return data, FORMATS[fmt]


def validate_generated(fmt: str, data: bytes) -> None:
    """Confere integridade e geometria antes de entregar; não substitui inspeção renderizada."""
    try:
        if fmt == "pptx":
            from pptx import Presentation

            deck = Presentation(io.BytesIO(data))
            if not deck.slides:
                raise OfficeError("A apresentação veio sem slides.")
            for number, slide in enumerate(deck.slides, 1):
                if not any(shape.has_text_frame and shape.text.strip() or shape.has_table
                           for shape in slide.shapes):
                    raise OfficeError(f"O slide {number} veio vazio.")
                for shape in slide.shapes:
                    if (shape.left < 0 or shape.top < 0 or shape.left + shape.width > deck.slide_width
                            or shape.top + shape.height > deck.slide_height):
                        raise OfficeError(f"Um elemento do slide {number} ficou fora da página.")
        elif fmt == "pdf":
            from pypdf import PdfReader

            pdf = PdfReader(io.BytesIO(data))
            if not pdf.pages or not any(page.extract_text().strip() for page in pdf.pages):
                raise OfficeError("O PDF veio sem texto legível.")
        elif fmt == "html":
            decoded = data.decode("utf-8", errors="ignore").lstrip().lower()
            if not (decoded.startswith("<!doctype html") or decoded.startswith("<html")):
                raise OfficeError("O HTML veio sem a estrutura de página (doctype/html).")
        elif fmt == "xlsx":
            from openpyxl import load_workbook  # type: ignore[import-untyped]

            workbook = load_workbook(io.BytesIO(data), read_only=True)
            try:
                if not workbook.worksheets or not any(sheet.max_row > 0 for sheet in workbook.worksheets):
                    raise OfficeError("A planilha veio vazia.")
            finally:
                workbook.close()
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise OfficeError(f"O arquivo {fmt.upper()} não passou na validação estrutural.") from exc
