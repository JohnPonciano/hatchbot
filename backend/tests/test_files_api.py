"""Baixar arquivos em outro formato, e o markdown dos bots virando documento."""

import io
from uuid import uuid4

import pytest
from docx import Document
from fastapi import HTTPException
from openpyxl import load_workbook
from pypdf import PdfReader

from app import markdown_blocks, office
from tests.test_agent import upload
from tests.test_flow import client, database, login  # noqa: F401
from tests.test_flow import pytestmark as needs_database

TEXT = """# Plano

Veja o [site](https://example.com).

- [ ] Ligar
- [x] Pagar

> Só um aviso

```python
def soma(a, b):
    return a + b  # **não é negrito**
```
"""


def test_markdown_leaves_no_syntax_behind():
    kinds = list(markdown_blocks.blocks(TEXT))
    assert ("text", "Veja o site (https://example.com).") in kinds
    assert ("bullet", (0, "☐ Ligar")) in kinds and ("bullet", (0, "☑ Pagar")) in kinds
    assert ("quote", "Só um aviso") in kinds
    assert ("code", "def soma(a, b):\n    return a + b  # **não é negrito**") in kinds
    document = Document(io.BytesIO(office.build("docx", TEXT, [])[0]))
    text = "\n".join(paragraph.text for paragraph in document.paragraphs)
    assert "```" not in text and "](" not in text and "    return a + b" in text
    assert "```" not in PdfReader(io.BytesIO(office.build("pdf", TEXT, [])[0])).pages[0].extract_text()


def test_table_keeps_every_column_or_refuses():
    # Depois da API: as rotas são registradas no fim dela.
    from app import files_api

    assert files_api.table('"Descrição, com, vírgulas";Valor\nPlano;10\n') == [
        ["Descrição, com, vírgulas", "Valor"], ["Plano", "10"]]
    wide = ",".join(["x"] * (office.MAX_COLUMNS + 1))
    with pytest.raises(HTTPException) as refused:
        files_api.table(wide)
    assert refused.value.status_code == 422


@needs_database
def test_exports_only_own_files_in_supported_formats(database):  # noqa: F811
    ana = login(client())
    note = upload(ana, TEXT.encode(), "plano.md", "text/markdown").json()["id"]
    sheet = upload(ana, "nome;valor\nJoão;=1+1|cmd\n".encode("cp1252"), "lista.csv", "text/csv").json()["id"]

    pdf = ana.get(f"/api/attachments/{note}/export", params={"format": "pdf"})
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    assert "attachment" in pdf.headers["content-disposition"] and "plano.pdf" in pdf.headers["content-disposition"]
    assert ana.get(f"/api/attachments/{note}/export", params={"format": "docx"}).content.startswith(b"PK")
    excel = ana.get(f"/api/attachments/{sheet}/export", params={"format": "xlsx"})
    rows = [list(row) for row in load_workbook(io.BytesIO(excel.content)).active.iter_rows(values_only=True)]
    assert rows[1][0] == "João" and rows[1][1] == "'=1+1|cmd"

    assert ana.get(f"/api/attachments/{sheet}/export", params={"format": "pdf"}).status_code == 422
    assert ana.get(f"/api/attachments/{uuid4()}/export", params={"format": "pdf"}).status_code == 404
    bruno = login(client(), "bruno@demo.local")
    assert bruno.get(f"/api/attachments/{note}/export", params={"format": "pdf"}).status_code == 404
