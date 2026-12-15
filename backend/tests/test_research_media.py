import io
import json

import httpx
import pytest
from PIL import Image

from app import alibaba_tools
from app.providers import (
    BuiltinContext, BuiltinResult, ChatCompletionsProvider, ChatContext, ImageInput,
    ProviderError, Source, deep_research, visible_builtins,
)
from tests.test_flow import client, database, login  # noqa: F401
from tests.test_flow import pytestmark as needs_database


def test_research_uses_distinct_queries_and_builds_a_report_with_verified_links():
    looked_up = []

    def search(context):
        looked_up.append(context.task)
        if "controvérsias" in context.task:
            raise ProviderError("Sem fontes.")
        return BuiltinResult(text="Os dados são recentes.", sources=[
            Source(title="Fonte verificada", url="https://example.org/fatos"),
        ])

    def complete(system, text):
        if "queries" in system:
            return '{"queries":["Estado atual", "estado atual", "controvérsias", "Histórico"]}'
        assert len(json.loads(text)["sources"]) == 1
        return '{"summary":"Resumo [1]","report":"Detalhes [1] https://fabricado.example/relatorio"}'

    result = deep_research(BuiltinContext(tool="deep_research", task="Estude o tema.", message="Pesquise."), complete, search)
    assert looked_up == ["Estado atual", "controvérsias", "Histórico"]
    assert "2 busca(s) com fontes, 1 sem resultado" in result.text
    report = result.artifacts[0].data.decode()
    assert "fabricado.example" not in report and "<https://example.org/fatos>" in report


QWEN = "https://dashscope-intl.aliyuncs.com/compatible-mode/v1"
MEDIA = "https://dashscope-result-sg.oss-ap-southeast-1.aliyuncs.com"


def test_generation_is_available_only_on_model_studio(monkeypatch):
    def unexpected(*args, **kwargs):
        raise AssertionError("A geração não deve chamar outro provedor.")

    monkeypatch.setattr(ChatCompletionsProvider, "request", unexpected)
    provider = ChatCompletionsProvider("https://provider.example/v1", "compat", "")
    with pytest.raises(ProviderError, match="não está disponível"):
        provider.run_builtin(BuiltinContext(tool="generate_image", task="Crie uma imagem.", message="Imagem."))
    assert not alibaba_tools.media_url(f"{MEDIA}.example/test.png")
    assert alibaba_tools.media_url(f"{MEDIA}/test.png?signature=example")


def test_token_plan_host_can_generate_media(monkeypatch):
    plan = "https://token-plan.ap-southeast-1.maas.aliyuncs.com/compatible-mode/v1"
    assert alibaba_tools.media_studio(plan) and not alibaba_tools.model_studio(plan)
    calls = []

    def fake_image(_self, task, images=None):
        calls.append(task)
        return BuiltinResult(text="ok")

    monkeypatch.setattr(ChatCompletionsProvider, "generate_alibaba_image", fake_image)
    provider = ChatCompletionsProvider(plan, "qwen3.7-plus", "")
    result = provider.run_builtin(
        BuiltinContext(tool="generate_image", task="Crie uma imagem.", message="Gere uma imagem."))
    assert result.text == "ok" and calls == ["Crie uma imagem."]


def test_token_plan_image_request_reaches_dashscope_route(monkeypatch):
    seen = []
    png = io.BytesIO()
    Image.new("RGB", (2, 2)).save(png, "PNG")

    def handler(request):
        seen.append(request)
        if request.url.path.endswith(".png"):
            return httpx.Response(200, content=png.getvalue())
        return httpx.Response(200, json={"output": {"choices": [{"message": {"content": [
            {"url": "https://token-plan-result-sg.oss-ap-southeast-1.aliyuncs.com/test.png"}]}}]}})

    real_client = httpx.Client
    monkeypatch.setattr(
        "app.providers.httpx.Client",
        lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs),
    )
    provider = ChatCompletionsProvider(
        "https://token-plan.ap-southeast-1.maas.aliyuncs.com/compatible-mode/v1",
        "qwen3.7-plus", "key")
    result = provider.generate_alibaba_image("um gato astronauta")
    assert seen[0].url.path.endswith("/api/v1/services/aigc/multimodal-generation/generation")
    assert result.artifacts[0].name == "imagem-gerada.png"
    assert alibaba_tools.media_url("https://evil.example.com/test.png") == ""
    assert alibaba_tools.media_url(
        "https://token-plan-result-sg.oss-ap-southeast-1.aliyuncs.com/test.png?sig=1"
    ).startswith("https://")


def test_qwen_search_only_displays_cited_posts(monkeypatch):
    def request(self, path, body, timeout):
        assert path == "/responses" and body["tools"] == [{"type": "web_search"}]
        assert "site:x.com" in body["input"][0]["content"][0]["text"]
        return {"output": [{"type": "message", "content": [{
            "type": "output_text", "text": "Resumo dos posts.",
            "annotations": [
                {"url": "https://x.com/conta/status/123456", "title": "Post"},
                {"url": "https://example.org/status/123456", "title": "Outra fonte"},
            ],
        }]}]}

    monkeypatch.setattr(ChatCompletionsProvider, "request", request)
    provider = ChatCompletionsProvider(QWEN, "qwen3.7-plus", "")
    result = provider.run_builtin(BuiltinContext(tool="x_search", task="Busque no X.", message="Posts."))
    assert [source.url for source in result.sources] == ["https://x.com/conta/status/123456"]


def test_alibaba_image_and_video_use_dashscope_routes(monkeypatch):
    png = io.BytesIO()
    Image.new("RGB", (2, 2)).save(png, "PNG")
    operations = []

    def request(self, path, body, timeout, *, method="POST", dashscope=False, async_job=False):
        assert dashscope
        operations.append((method, path))
        if path.endswith("multimodal-generation/generation"):
            assert body["model"] == "qwen-image-2.0-pro"
            return {"output": {"choices": [{"message": {"content": [{"image": f"{MEDIA}/test.png"}]}}]}}
        if path.endswith("video-generation/video-synthesis"):
            assert async_job and body["model"] == "wan2.6-t2v"
            return {"output": {"task_id": "vid_test"}}
        return {"output": {"task_status": "SUCCEEDED", "video_url": f"{MEDIA}/test.mp4"}}

    monkeypatch.setattr(ChatCompletionsProvider, "request", request)
    monkeypatch.setattr("app.providers.download_alibaba_media", lambda url: png.getvalue())
    provider = ChatCompletionsProvider(QWEN, "qwen3.7-plus", "")
    image = provider.run_builtin(BuiltinContext(tool="generate_image", task="Crie uma imagem.", message="Imagem."))
    assert image.artifacts[0].data == png.getvalue()
    video = provider.run_builtin(BuiltinContext(tool="generate_video", task="Crie um vídeo.", message="Vídeo."))
    assert video.sources[0].url == f"{MEDIA}/test.mp4"
    assert operations == [
        ("POST", "/api/v1/services/aigc/multimodal-generation/generation"),
        ("POST", "/api/v1/services/aigc/video-generation/video-synthesis"),
        ("GET", "/api/v1/tasks/vid_test"),
    ]


def test_image_edit_uses_attached_photo_and_returns_new_file(monkeypatch):
    png = io.BytesIO()
    Image.new("RGB", (2, 2)).save(png, "PNG")
    photo = ImageInput(name="original.png", mime="image/png", data="aGVsbG8=")

    def request(self, path, body, timeout, *, method="POST", dashscope=False, async_job=False):
        assert dashscope and path.endswith("multimodal-generation/generation")
        assert body["input"]["messages"][0]["content"] == [
            {"image": photo.data_url()}, {"text": "Troque o fundo para azul"}
        ]
        return {"output": {"choices": [{"message": {"content": [{"image": f"{MEDIA}/edit.png"}]}}]}}

    monkeypatch.setattr(ChatCompletionsProvider, "request", request)
    monkeypatch.setattr("app.providers.download_alibaba_media", lambda url: png.getvalue())
    provider = ChatCompletionsProvider(QWEN, "qwen3.7-plus", "")
    context = ChatContext(history=[], recent_checks=[], message="Edite esta imagem: troque o fundo",
                          images=[photo], builtin_tools=["edit_image"])
    assert visible_builtins(context) == ["edit_image"]
    result = provider.run_builtin(BuiltinContext(tool="edit_image", task="Troque o fundo para azul",
                                                  message=context.message, images=[photo]))
    assert result.artifacts[0].name == "imagem-editada.png"
    assert result.artifacts[0].data == png.getvalue()
    with pytest.raises(ProviderError, match="Envie a imagem"):
        provider.run_builtin(BuiltinContext(tool="edit_image", task="Troque o fundo", message="Edite"))
    assert "edit_image" not in visible_builtins(context.model_copy(update={"images": []}))


@needs_database
@pytest.mark.usefixtures("database")
def test_research_button_attaches_a_downloadable_report():
    ana = login(client())
    response = ana.post("/api/chat", json={"content": "Investigue o tema", "deep_research": True})
    assert response.status_code == 204
    chat = ana.get("/api/chat").json()
    artifact = next(file for message in chat for file in (message["payload"] or {}).get("attachments", []))
    assert artifact["name"] == "relatorio-pesquisa.md"
    report = ana.get(f"/api/attachments/{artifact['id']}")
    assert report.status_code == 200 and "# Pesquisa simulada" in report.text
