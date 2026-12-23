"""Leitura do Gmail e da Agenda: buscar e abrir e-mails e consultar compromissos por período."""

import base64
import json
import re
from datetime import date, datetime, time, timedelta
from html import unescape
from typing import Any
from zoneinfo import ZoneInfo

import httpx

GMAIL_URL = "https://gmail.googleapis.com/gmail/v1/users/me/messages"
CALENDAR_URL = "https://www.googleapis.com/calendar/v3/calendars/primary/events"
TIMEZONE = ZoneInfo("America/Sao_Paulo")
MAX_ITEMS = 25
MAX_DAYS = 366
MAX_BODY = 7000
TOOLS: dict[str, tuple[str, str, dict[str, Any]]] = {
    "agenda_consultar": (
        "agenda",
        "Leia compromissos da Agenda Google. Sem datas, traz os próximos 7 dias. Use inicio e fim "
        "(AAAA-MM-DD, os dois incluídos) para outro período e busca para achar por nome ou pessoa.",
        {"inicio": {"type": "string"}, "fim": {"type": "string"},
         "busca": {"type": "string", "maxLength": 100}}),
    "email_consultar": (
        "gmail",
        "Leia id, assunto, remetente, data e resumo de e-mails. Sem busca, traz os 10 mais recentes da "
        "caixa de entrada. busca aceita a sintaxe do Gmail, como from:ana has:attachment "
        "after:2026/01/31 is:unread. Use o id em email_ler ou email_organizar.",
        {"busca": {"type": "string", "maxLength": 200}}),
    "email_ler": (
        "gmail", "Leia o texto completo de um e-mail e o nome dos anexos, pelo id de email_consultar.",
        {"message_id": {"type": "string", "minLength": 1, "maxLength": 64}}),
}


def schema(name: str) -> dict[str, Any]:
    properties = TOOLS[name][2]
    return {"type": "object", "properties": properties, "additionalProperties": False,
            **({"required": ["message_id"]} if name == "email_ler" else {})}


def _day(value: Any) -> date | None:
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        return None


def arguments_ok(name: str, arguments: dict[str, Any]) -> bool:
    if not set(arguments) <= set(TOOLS[name][2]):
        return False
    if name == "email_ler":
        message_id = arguments.get("message_id")
        return isinstance(message_id, str) and message_id.isalnum() and len(message_id) <= 64
    search = arguments.get("busca", "")
    if not isinstance(search, str) or len(search) > 200:
        return False
    days = [_day(arguments[key]) for key in ("inicio", "fim") if key in arguments]
    return None not in days and (len(days) < 2 or timedelta(0) <= days[1] - days[0] <= timedelta(MAX_DAYS))


ANSWERS = {"accepted": "confirmou", "declined": "recusou", "tentative": "talvez", "needsAction": "sem resposta"}


def _booking(item: dict[str, Any]) -> dict[str, str]:
    """Horário de cliente marcado pelo ZaiZai: o id para remarcar, o recado e a resposta ao convite."""
    if item.get("extendedProperties", {}).get("private", {}).get("zaizai") != "marcacao":
        return {}
    answers = [ANSWERS.get(guest.get("responseStatus", ""), "sem resposta")
               for guest in item.get("attendees", []) if not guest.get("self")]
    return {"event_id": str(item.get("id", "")), "notes": str(item.get("description", ""))[:200],
            "convite": ", ".join(answers) or "não enviado"}


def _calendar(client: httpx.Client, headers: dict[str, str], arguments: dict[str, Any]) -> Any:
    now = datetime.now(TIMEZONE)
    first, last = _day(arguments.get("inicio")), _day(arguments.get("fim"))
    begin = datetime.combine(first, time(), TIMEZONE) if first else now
    # Só o fim no passado não faz sentido a partir de agora: vale o dia inteiro dele.
    if last and not first and last < now.date():
        begin = datetime.combine(last, time(), TIMEZONE)
    end = (datetime.combine(last + timedelta(days=1), time(), TIMEZONE) if last
           else begin + timedelta(days=7))
    response = client.get(CALENDAR_URL, headers=headers, params={
        "timeMin": begin.isoformat(), "timeMax": end.isoformat(), "singleEvents": "true",
        "orderBy": "startTime", "maxResults": MAX_ITEMS,
        **({"q": arguments["busca"].strip()} if arguments.get("busca", "").strip() else {}),
        "fields": "items(id,summary,start,end,location,hangoutLink,htmlLink,description,extendedProperties,"
                  "attendees(email,self,responseStatus))",
    })
    response.raise_for_status()
    return [{
        "title": item.get("summary") or "(sem título)",
        "start": item.get("start", {}).get("dateTime") or item.get("start", {}).get("date", ""),
        "end": item.get("end", {}).get("dateTime") or item.get("end", {}).get("date", ""),
        **({"location": str(item["location"])[:200]} if item.get("location") else {}),
        **({"meeting": item["hangoutLink"]} if item.get("hangoutLink") else {}),
        **_booking(item),
        "url": item.get("htmlLink", ""),
    } for item in response.json().get("items", [])[:MAX_ITEMS]]


def _headers(message: dict[str, Any]) -> dict[str, str]:
    found = {item["name"].lower(): item["value"] for item in message.get("payload", {}).get("headers", [])}
    return {key: found.get(key, "") for key in ("subject", "from", "to", "date")}


def _mails(client: httpx.Client, headers: dict[str, str], arguments: dict[str, Any]) -> Any:
    search = arguments.get("busca", "").strip()
    response = client.get(GMAIL_URL, headers=headers, params={
        "q": search or "in:inbox newer_than:14d", "maxResults": 10})
    response.raise_for_status()
    mails = []
    for item in response.json().get("messages", [])[:10]:
        message_id = item.get("id", "")
        if not isinstance(message_id, str) or not message_id.isalnum():
            continue
        answer = client.get(f"{GMAIL_URL}/{message_id}", headers=headers, params={
            "format": "metadata", "metadataHeaders": ["Subject", "From", "Date"]})
        answer.raise_for_status()
        message = answer.json()
        fields = _headers(message)
        mails.append({"id": message_id, "subject": fields["subject"], "from": fields["from"],
                      "date": fields["date"], "snippet": unescape(message.get("snippet", ""))[:300]})
    return mails


def _html_text(value: str) -> str:
    value = re.sub(r"(?is)<(script|style|head)\b.*?</\1>", " ", value)
    value = re.sub(r"(?i)<(br|/p|/div|/tr|/li|/h[1-6])\b[^>]*>", "\n", value)
    return unescape(re.sub(r"<[^>]+>", " ", value))


def _parts(part: dict[str, Any], texts: dict[str, list[str]], files: list[str]) -> None:
    if part.get("filename"):
        files.append(str(part["filename"])[:200])
    elif part.get("mimeType") in ("text/plain", "text/html") and part.get("body", {}).get("data"):
        data = part["body"]["data"]
        text = base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)).decode("utf-8", "replace")
        texts[part["mimeType"]].append(text)
    for child in part.get("parts") or []:
        _parts(child, texts, files)


def _mail(client: httpx.Client, headers: dict[str, str], message_id: str) -> Any:
    response = client.get(f"{GMAIL_URL}/{message_id}", headers=headers, params={"format": "full"})
    response.raise_for_status()
    message = response.json()
    texts: dict[str, list[str]] = {"text/plain": [], "text/html": []}
    files: list[str] = []
    _parts(message.get("payload", {}), texts, files)
    body = "\n".join(texts["text/plain"]) or _html_text("\n".join(texts["text/html"]))
    body = re.sub(r"[ \t\xa0]+", " ", body)
    body = re.sub(r" ?\n ?", "\n", body)
    body = re.sub(r"\n{3,}", "\n\n", body).strip() or unescape(message.get("snippet", ""))
    return {"id": message_id, **_headers(message), "attachments": files[:20],
            "body": body[:MAX_BODY] + ("\n…(cortado)" if len(body) > MAX_BODY else "")}


def read(client: httpx.Client, headers: dict[str, str], name: str, arguments: dict[str, Any]) -> str:
    if name == "email_ler":
        return json.dumps(_mail(client, headers, arguments["message_id"]), ensure_ascii=False)
    items = (_calendar if name == "agenda_consultar" else _mails)(client, headers, arguments)
    # Corta por item, nunca no meio: o texto continua sendo um JSON que a tela sabe mostrar.
    while len(text := json.dumps(items, ensure_ascii=False)) > 7000:
        items.pop()
    return text


def _items(text: str, key: str) -> list[dict[str, Any]]:
    try:
        data = json.loads(text)
    except ValueError:
        return []
    found = data.get(key) if isinstance(data, dict) else data
    return [item for item in found if isinstance(item, dict)] if isinstance(found, list) else []


def agenda_lines(text: str) -> list[str]:
    """Compromissos em linhas de Markdown, para quem posta sem passar pelo modelo."""
    lines = []
    for item in _items(text, "items"):
        start = str(item.get("start") or "")
        try:
            hour = datetime.fromisoformat(start).astimezone(TIMEZONE).strftime("%H:%M") if "T" in start else ""
        except ValueError:
            hour = ""
        place = f" ({item['location']})" if item.get("location") else ""
        lines.append(f"- {hour or 'Dia todo'}: {item.get('title')}{place}")
    return lines


def task_lines(text: str) -> list[str]:
    lines = []
    for item in _items(text, "tasks"):
        day = _day(str(item.get("deadlineDate") or item.get("scheduledDate") or ""))
        lines.append(f"- {item.get('title') or '(sem título)'}" + (f" (até {day:%d/%m})" if day else ""))
    return lines
