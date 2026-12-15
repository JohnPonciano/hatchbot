"""Docs, Sheets, Slides e Tarefas pelos servidores MCP oficiais do Google.

Usa o mesmo login OAuth do plugin "Google pessoal": Docs, Sheets e Slides aceitam a
permissão de Drive já concedida; Tarefas pede a permissão própria (tasks). As
ferramentas são fixas e estreitas (nomes, esquemas e limites daqui), e cada uma vira
uma chamada tools/call no servidor MCP do produto. Alterações só rodam com aprovação.
"""

import json
import re
from dataclasses import dataclass
from typing import Any, Callable

import httpx

from .mcp import PROTOCOL_VERSION, body_from_sse, result_text

TASKS_SCOPE = "https://www.googleapis.com/auth/tasks"
RESULT_LIMIT = 7500
MAX_RESPONSE = 8 * 1024 * 1024
MAX_ROWS = 500
MAX_COLUMNS = 50
MAX_CELL = 5000


@dataclass(frozen=True)
class Product:
    label: str
    url: str


PRODUCTS = {
    "docs": Product("Google Docs", "https://docsmcp.googleapis.com/mcp/v1"),
    "sheets": Product("Google Sheets", "https://sheetsmcp.googleapis.com/mcp/v1"),
    "slides": Product("Google Slides", "https://slidesmcp.googleapis.com/mcp/v1"),
    "tasks": Product("Google Tarefas", "https://tasksmcp.googleapis.com/mcp/v1"),
}


class WorkspaceError(Exception):
    pass


FILE_ID = {"type": "string", "pattern": "^[A-Za-z0-9_-]{3,200}$"}
RANGE = {"type": "string", "minLength": 1, "maxLength": 200}
CELLS = {
    "type": "array", "minItems": 1, "maxItems": MAX_ROWS,
    "items": {"type": "array", "maxItems": MAX_COLUMNS,
              "items": {"type": ["string", "number", "boolean"]}},
}
DATE = {"type": "string", "pattern": r"^\d{4}-\d{2}-\d{2}$"}


@dataclass(frozen=True)
class Tool:
    product: str
    remote: str
    read_only: bool
    description: str
    schema: dict[str, Any]
    request: Callable[[dict[str, Any]], dict[str, Any]]
    shape: Callable[[str], str] | None = None


def _obj(properties: dict[str, Any], required: list[str]) -> dict[str, Any]:
    return {"type": "object", "properties": properties, "required": required,
            "additionalProperties": False}


def _texts(node: Any, out: list[str]) -> None:
    """Junta os textRun.content em ordem (corpo, tabelas e abas)."""
    if isinstance(node, dict):
        run = node.get("textRun")
        if isinstance(run, dict) and isinstance(run.get("content"), str):
            out.append(run["content"])
        for key, value in node.items():
            if key not in ("textRun", "headers", "footers", "footnotes", "lists", "namedStyles"):
                _texts(value, out)
    elif isinstance(node, list):
        for item in node:
            _texts(item, out)


def _json(text: str) -> Any:
    try:
        return json.loads(text)
    except ValueError:
        return None


def _doc_text(raw: str) -> str:
    doc = _json(raw)
    if not isinstance(doc, dict):
        return raw
    parts: list[str] = []
    _texts({key: value for key, value in doc.items() if key in ("body", "tabs")}, parts)
    title = str(doc.get("title") or "")
    return f"Título: {title}\n\n" + "".join(parts).strip()


def _slides_text(raw: str) -> str:
    deck = _json(raw)
    if not isinstance(deck, dict):
        return raw
    lines = [f"Título: {deck.get('title') or ''}"]
    for number, slide in enumerate(deck.get("slides") or [], start=1):
        parts: list[str] = []
        _texts(slide, parts)
        text = " ".join(part.strip() for part in parts if part.strip())
        lines.append(f"Slide {number}: {text or '(sem texto)'}")
    return "\n".join(lines)


def _sheet_outline(raw: str) -> str:
    book = _json(raw)
    if not isinstance(book, dict):
        return raw
    tabs = []
    for sheet in book.get("sheets") or []:
        props = sheet.get("properties") or {}
        grid = props.get("gridProperties") or {}
        tabs.append({"aba": props.get("title"), "linhas": grid.get("rowCount"),
                     "colunas": grid.get("columnCount")})
    title = (book.get("properties") or {}).get("title")
    return json.dumps({"titulo": title, "abas": tabs}, ensure_ascii=False)


def _replace(field: str) -> Callable[[dict[str, Any]], dict[str, Any]]:
    def build(args: dict[str, Any]) -> dict[str, Any]:
        return {field: args["arquivo_id"], "requests": [{"replaceAllText": {
            "containsText": {"text": args["procurar"], "matchCase": True},
            "replaceText": args["substituir"],
        }}]}
    return build


def _task(args: dict[str, Any]) -> dict[str, Any]:
    body: dict[str, Any] = {"title": args["titulo"]}
    if args.get("notas"):
        body["description"] = args["notas"]
    if args.get("data"):
        body["scheduledDate"] = args["data"]
        body["timeZone"] = args.get("fuso") or "America/Sao_Paulo"
    if args.get("lista_id"):
        body["taskListId"] = args["lista_id"]
    return body


def _task_filter(args: dict[str, Any]) -> dict[str, Any]:
    flt: dict[str, Any] = {"state": "ALL" if args.get("incluir_concluidas") else "UNCOMPLETED"}
    if args.get("lista_id"):
        flt["taskListId"] = args["lista_id"]
    return {"filter": flt, "pageSize": 50}


TOOLS: dict[str, Tool] = {
    "docs_ler": Tool(
        "docs", "read_doc", True,
        "Leia o texto de um Google Docs pelo id (o mesmo file_id do drive_buscar). Não altera nada.",
        _obj({"arquivo_id": FILE_ID}, ["arquivo_id"]),
        lambda a: {"documentId": a["arquivo_id"]}, _doc_text),
    "docs_substituir": Tool(
        "docs", "update_doc", False,
        "Troque todas as ocorrências de um trecho por outro num Google Docs (diferencia maiúsculas).",
        _obj({"arquivo_id": FILE_ID, "procurar": {"type": "string", "minLength": 1, "maxLength": 2000},
              "substituir": {"type": "string", "maxLength": 20000}},
             ["arquivo_id", "procurar", "substituir"]),
        _replace("documentId")),
    "docs_acrescentar": Tool(
        "docs", "update_doc", False,
        "Acrescente texto ao fim de um Google Docs. Não apaga nada do que já existe.",
        _obj({"arquivo_id": FILE_ID, "texto": {"type": "string", "minLength": 1, "maxLength": 50000}},
             ["arquivo_id", "texto"]),
        lambda a: {"documentId": a["arquivo_id"], "requests": [{"insertText": {
            "endOfSegmentLocation": {}, "text": "\n" + a["texto"]}}]}),
    "planilha_abrir": Tool(
        "sheets", "get_spreadsheet", True,
        "Veja título e abas (com tamanho) de uma planilha Google pelo id. Use antes de planilha_ler.",
        _obj({"arquivo_id": FILE_ID}, ["arquivo_id"]),
        lambda a: {"spreadsheetId": a["arquivo_id"], "fields": [
            "properties.title", "sheets.properties.title", "sheets.properties.gridProperties"]},
        _sheet_outline),
    "planilha_ler": Tool(
        "sheets", "get_values", True,
        "Leia os valores de um intervalo da planilha em notação A1 (ex.: 'Vendas!A1:F50').",
        _obj({"arquivo_id": FILE_ID, "intervalo": RANGE}, ["arquivo_id", "intervalo"]),
        lambda a: {"spreadsheetId": a["arquivo_id"], "range": a["intervalo"]}),
    "planilha_escrever": Tool(
        "sheets", "update_values", False,
        "Escreva valores num intervalo A1 da planilha, linha por linha (substitui o que estiver lá).",
        _obj({"arquivo_id": FILE_ID, "intervalo": RANGE, "valores": CELLS},
             ["arquivo_id", "intervalo", "valores"]),
        lambda a: {"spreadsheetId": a["arquivo_id"], "range": a["intervalo"], "values": a["valores"]}),
    "planilha_adicionar": Tool(
        "sheets", "append_values", False,
        "Adicione linhas ao fim da tabela de uma aba (intervalo como 'Vendas!A1'). Não sobrescreve.",
        _obj({"arquivo_id": FILE_ID, "intervalo": RANGE, "valores": CELLS},
             ["arquivo_id", "intervalo", "valores"]),
        lambda a: {"spreadsheetId": a["arquivo_id"], "range": a["intervalo"], "values": a["valores"]}),
    "slides_ler": Tool(
        "slides", "read_presentation", True,
        "Leia o texto de cada slide de um Google Slides pelo id. Não altera nada.",
        _obj({"arquivo_id": FILE_ID}, ["arquivo_id"]),
        lambda a: {"presentationId": a["arquivo_id"], "fields": [
            "title", "slides.pageElements.shape.text", "slides.pageElements.table"]},
        _slides_text),
    "slides_substituir": Tool(
        "slides", "update_presentation", False,
        "Troque todas as ocorrências de um trecho por outro em todos os slides de uma apresentação.",
        _obj({"arquivo_id": FILE_ID, "procurar": {"type": "string", "minLength": 1, "maxLength": 2000},
              "substituir": {"type": "string", "maxLength": 20000}},
             ["arquivo_id", "procurar", "substituir"]),
        _replace("presentationId")),
    "tarefas_listas": Tool(
        "tasks", "list_task_lists", True,
        "Liste as listas do Google Tarefas (nome e id).",
        _obj({}, []), lambda a: {}),
    "tarefas_listar": Tool(
        "tasks", "list_tasks", True,
        "Liste as tarefas pendentes do Google Tarefas (de todas as listas, ou de uma pelo id).",
        _obj({"lista_id": {"type": "string", "minLength": 1, "maxLength": 200},
              "incluir_concluidas": {"type": "boolean"}}, []),
        _task_filter),
    "tarefas_criar": Tool(
        "tasks", "create_task", False,
        "Crie uma tarefa no Google Tarefas (título, notas e data AAAA-MM-DD opcionais). "
        "Para compromissos com hora marcada, prefira agenda_criar.",
        _obj({"titulo": {"type": "string", "minLength": 1, "maxLength": 500},
              "notas": {"type": "string", "maxLength": 4000}, "data": DATE,
              "fuso": {"type": "string", "pattern": "^[A-Za-z_]+(/[A-Za-z_+-]+){0,2}$"},
              "lista_id": {"type": "string", "minLength": 1, "maxLength": 200}}, ["titulo"]),
        _task),
    "tarefas_concluir": Tool(
        "tasks", "complete_task", False,
        "Marque uma tarefa como concluída pelo id (veja em tarefas_listar).",
        _obj({"tarefa_id": {"type": "string", "minLength": 1, "maxLength": 200}}, ["tarefa_id"]),
        lambda a: {"taskId": a["tarefa_id"]}),
}

WRITE_TOOLS = {name for name, tool in TOOLS.items() if not tool.read_only}


def names(*, files: bool, tasks: bool) -> list[str]:
    return [name for name, tool in TOOLS.items()
            if (tool.product == "tasks" and tasks) or (tool.product != "tasks" and files)]


# ------------------------------------------------------------------ validação


def _types(value: Any) -> set[str]:
    if isinstance(value, bool):
        return {"boolean"}
    if isinstance(value, (int, float)):
        return {"number", "integer"} if isinstance(value, int) else {"number"}
    if isinstance(value, str):
        return {"string"}
    if isinstance(value, list):
        return {"array"}
    if isinstance(value, dict):
        return {"object"}
    return set()


def valid(schema: dict[str, Any], value: Any) -> bool:
    """Validador mínimo para os esquemas fixos acima (sem dependência externa)."""
    wanted = schema.get("type")
    wanted_set = set(wanted) if isinstance(wanted, list) else {wanted}
    if not wanted_set & _types(value):
        return False
    if isinstance(value, str):
        if not schema.get("minLength", 0) <= len(value) <= schema.get("maxLength", MAX_CELL):
            return False
        if "minLength" in schema and not value.strip():
            return False
        pattern = schema.get("pattern")
        return pattern is None or re.fullmatch(pattern, value) is not None
    if isinstance(value, list):
        if not schema.get("minItems", 0) <= len(value) <= schema.get("maxItems", 100):
            return False
        items = schema.get("items")
        return items is None or all(valid(items, item) for item in value)
    if isinstance(value, dict):
        properties = schema.get("properties", {})
        if not set(schema.get("required", [])) <= set(value) <= set(properties):
            return False
        return all(valid(properties[key], item) for key, item in value.items())
    return True


def arguments_ok(name: str, arguments: dict[str, Any]) -> bool:
    tool = TOOLS.get(name)
    return tool is not None and isinstance(arguments, dict) and valid(tool.schema, arguments)


# ------------------------------------------------------------------ chamada MCP


def _google_message(response: httpx.Response) -> str:
    try:
        error = response.json().get("error")
    except ValueError:
        return ""
    if isinstance(error, dict):
        return str(error.get("message") or "")[:300]
    return ""


def call(client: httpx.Client, access_token: str, name: str, arguments: dict[str, Any]) -> str:
    tool = TOOLS[name]
    product = PRODUCTS[tool.product]
    response = client.post(product.url, headers={
        "Authorization": f"Bearer {access_token}",
        "Accept": "application/json, text/event-stream",
        "Content-Type": "application/json",
        "MCP-Protocol-Version": PROTOCOL_VERSION,
    }, json={"jsonrpc": "2.0", "id": 1, "method": "tools/call",
             "params": {"name": tool.remote, "arguments": tool.request(arguments)}})
    if response.status_code in (401, 403):
        detail = _google_message(response)
        if "disabled" in detail.lower() or "has not been used" in detail.lower():
            raise WorkspaceError(
                f"O {product.label} ainda não está ativado no projeto Google Cloud do ZaiZai. "
                "Peça ao administrador para ativar a API e o serviço MCP do produto.")
        if response.status_code == 401:
            raise WorkspaceError("A conexão Google expirou. Reconecte a conta em Plugins.")
        raise WorkspaceError(
            f"O Google recusou o acesso ao {product.label}"
            + (f": {detail}" if detail else ". Reconecte a conta ou confira se o arquivo é seu."))
    if len(response.content) > MAX_RESPONSE:
        raise WorkspaceError(f"O {product.label} devolveu uma resposta grande demais.")
    response.raise_for_status()
    kind = response.headers.get("content-type", "")
    message = (body_from_sse(response.text, 1) if "text/event-stream" in kind
               else response.json())
    if not isinstance(message, dict):
        raise WorkspaceError(f"Resposta inválida do {product.label}.")
    if isinstance(message.get("error"), dict):
        raise WorkspaceError(f"{product.label}: {str(message['error'].get('message') or 'erro')[:300]}")
    result = message.get("result")
    if not isinstance(result, dict):
        raise WorkspaceError(f"Resposta inválida do {product.label}.")
    raw = _raw_text(result)
    if result.get("isError"):
        raise WorkspaceError(f"{product.label}: {raw[:500]}")
    text = tool.shape(raw) if tool.shape else raw
    if not tool.read_only and len(text) > 1500:
        text = text[:1500]
    if len(text) > RESULT_LIMIT:
        text = text[:RESULT_LIMIT] + "\n…(resultado cortado)"
    return text or "Feito."


def _raw_text(result: dict[str, Any]) -> str:
    """Texto cru (sem o corte do mcp.result_text) para os formatadores lerem o JSON inteiro."""
    structured = result.get("structuredContent")
    if isinstance(structured, dict):
        return json.dumps(structured, ensure_ascii=False)
    parts = [item["text"] for item in result.get("content") or []
             if isinstance(item, dict) and item.get("type") == "text" and isinstance(item.get("text"), str)]
    return "\n".join(parts).strip() if parts else result_text(result)
