import io
import zipfile
from uuid import uuid4

import pytest

from app import miaobi
from app.providers import FileContent, SlideContent


def _settings(**overrides):
    base = dict(access_key_id="ak", access_key_secret="sk", workspace_id="llm-x",
                endpoint=miaobi.DEFAULT_ENDPOINT, template_id=None, deadline_seconds=30.0)
    base.update(overrides)
    return miaobi.Settings(**base)


def _pptx_bytes() -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        archive.writestr("ppt/presentation.xml", "<p:presentation/>")
    return out.getvalue()


def test_disabled_by_default_and_requires_all_credentials(monkeypatch):
    monkeypatch.delenv("MIAOBI_ENABLED", raising=False)
    assert miaobi.configured() is None
    monkeypatch.setenv("MIAOBI_ENABLED", "1")
    assert miaobi.configured() is None  # sem credenciais
    monkeypatch.setenv("MIAOBI_ACCESS_KEY_ID", "ak")
    monkeypatch.setenv("MIAOBI_ACCESS_KEY_SECRET", "sk")
    monkeypatch.setenv("MIAOBI_WORKSPACE_ID", "llm-x")
    settings = miaobi.configured()
    assert settings is not None and settings.endpoint == miaobi.DEFAULT_ENDPOINT
    monkeypatch.setenv("MIAOBI_ENDPOINT", "evil.com/path")
    assert miaobi.configured() is None  # endpoint precisa ser só host


def test_outline_prefers_structured_slides_then_text():
    content = FileContent(slides=[
        SlideContent(title="Resultado", layout="cover", subtitle="2026"),
        SlideContent(title="Receita", layout="statement", items=["Subiu 12%."]),
    ])
    outline = miaobi.outline_from_content(content)
    assert outline.startswith("# Resultado") and "## Receita" in outline and "- Subiu 12%." in outline
    assert miaobi.outline_from_content(FileContent(text="# Título\n- item")) == "# Título\n- item"
    with pytest.raises(miaobi.MiaobiError):
        miaobi.outline_from_content(FileContent())


def test_export_url_only_accepts_https_oss_hosts():
    assert miaobi.export_url("https://bucket.oss-cn-beijing.aliyuncs.com/a.pptx")
    assert not miaobi.export_url("http://bucket.oss-cn-beijing.aliyuncs.com/a.pptx")
    assert not miaobi.export_url("https://evil.com/a.pptx")
    assert not miaobi.export_url("https://bucket.oss-cn-beijing.aliyuncs.com.evil.com/a.pptx")
    assert not miaobi.export_url(None)


def test_generate_uses_direct_export_task_and_validates_pptx():
    calls = []

    def transport(action, params):
        calls.append(action)
        if action == "InitiatePptCreationV2":
            assert params["ProcessType"] == 3 and params["Outline"]
            return {"ExportTaskId": "exp-1"}
        if action == "GetPptArtifactExportResult":
            return {"ExportFileLink": ["https://b.oss-cn-beijing.aliyuncs.com/a.pptx"]}
        raise AssertionError(action)

    content = FileContent(slides=[SlideContent(title="T", layout="statement", items=["x"])])
    data = miaobi.generate_pptx(content, _settings(), transport,
                                downloader=lambda url: _pptx_bytes(), sleep=lambda s: None)
    assert miaobi.looks_like_pptx(data)
    assert calls == ["InitiatePptCreationV2", "GetPptArtifactExportResult"]


def test_generate_polls_ppt_info_when_no_direct_export_task():
    def transport(action, params):
        if action == "InitiatePptCreationV2":
            return {}
        if action == "GetPptInfo":
            return {"ExportFileLink": ["https://b.oss-cn-beijing.aliyuncs.com/a.pptx"]}
        raise AssertionError(action)

    content = FileContent(text="# T\n- item")
    data = miaobi.generate_pptx(content, _settings(), transport,
                                downloader=lambda url: _pptx_bytes(), sleep=lambda s: None)
    assert miaobi.looks_like_pptx(data)


def test_generate_rejects_non_pptx_and_times_out():
    content = FileContent(text="# T")

    def transport(action, params):
        if action == "InitiatePptCreationV2":
            return {"ExportTaskId": "exp"}
        return {"ExportFileLink": ["https://b.oss-cn-beijing.aliyuncs.com/a.pptx"]}

    with pytest.raises(miaobi.MiaobiError, match="não é um PPTX"):
        miaobi.generate_pptx(content, _settings(), transport,
                             downloader=lambda url: b"<html>erro</html>", sleep=lambda s: None)

    def never(action, params):
        if action == "InitiatePptCreationV2":
            return {"ExportTaskId": "exp"}
        return {}

    with pytest.raises(miaobi.MiaobiError, match="tempo limite"):
        miaobi.generate_pptx(content, _settings(deadline_seconds=0.01), never,
                             downloader=lambda url: b"", sleep=lambda s: None)


def test_try_generate_returns_none_when_unconfigured(monkeypatch):
    monkeypatch.delenv("MIAOBI_ENABLED", raising=False)
    assert miaobi.try_generate(FileContent(text="# T")) is None


def test_try_generate_falls_back_on_sdk_error(monkeypatch):
    monkeypatch.setenv("MIAOBI_ENABLED", "1")
    monkeypatch.setenv("MIAOBI_ACCESS_KEY_ID", "ak")
    monkeypatch.setenv("MIAOBI_ACCESS_KEY_SECRET", "sk")
    monkeypatch.setenv("MIAOBI_WORKSPACE_ID", "llm-x")

    def boom(settings):
        raise miaobi.MiaobiError("serviço fora")

    monkeypatch.setattr(miaobi, "sdk_transport", boom)
    assert miaobi.try_generate(FileContent(text="# T")) is None


def test_deliver_uses_miaobi_when_available_else_falls_back(monkeypatch):
    from app import attachments

    class Conn:
        def execute(self, sql, args):
            return self

        def fetchone(self):
            return {"user_id": uuid4()}

    decision = attachments.MakeFile(name="Deck", format="pptx", brief="x")
    content = FileContent(slides=[SlideContent(title="T", layout="statement", items=["x"])])
    saved = {}

    def fake_save(conn, company, user, name, mime, data):
        saved["data"], saved["mime"] = data, mime
        return attachments.AttachmentInfo(id=uuid4(), name=name, mime=mime, size=len(data))

    monkeypatch.setattr(attachments, "save", fake_save)
    monkeypatch.setattr("app.actions.post", lambda *a, **k: 1)

    # Miaobi devolve bytes -> usa eles, sem chamar office.build.
    monkeypatch.setattr(attachments.miaobi, "try_generate", lambda c: _pptx_bytes())
    def no_build(*a, **k):
        raise AssertionError("office.build não deveria ser chamado")
    monkeypatch.setattr(attachments.office, "build", no_build)
    attachments.deliver(Conn(), uuid4(), uuid4(), decision, content, "Bot")
    assert saved["mime"] == attachments.office.PPTX and miaobi.looks_like_pptx(saved["data"])

    # Miaobi None -> fallback para office.build.
    monkeypatch.setattr(attachments.miaobi, "try_generate", lambda c: None)
    real_build = attachments.office.build
    monkeypatch.setattr(attachments.office, "build", real_build)
    attachments.deliver(Conn(), uuid4(), uuid4(), decision, content, "Bot")
    assert miaobi.looks_like_pptx(saved["data"])
