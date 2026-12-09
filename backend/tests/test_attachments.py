import io
import os
from zipfile import ZipFile

import pytest
from PIL import Image

from app.attachments import MAX_BYTES, prepare_attachment
from tests.test_flow import client, login


def png():
    buffer = io.BytesIO()
    Image.new("RGB", (2, 2), "white").save(buffer, format="PNG")
    return buffer.getvalue()


def test_image_type_is_checked_against_contents():
    with pytest.raises(ValueError):
        prepare_attachment("foto.png", b"<svg/>")
    assert prepare_attachment("foto.png", png()).mime_type == "image/png"


def test_extract_docx_text_and_keep_filename():
    data = io.BytesIO()
    with ZipFile(data, "w") as archive:
        archive.writestr(
            "word/document.xml",
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            "<w:body><w:p><w:r><w:t>Relatório</w:t></w:r></w:p></w:body></w:document>",
        )
    attachment = prepare_attachment("C:\\temp\\Relatório.docx", data.getvalue())
    assert attachment.name == "Relatório.docx"
    assert attachment.text == "Relatório"


@pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="Requer PostgreSQL")
def test_attachments_are_private_and_forwarded_to_bot(database, monkeypatch):
    contexts = []

    def capture(conn, company_id, conversation_id, context, *args):
        contexts.append(context)

    monkeypatch.setattr("app.api.run_turn", capture)
    with client() as ana, client() as bruno:
        login(ana)
        login(bruno, "bruno@demo.local")
        image = png()
        upload = [
            ("files", ("foto.png", image, "application/octet-stream")),
            ("files", ("lista.csv", b"a,b", "text/csv")),
        ]
        sent = ana.post("/api/chat/attachments", data={"content": ""}, files=upload)
        assert sent.status_code == 204, sent.text
        context = contexts[0]
        assert context.attachments[0].data == image
        assert context.attachments[1].text == "a,b"
        assert "a,b" in context.text_with_attachments()
        message = ana.get("/api/chat").json()[-1]
        photos, documents = message["attachments"]
        assert photos["name"] == "foto.png"
        assert documents["size"] == 3
        photo_url = f"/api/chat/attachments/{photos['id']}"
        fetched = ana.get(photo_url)
        assert fetched.content == image
        assert fetched.headers["content-type"] == "image/png"
        assert fetched.headers["cache-control"] == "no-store"
        assert bruno.get(photo_url).status_code == 404
        downloaded = ana.get(f"/api/chat/attachments/{documents['id']}")
        assert downloaded.headers["content-disposition"].startswith("attachment;")
        assert downloaded.content == b"a,b"

        oversized = ana.post("/api/chat/attachments", files=[
            ("files", ("large.txt", b"x" * MAX_BYTES)),
            ("files", ("small.txt", b"x")),
        ])
        assert oversized.status_code == 413
        invalid = ana.post("/api/chat/attachments", files={"files": ("foto.png", b"bad")})
        assert invalid.status_code == 422
        assert len(ana.get("/api/chat").json()) == 1
