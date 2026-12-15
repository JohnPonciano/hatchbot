import pytest

from tests.test_flow import client, login, pytestmark  # noqa: F401

TEMPLATE = {
    "version": 1,
    "description": "Ajuda a organizar os pedidos.",
    "bot": {
        "name": "Organizador",
        "instructions": "Organize pedidos por prioridade.",
        "focus": "custom",
        "skills": [],
        "tone": "direct",
        "color": "sky",
        "shape": "star",
        "model_tier": "rapido",
        "default_plugins": ["whatsapp"],
    },
}


def test_marketplace_publishes_only_the_snapshot_and_installs_independent_copies(database):
    with client() as author, client() as reader:
        assert reader.get("/api/templates").status_code == 401
        login(author)
        login(reader, "bruno@demo.local")
        result = author.post("/api/bots", json={**TEMPLATE["bot"], "instructions": "Instrução privada."})
        assert result.status_code == 201, result.text
        source = result.json()["id"]
        assert author.post("/api/chat", json={"bot_id": source, "content": "Conversa privada."}).status_code == 204
        payload = {"bot_id": source, "template": TEMPLATE}
        assert reader.post("/api/templates", json=payload).status_code == 404
        assert reader.get("/api/templates").json()["items"] == []

        response = author.post("/api/templates", json=payload)
        assert response.status_code == 201, response.text
        item = response.json()
        assert item["template"] == TEMPLATE
        assert item["mine"] is True
        assert source not in response.text

        catalog = reader.get("/api/templates", params={"q": "pedidos"}).json()
        [shared] = catalog["items"]
        assert shared["mine"] is False
        assert set(shared) == {"id", "template", "published_at", "mine"}
        assert "privada" not in str(shared)
        assert reader.get("/api/templates", params={"mine": True}).json()["items"] == []

        url = f"/api/templates/{item['id']}"
        result = reader.post(url + "/install", json={"name": "Meu organizador"})
        assert result.status_code == 201, result.text
        bot = result.json()
        assert bot["id"] != source
        # Instalação embute as skills aplicáveis ao briefing (bot_skills), sem perder o texto original.
        assert bot["instructions"].startswith(TEMPLATE["bot"]["instructions"])
        assert "Skills embutidas" in bot["instructions"]
        assert bot["default_plugins"] == ["whatsapp"]
        assert bot["pinned"] is False
        assert reader.get("/api/chat", params={"bot_id": bot["id"]}).json() == []
        assert reader.post(url + "/install", json={"name": "Meu organizador"}).status_code == 409
        assert reader.post(url + "/unpublish").status_code == 404
        assert author.post(url + "/unpublish").status_code == 204
        assert reader.post(url + "/install", json={"name": "Outra cópia"}).status_code == 404
        assert reader.get("/api/bots").json()[0]["id"] == bot["id"]


@pytest.mark.parametrize(
    "extra",
    [
        {"chat": ["Dados de outras pessoas."]},
        {"token": "very-private-secret-value"},
        {"default_plugins": ["https://example.invalid"]},
        {"default_plugins": ["whatsapp", "whatsapp"]},
        {"instructions": "Use o e-mail pessoa@exemplo.com."},
        {"instructions": "Authorization: Bearer very-private-secret-value"},
    ],
)
def test_portable_template_rejects_private_content_and_unknown_tools(database, extra):
    with client() as reader:
        login(reader)
        package = {**TEMPLATE, "bot": {**TEMPLATE["bot"], **extra}}
        assert reader.post("/api/templates/preview", json=TEMPLATE).json() == TEMPLATE
        response = reader.post("/api/templates/preview", json=package)
        assert response.status_code == 422
        assert "very-private-secret-value" not in response.text
        assert "pessoa@exemplo.com" not in response.text


def test_importing_a_file_does_not_publish_it(database):
    with client() as reader:
        login(reader)
        response = reader.post("/api/templates/import", json={"name": "Importado", "template": TEMPLATE})
        assert response.status_code == 201, response.text
        bot = response.json()
        assert bot["name"] == "Importado"
        edit = {key: value for key, value in TEMPLATE["bot"].items() if key != "default_plugins"}
        assert reader.post(f"/api/bots/{bot['id']}", json=edit).json()["default_plugins"] == ["whatsapp"]
        assert reader.get("/api/templates").json()["items"] == []
