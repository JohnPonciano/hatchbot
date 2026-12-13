"""Arquivos de escritório: ler Word, Excel, PowerPoint e LibreOffice, e os bots gerando arquivos."""

import io
import zipfile

import pytest
from openpyxl import load_workbook
from pypdf import PdfReader

from app import attachments, office
from app.providers import (
    ChatCompletionsProvider,
    FileContext,
    MakeFile,
    MockProvider,
    ChatContext,
    parse_decision,
    parse_file,
)
from tests.test_agent import upload
from tests.test_flow import client, database, login  # noqa: F401
from tests.test_flow import pytestmark as needs_database

TEXT = """# Relatório de março

Resumo com **destaques** e acentuação: ação, pão.

## Itens
- Produto A
1. Primeiro passo

| Produto | Qtd |
| --- | --- |
| A | 10 |
"""
SHEETS = [{"name": "Vendas", "rows": [["Produto", "Qtd", "Total"], ["A", 10, 100.5], ["B", 3, 30]]}]


@pytest.mark.parametrize("fmt", ["docx", "pptx"])
def test_documents_round_trip_to_text(fmt):
    data, mime = office.build(fmt, TEXT, [])
    text = office.read_text(mime, data, 5000)
    assert "Relatório de março" in text and "Produto A" in text
    assert "A | 10" in text


def test_spreadsheets_keep_rows_and_numbers():
    data, mime = office.build("xlsx", "", SHEETS)
    assert mime == office.XLSX
    sheet = load_workbook(io.BytesIO(data))["Vendas"]
    assert [cell.value for cell in sheet[2]] == ["A", 10, 100.5]
    assert sheet["A1"].font.bold
    assert sheet["A2"].fill.fgColor.rgb == "00F0F6F4"
    assert sheet.freeze_panes == "A2"
    assert "## Planilha: Vendas\nProduto,Qtd,Total\nA,10,100.5" in office.read_text(mime, data, 5000)

    csv_data, _ = office.build("csv", "", SHEETS)
    assert csv_data.decode("utf-8-sig").splitlines() == ["Produto,Qtd,Total", "A,10,100.5", "B,3,30"]


def test_pdf_has_the_text_and_the_table():
    data, mime = office.build("pdf", TEXT, SHEETS)
    assert mime == office.PDF
    text = PdfReader(io.BytesIO(data)).pages[0].extract_text()
    assert "Relatório de março" in text and "acentuação" in text and "Vendas" in text


def test_formulas_survive_reading_a_generated_spreadsheet():
    rows = [["Produto", "Total"], ["A", 10], ["B", 5], ["Soma", "=SUM(B2:B3)"]]
    data, mime = office.build("xlsx", "", [{"name": "Vendas", "rows": rows}])
    assert office.read_text(mime, data, 5000).splitlines()[-1] == "Soma,=SUM(B2:B3)"

    # Com o valor calculado guardado (arquivo salvo pelo Excel), vale o valor.
    workbook = load_workbook(io.BytesIO(data))
    workbook["Vendas"]["C1"] = "=1+1"
    saved = io.BytesIO()
    workbook.save(saved)
    patched = io.BytesIO()
    with zipfile.ZipFile(saved) as source, zipfile.ZipFile(patched, "w") as target:
        for item in source.infolist():
            content = source.read(item.filename)
            if item.filename == "xl/worksheets/sheet1.xml":
                # openpyxl grava a fórmula sem resultado; o Excel grava o resultado em <v>.
                content = content.replace(b"<f>1+1</f><v></v>", b"<f>1+1</f><v>2</v>")
            target.writestr(item, content)
    assert office.read_text(mime, patched.getvalue(), 5000).splitlines()[1] == "Produto,Total,2"


def test_dangerous_formulas_and_csv_injection_become_text():
    rows = [["a", "b"], ["=SUM(1,2)", "=cmd|' /C calc'!A0"], ["+1+1", "-5"]]
    data, _ = office.build("xlsx", "", [{"name": "x", "rows": rows}])
    sheet = load_workbook(io.BytesIO(data)).active
    assert sheet["A2"].value == "=SUM(1,2)"
    assert sheet["B2"].value == "'=cmd|' /C calc'!A0"
    csv_text = office.build("csv", "", [{"name": "x", "rows": rows}])[0].decode("utf-8-sig")
    assert "'=SUM(1,2)" in csv_text and "'+1+1" in csv_text and ",-5" in csv_text


def test_names_formats_and_refusals():
    assert office.file_name("../../etc/relatorio.final.docx", "pdf") == "relatorio.final.pdf"
    assert office.file_name("Vendas", "xlsx") == "Vendas.xlsx"
    assert attachments.kind_of("planilha.ods", "application/octet-stream") == office.ODS
    assert attachments.kind_of("x.docx", "application/zip") == office.DOCX
    with pytest.raises(attachments.AttachmentError, match="formato antigo"):
        attachments.kind_of("velho.xls", "application/vnd.ms-excel")
    with pytest.raises(office.OfficeError, match="sem linhas"):
        office.build("xlsx", "só texto", [])

    bomb = io.BytesIO()
    with zipfile.ZipFile(bomb, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("word/document.xml", b"0" * (office.MAX_UNZIPPED + 1))
    with pytest.raises(office.OfficeError, match="grande demais"):
        office.read_text(office.DOCX, bomb.getvalue(), 1000)


def test_libreoffice_text_and_sheets():
    def odf(body: str) -> bytes:
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w") as archive:
            archive.writestr("content.xml", (
                '<office:document-content xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
                'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" '
                'xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0">'
                f"<office:body>{body}</office:body></office:document-content>"
            ))
        return out.getvalue()

    text = office.read_text(office.ODT, odf(
        '<office:text><text:h text:outline-level="2">Título</text:h><text:p>Olá</text:p></office:text>'
    ), 1000)
    assert text == "## Título\nOlá"
    sheet = office.read_text(office.ODS, odf(
        '<office:spreadsheet><table:table table:name="Aba"><table:table-row>'
        '<table:table-cell><text:p>a</text:p></table:table-cell>'
        '<table:table-cell table:number-columns-repeated="1000000"/></table:table-row>'
        "</table:table></office:spreadsheet>"
    ), 1000)
    assert sheet == "## Planilha: Aba\na"


def test_a_huge_first_paragraph_keeps_what_fits():
    data, mime = office.build("docx", "a" * 20_000, [])
    text = office.read_text(mime, data, 12_000)
    body, notice = text.rsplit("\n", 1)
    assert body == "a" * 12_000 and "cortado" in notice

    assert office.limited(iter(["abc", "defgh", "ij"]), 6) == "abc\nde\n[… arquivo cortado: só os primeiros 0 mil caracteres]"
    assert office.limited(iter(["abc", "de"]), 6) == "abc\nde"


def test_long_files_say_they_were_cut():
    text = attachments.extract_text("text/plain", b"x" * (attachments.TEXT_LIMIT + 10))
    assert text is not None and text.endswith("só os primeiros 12 mil caracteres]")


def test_make_file_decision_and_lenient_content():
    decision = parse_decision(
        '{"action":"make_file","name":"Vendas","format":"xlsx","brief":"Uma aba por mês"}'
    )
    assert isinstance(decision, MakeFile) and decision.format == "xlsx"
    assert parse_file("# Só markdown solto").text == "# Só markdown solto"
    assert parse_file('```json\n{"sheets":[{"name":"A","rows":[["x",1]]}]}\n```').sheets[0].rows == [["x", 1]]
    assert parse_file('{"content":"texto"}').text == "texto"


def test_file_content_gets_a_bigger_answer(monkeypatch):
    calls = []

    def fake(self, system, text, images=None, kind="decide"):
        calls.append(kind)
        return '{"text":"# Oi","message":"Feito"}'

    monkeypatch.setattr(ChatCompletionsProvider, "complete", fake)
    provider = ChatCompletionsProvider("https://example.invalid/v1", "m", "k")
    content = provider.write_file(FileContext(name="a", format="docx", brief="b", message="c"))
    assert content.text == "# Oi" and calls == ["file"]


def test_mock_asks_for_files_but_not_for_bots():
    def choose(message: str):
        return MockProvider().choose(ChatContext(history=[], recent_checks=[], message=message))

    assert isinstance(choose("Gera uma planilha com as vendas"), MakeFile)
    assert choose("converte a planilha em pdf").format == "pdf"
    assert not isinstance(choose("cria um bot para planilhas"), MakeFile)


@needs_database
def test_bot_reads_office_files_and_delivers_new_ones(database):  # noqa: F811
    ana = login(client())
    docx, _ = office.build("docx", TEXT, [])
    info = upload(ana, docx, "relatorio.docx", "application/octet-stream").json()
    assert info["mime"] == office.DOCX
    sent = ana.post("/api/chat", json={"content": "", "attachment_ids": [info["id"]]})
    assert sent.status_code == 204, sent.text
    assert "relatorio.docx" in ana.get("/api/chat").json()[-1]["content"]

    clients = upload(ana).json()
    sent = ana.post("/api/chat", json={
        "content": "Gera uma planilha com esses clientes", "attachment_ids": [clients["id"]],
    })
    assert sent.status_code == 204, sent.text
    answer = ana.get("/api/chat").json()[-1]
    [made] = answer["payload"]["attachments"]
    assert made["name"] == "Planilha.xlsx" and made["mime"] == office.XLSX
    sheet = load_workbook(io.BytesIO(ana.get(f"/api/attachments/{made['id']}").content)).active
    assert [cell.value for cell in sheet[2]] == ["Maria", "1199"]

    # Sem anexo novo: o bot edita a partir dos arquivos que já estão na conversa.
    answer = ana.post("/api/chat", json={"content": "Agora converte em pdf"})
    assert answer.status_code == 204, answer.text
    [pdf] = ana.get("/api/chat").json()[-1]["payload"]["attachments"]
    assert pdf["name"] == "Documento.pdf"
    text = PdfReader(io.BytesIO(ana.get(f"/api/attachments/{pdf['id']}").content)).pages[0].extract_text()
    assert "Planilha.xlsx" in text and "Maria" in text

    bruno = login(client(), "bruno@demo.local")
    assert bruno.get(f"/api/attachments/{made['id']}").status_code == 404


def test_slides_are_widescreen_editable_and_paginate():
    from pptx import Presentation

    text = "# Maré urbana\nFotografia\n## Roteiro\n" + "\n".join(f"- Cena {i}" for i in range(8))
    deck = Presentation(io.BytesIO(office.build_pptx(text)))
    assert deck.slide_width * 9 == deck.slide_height * 16
    assert len(deck.slides) == 3
    for slide in deck.slides:
        for shape in slide.shapes:
            assert 0 <= shape.left <= deck.slide_width - shape.width
            assert 0 <= shape.top <= deck.slide_height - shape.height
    assert any(s.has_text_frame and s.text == "Cena 7" for s in deck.slides[2].shapes)


def test_artifact_guidance_matches_format():
    from app.artifact_skills import design_skill

    assert "capa" in design_skill("pptx")
    assert "abas" in design_skill("xlsx")
    assert "hierarquia" in design_skill("docx")


def test_structured_slides_use_editable_layouts_and_real_tables():
    from pptx import Presentation

    slides = [
        {"layout": "cover", "title": "Resultado anual", "subtitle": "Conselho · 2026"},
        {"layout": "statement", "title": "Receita cresceu", "items": ["A receita subiu 12% no período."]},
        {"layout": "cards", "title": "Três motores de crescimento",
         "items": ["Clientes novos", "Retenção", "Expansão"]},
        {"layout": "steps", "title": "Próximos passos", "items": ["Validar", "Aprovar", "Executar"]},
        {"layout": "chart", "title": "Receita por região", "items": ["Sul lidera o período."],
         "chart": {"kind": "bar", "labels": ["Sul", "Norte"], "values": [18, 12], "unit": "R$ mi"}},
        {"layout": "table", "title": "Evolução", "table": [
            ["Região", "2025", "2026"], *[[f"Região {n}", str(n), str(n + 1)] for n in range(11)],
        ]},
    ]
    data, mime = office.build("pptx", "", [], slides)
    assert mime == office.PPTX
    deck = Presentation(io.BytesIO(data))
    assert len(deck.slides) >= 6
    tables = [shape.table for slide in deck.slides for shape in slide.shapes if shape.has_table]
    charts = [shape.chart for slide in deck.slides for shape in slide.shapes if shape.has_chart]
    assert len(charts) == 1
    assert list(charts[0].series[0].values) == [18, 12]
    assert len(tables) >= 2
    assert all(table.cell(0, 0).text == "Região" for table in tables)
    text = office.read_text(mime, data, 12_000)
    for phrase in ("Receita cresceu", "Retenção", "Região 10"):
        assert phrase in text
    assert all(shape.left + shape.width <= deck.slide_width and
               shape.top + shape.height <= deck.slide_height
               for slide in deck.slides for shape in slide.shapes)


def test_structured_slides_reject_ambiguous_layouts_instead_of_clipping():
    with pytest.raises(office.OfficeError, match="cinco colunas"):
        office.build("pptx", "", [], [{"layout": "table", "title": "Dados",
                                       "table": [["a", "b", "c", "d", "e", "f"], ["1"] * 6]}])
    with pytest.raises(office.OfficeError, match="dois ou três"):
        office.build("pptx", "", [], [{"layout": "cards", "title": "Só um", "items": ["Um"]}])


def test_structured_slide_json_survives_provider_parsing():
    from app.providers import parse_file

    content = parse_file('{"slides":[{"title":"Resumo","layout":"statement","items":["Uma ideia"]}]}')
    assert content.slides[0].layout == "statement"
    assert content.slides[0].title == "Resumo"
    with pytest.raises(ValueError, match="valor para cada categoria"):
        parse_file('{"slides":[{"title":"Gráfico","layout":"chart","chart":'
                   '{"labels":["A","B","C"],"values":[1,2]}}]}')
