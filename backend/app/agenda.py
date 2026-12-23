"""Agenda de clientes: as regras da empresa, os horários livres e a marcação na Agenda Google.

A conta dos horários é do código, nunca da IA: o bot escolhe o serviço e o dia, e daqui sai o que está
livre. `plan` confere a regra e a agenda antes de a pessoa aprovar e outra vez na hora de executar.
"""

import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from typing import Annotated, Any, Literal, Self
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import httpx
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from .company import CompanyProfile
from .db import Connection
from .google_reads import CALENDAR_URL
from .providers import normalize

WEEKDAYS = ("segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo")
PLACES = {"presencial": "presencial", "online": "online, com link do Google Meet", "cliente": "no endereço do cliente"}
MAX_DAYS = 31
MAX_PAGES = 5
# Marca nos eventos criados aqui: remarcar e cancelar só mexem neles.
MARK = {"zaizai": "marcacao"}
EMAIL = re.compile(r"[^\s@,;<>]+@[^\s@,;<>]+\.[^\s@,;<>]+")
Clock = Annotated[str, StringConstraints(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")]
Busy = list[tuple[datetime, datetime]]


class AgendaError(Exception):
    """Motivo em português para o bot e para a pessoa. Nada foi alterado."""


class Service(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: Annotated[str, Field(min_length=1, max_length=80)]
    minutes: Annotated[int, Field(ge=5, le=600)]
    place: Literal["presencial", "online", "cliente"] = "presencial"


class Window(BaseModel):
    """Um período de atendimento. Pausa para o almoço são dois períodos no mesmo dia."""
    model_config = ConfigDict(extra="forbid")
    day: Annotated[int, Field(ge=0, le=6)]
    start: Clock
    end: Clock


class Rules(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    services: Annotated[list[Service], Field(min_length=1, max_length=20)]
    windows: Annotated[list[Window], Field(min_length=1, max_length=28)]
    buffer: Annotated[int, Field(ge=0, le=240)] = 0
    notice_hours: Annotated[int, Field(ge=0, le=720)] = 24
    ahead_days: Annotated[int, Field(ge=1, le=180)] = 60
    timezone: Literal["America/Sao_Paulo", "America/Manaus", "America/Rio_Branco", "America/Noronha"] = "America/Sao_Paulo"
    address: Annotated[str, Field(max_length=200)] = ""
    cancel: Annotated[str, Field(max_length=300)] = ""
    # Com o e-mail do cliente, o Google manda o convite e avisa mudança e cancelamento.
    invite: bool = True

    @model_validator(mode="after")
    def coherent(self) -> Self:
        if len({normalize(item.name) for item in self.services}) < len(self.services):
            raise ValueError("Dois serviços estão com o mesmo nome.")
        self.windows.sort(key=lambda item: (item.day, item.start))
        for item in self.windows:
            if item.end <= item.start:
                raise ValueError(f"O fim precisa ser depois do início ({WEEKDAYS[item.day]}).")
        for before, after in zip(self.windows, self.windows[1:], strict=False):
            if before.day == after.day and after.start < before.end:
                raise ValueError(f"Os horários se misturam ({WEEKDAYS[after.day]}).")
        return self

    @property
    def zone(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)


def load(conn: Connection, company_id: UUID) -> Rules | None:
    row = conn.execute("SELECT rules FROM company_agendas WHERE company_id = %s", (company_id,)).fetchone()
    return Rules(**row["rules"]) if row and row.get("rules") else None


def save(conn: Connection, company_id: UUID, user_id: UUID, rules: Rules) -> None:
    conn.execute(
        """INSERT INTO company_agendas (company_id, rules, updated_by) VALUES (%s, %s, %s)
           ON CONFLICT (company_id) DO UPDATE SET rules = EXCLUDED.rules, updated_by = EXCLUDED.updated_by,
               updated_at = clock_timestamp()""", (company_id, Jsonb(rules.model_dump()), user_id))


def minutes_in(value: str) -> int | None:
    """"50 min", "1 hora", "1h30" → minutos."""
    if found := re.search(r"\b(\d{1,2})\s?h(?:oras?)?(?:\s?(?:e\s?)?(\d{2}))?\b", value, re.IGNORECASE):
        return int(found[1]) * 60 + int(found[2] or 0) or None
    found = re.search(r"\b(\d{1,3})\s?min", value, re.IGNORECASE)
    return int(found[1]) if found else None


def suggested(profile: CompanyProfile) -> Rules:
    """Ponto de partida com o que a ficha já diz. A pessoa confere antes de salvar."""
    usual = minutes_in(profile.booking) or 60
    services: dict[str, Service] = {}
    for line in profile.services.splitlines():
        name = re.split(r"\s+[—–-]\s+|:|R\$", line.strip(" •*-"))[0].strip(" ,;-")[:80]
        if name and normalize(name) not in services:
            services[normalize(name)] = Service(name=name, minutes=min(max(minutes_in(line) or usual, 5), 600))
    return Rules(
        services=list(services.values())[:20] or [Service(name="Atendimento", minutes=min(max(usual, 5), 600))],
        windows=[Window(day=day, start=start, end=end) for day in range(5) for start, end in (("09:00", "12:00"), ("13:00", "18:00"))],
        address=profile.contact.splitlines()[0][:200] if profile.contact else "",
    )


def hours_text(rules: Rules) -> str:
    days: dict[int, list[str]] = {}
    for item in rules.windows:
        days.setdefault(item.day, []).append(f"{item.start}–{item.end}")
    return "; ".join(f"{WEEKDAYS[day]} {' e '.join(periods)}" for day, periods in days.items())


def text(rules: Rules) -> str:
    """As regras como os bots leem, junto da ficha. Valem mais que o texto livre da ficha."""
    services = "; ".join(f"{item.name} ({item.minutes} min, {PLACES[item.place]})" for item in rules.services)
    return "\n".join(filter(None, (
        f"Agenda, serviços e duração: {services}.",
        f"Agenda, quando atende: {hours_text(rules)}. Intervalo de {rules.buffer} min entre atendimentos. "
        f"Marca com {rules.notice_hours}h de antecedência e até {rules.ahead_days} dias à frente.",
        rules.cancel and f"Agenda, remarcação e cancelamento: {rules.cancel}",
        "Horário livre só com agenda_horarios. Sem essa ferramenta, não diga que um horário está livre.",
    )))


def service_of(rules: Rules, name: str) -> Service:
    wanted = normalize(name).strip()
    found = [item for item in rules.services if normalize(item.name) == wanted] or [
        item for item in rules.services if wanted and wanted in normalize(item.name)]
    if len(found) != 1:
        raise AgendaError(f"Qual serviço? A agenda tem: {', '.join(item.name for item in rules.services)}.")
    return found[0]


def when(moment: datetime) -> str:
    return f"{WEEKDAYS[moment.weekday()]}, {moment:%d/%m} às {moment:%H:%M}"


def clash(rules: Rules, start: datetime, end: datetime, busy: Busy) -> datetime | None:
    """O fim do compromisso que impede este horário, já com o intervalo entre atendimentos."""
    gap = timedelta(minutes=rules.buffer)
    ends = [stop for begin, stop in busy if begin - gap < end and start < stop + gap]
    return max(ends) + gap if ends else None


def windows_of(rules: Rules, day: date) -> list[tuple[datetime, datetime]]:
    return [(datetime.combine(day, time.fromisoformat(item.start), rules.zone),
             datetime.combine(day, time.fromisoformat(item.end), rules.zone))
            for item in rules.windows if item.day == day.weekday()]


def free(rules: Rules, minutes: int, busy: Busy, first: date, last: date, now: datetime) -> dict[date, list[str]]:
    """Horários livres por dia. Depois de um compromisso, recomeça no próximo quarto de hora."""
    soonest = now + timedelta(hours=rules.notice_hours)
    last = min(last, now.astimezone(rules.zone).date() + timedelta(days=rules.ahead_days))
    length, step = timedelta(minutes=minutes), timedelta(minutes=minutes + rules.buffer)
    days: dict[date, list[str]] = {}
    day = first
    while day <= last:
        for opens, closes in windows_of(rules, day):
            start = opens
            while start + length <= closes:
                if blocked := clash(rules, start, start + length, busy):
                    local = blocked.astimezone(rules.zone).replace(second=0, microsecond=0)
                    local += timedelta(minutes=1 if local < blocked else 0)
                    start = local + timedelta(minutes=-local.minute % 15)
                    continue
                if start >= soonest:
                    days.setdefault(day, []).append(f"{start:%H:%M}")
                start += step
        day += timedelta(days=1)
    return days


def moment_of(rules: Rules, value: str) -> datetime:
    try:
        found = datetime.fromisoformat(value)
    except ValueError as exc:
        raise AgendaError("Diga o dia e a hora no formato AAAA-MM-DDTHH:MM.") from exc
    # Sem fuso, é a hora do relógio da empresa.
    found = found.replace(tzinfo=rules.zone) if found.tzinfo is None else found.astimezone(rules.zone)
    return found.replace(second=0, microsecond=0)


def check(rules: Rules, start: datetime, minutes: int, busy_between: Callable[[datetime, datetime], Busy], now: datetime) -> datetime:
    """Confere um horário pelas regras e pela agenda e devolve o fim dele."""
    end = start + timedelta(minutes=minutes)
    if start < now + timedelta(hours=rules.notice_hours):
        raise AgendaError(f"{when(start).capitalize()} não respeita a antecedência de {rules.notice_hours}h da agenda.")
    if start.date() > now.astimezone(rules.zone).date() + timedelta(days=rules.ahead_days):
        raise AgendaError(f"A agenda só marca até {rules.ahead_days} dias à frente.")
    if not any(opens <= start and end <= closes for opens, closes in windows_of(rules, start.date())):
        raise AgendaError(f"{when(start).capitalize()} fica fora do atendimento, que é {hours_text(rules)}.")
    gap = timedelta(minutes=rules.buffer)
    if clash(rules, start, end, busy_between(start - gap, end + gap)):
        raise AgendaError(f"{when(start).capitalize()} já está ocupado ou encosta em outro compromisso. "
                          "Veja os livres com agenda_horarios.")
    return end


class Calendar:
    """O calendário principal da conta Google da pessoa."""

    def __init__(self, client: httpx.Client, headers: dict[str, str]) -> None:
        self.client, self.headers = client, headers

    def busy(self, begin: datetime, end: datetime, zone: ZoneInfo, skip: str = "") -> Busy:
        found: Busy = []
        page = ""
        for _ in range(MAX_PAGES):
            response = self.client.get(CALENDAR_URL, headers=self.headers, params={
                "timeMin": begin.isoformat(), "timeMax": end.isoformat(), "singleEvents": "true", "maxResults": 250,
                "fields": "nextPageToken,items(id,status,transparency,eventType,start,end,attendees(self,responseStatus))",
                **({"pageToken": page} if page else {}),
            })
            response.raise_for_status()
            payload = response.json()
            for item in payload.get("items", []):
                declined = any(guest.get("self") and guest.get("responseStatus") == "declined"
                               for guest in item.get("attendees", []))
                if (item.get("id") == skip or item.get("status") == "cancelled" or declined
                        or item.get("transparency") == "transparent" or item.get("eventType") == "workingLocation"):
                    continue
                found.append((instant(item["start"], zone), instant(item["end"], zone)))
            page = payload.get("nextPageToken") or ""
            if not page:
                return found
        # Agenda pela metade mostraria como livre um horário ocupado.
        raise AgendaError("Há compromissos demais nesse período. Peça menos dias.")

    def booked(self, event_id: str) -> dict[str, Any]:
        response = self.client.get(f"{CALENDAR_URL}/{event_id}", headers=self.headers)
        if response.status_code in {404, 410}:
            raise AgendaError("Não achei esse horário na agenda. Consulte de novo com agenda_consultar.")
        response.raise_for_status()
        event = response.json()
        if event.get("status") == "cancelled":
            raise AgendaError("Esse horário já foi cancelado.")
        if not is_booking(event):
            raise AgendaError("Só mudo horários marcados por mim. Este compromisso, a pessoa altera na Agenda Google.")
        return event


def is_booking(event: dict[str, Any]) -> bool:
    return MARK.items() <= event.get("extendedProperties", {}).get("private", {}).items()


def instant(value: dict[str, str], zone: ZoneInfo) -> datetime:
    if "dateTime" in value:
        return datetime.fromisoformat(value["dateTime"])
    return datetime.combine(date.fromisoformat(value["date"]), time(), zone)


def guests_of(event: dict[str, Any]) -> str:
    return ", ".join(item["email"] for item in event.get("attendees", []) if item.get("email") and not item.get("self"))


@dataclass(frozen=True)
class Plan:
    """O que vai acontecer, em uma frase para a pessoa aprovar, e a chamada que faz acontecer."""
    notice: str
    status: str
    method: str
    path: str = ""
    params: dict[str, str] = field(default_factory=dict)
    body: dict[str, Any] | None = None

    def execute(self, calendar: Calendar) -> dict[str, Any]:
        response = calendar.client.request(
            self.method, CALENDAR_URL + self.path, headers=calendar.headers, params=self.params,
            **({"json": self.body} if self.body else {}))
        if self.method == "DELETE" and response.status_code == 410:
            raise AgendaError("Esse horário já foi cancelado.")
        response.raise_for_status()
        event = response.json() if self.method != "DELETE" else {}
        return {"status": self.status, "resumo": self.notice,
                **({"event_id": event["id"]} if event.get("id") else {}),
                **({"meeting": event["hangoutLink"]} if event.get("hangoutLink") else {}),
                **({"url": event["htmlLink"]} if event.get("htmlLink") else {})}


def told(emails: str, kind: str = "avisa") -> str:
    return f"O Google {kind} {emails} por e-mail." if emails else "O cliente não recebe aviso do Google."


def book(rules: Rules, arguments: dict[str, Any], busy_between: Callable[[datetime, datetime], Busy], now: datetime) -> Plan:
    service = service_of(rules, arguments["servico"])
    start = moment_of(rules, arguments["quando"])
    place = arguments.get("local", "").strip() if service.place == "cliente" else rules.address if service.place == "presencial" else ""
    if service.place == "cliente" and not place:
        raise AgendaError("Este serviço é no endereço do cliente. Pergunte o endereço antes de marcar.")
    end = check(rules, start, service.minutes, busy_between, now)
    client = arguments["cliente"].strip()
    email = arguments.get("email", "").strip() if rules.invite else ""
    phone = arguments.get("telefone", "").strip()
    body: dict[str, Any] = {
        "summary": f"{service.name} - {client}",
        "start": {"dateTime": start.isoformat(), "timeZone": rules.timezone},
        "end": {"dateTime": end.isoformat(), "timeZone": rules.timezone},
        # O convidado lê esta descrição.
        "description": "\n".join(filter(None, (
            arguments.get("recado", "").strip(), phone and f"Telefone: {phone}", rules.cancel))),
        "extendedProperties": {"private": MARK},
        "guestsCanInviteOthers": False, "guestsCanSeeOtherGuests": False,
    }
    if place:
        body["location"] = place
    if email:
        body["attendees"] = [{"email": email, "displayName": client}]
    if service.place == "online":
        body["conferenceData"] = {"createRequest": {
            "requestId": uuid4().hex, "conferenceSolutionKey": {"type": "hangoutsMeet"}}}
    where = f"em {place}" if place else PLACES[service.place]
    return Plan(
        notice=f"{service.name} com {client}: {when(start)}, até {end:%H:%M}, {where}. {told(email, 'manda o convite para')}",
        status="marcado", method="POST", body=body,
        params={"sendUpdates": "all" if email else "none", "conferenceDataVersion": "1"})


def plan(calendar: Calendar, rules: Rules, name: str, arguments: dict[str, Any], now: datetime) -> Plan:
    """Confere tudo sem mudar nada. O que não dá para fazer vira AgendaError."""
    if name == "agenda_marcar":
        return book(rules, arguments, lambda begin, end: calendar.busy(begin, end, rules.zone), now)
    event = calendar.booked(arguments["event_id"])
    path, guests = f"/{arguments['event_id']}", guests_of(event)
    send = {"sendUpdates": "all" if guests else "none"}
    title, before = str(event.get("summary") or "Horário"), instant(event["start"], rules.zone).astimezone(rules.zone)
    if name == "agenda_cancelar":
        return Plan(notice=f"Cancelar {title}, {when(before)}. {told(guests)}", status="cancelado", method="DELETE",
                    path=path, params=send)
    minutes = int((instant(event["end"], rules.zone) - before).total_seconds() // 60)
    start = moment_of(rules, arguments["quando"])
    end = check(rules, start, minutes, lambda begin, stop: calendar.busy(begin, stop, rules.zone, skip=arguments["event_id"]), now)
    return Plan(
        notice=f"{title}: sai de {when(before)} e vai para {when(start)}, até {end:%H:%M}. {told(guests)}",
        status="remarcado", method="PATCH", path=path, params=send,
        body={"start": {"dateTime": start.isoformat(), "timeZone": rules.timezone},
              "end": {"dateTime": end.isoformat(), "timeZone": rules.timezone}})


def slots(rules: Rules, service: Service, busy_between: Callable[[datetime, datetime], Busy],
          first: date, last: date, now: datetime) -> list[dict[str, Any]]:
    gap = timedelta(minutes=rules.buffer)
    busy = busy_between(datetime.combine(first, time(), rules.zone) - gap,
                        datetime.combine(last + timedelta(days=1), time(), rules.zone) + gap)
    return [{"data": day.isoformat(), "dia": WEEKDAYS[day.weekday()], "livres": hours}
            for day, hours in free(rules, service.minutes, busy, first, last, now).items()]


def search(calendar: Calendar, rules: Rules, arguments: dict[str, Any], now: datetime) -> dict[str, Any]:
    service = service_of(rules, arguments["servico"])
    today = now.astimezone(rules.zone).date()
    first = max(today, date.fromisoformat(arguments["inicio"])) if "inicio" in arguments else today
    last = date.fromisoformat(arguments["fim"]) if "fim" in arguments else first + timedelta(days=6)
    if not timedelta(0) <= last - first < timedelta(MAX_DAYS):
        raise AgendaError(f"Peça um período de até {MAX_DAYS} dias, a partir de hoje.")
    found = slots(rules, service, lambda begin, end: calendar.busy(begin, end, rules.zone), first, last, now)
    return {"servico": service.name, "minutos": service.minutes, "horarios": found}


def call(conn: Connection, company_id: UUID, user_id: UUID, calendar: Calendar, name: str,
         arguments: dict[str, Any], *, dry: bool) -> str:
    """Roda uma ferramenta da agenda. dry: só confere e devolve a frase para a pessoa aprovar."""
    with conn.transaction():
        rules = load(conn, company_id)
    if rules is None:
        raise AgendaError("As regras da agenda ainda não foram definidas em Empresa.")
    now = datetime.now(timezone.utc)
    if name not in WRITE_TOOLS:
        return json.dumps(search(calendar, rules, arguments, now), ensure_ascii=False)
    if dry:
        return plan(calendar, rules, name, arguments, now).notice
    # Dois bots da mesma pessoa não marcam ao mesmo tempo: o segundo já vê o horário ocupado.
    lock = f"agenda:{user_id}"
    with conn.transaction():
        conn.execute("SELECT pg_advisory_lock(hashtextextended(%s, 0))", (lock,))
    try:
        return json.dumps(plan(calendar, rules, name, arguments, now).execute(calendar), ensure_ascii=False)
    finally:
        with conn.transaction():
            conn.execute("SELECT pg_advisory_unlock(hashtextextended(%s, 0))", (lock,))


def confirmation(rules: Rules, service: Service, client: str, start: datetime) -> str:
    """A mensagem que acompanha a marcação, para a pessoa ver na simulação."""
    first_name = client.split()[0] if client.split() else "tudo bem"
    place = f"em {rules.address}" if service.place == "presencial" and rules.address else {
        "presencial": "aqui com a gente", "online": "online, pelo link do Google Meet", "cliente": "no seu endereço"}[service.place]
    return (f"Oi, {first_name}! Seu horário está marcado: {service.name}, {when(start)} ({service.minutes} min), {place}."
            + (f" {rules.cancel}" if rules.cancel else ""))


TOOLS: dict[str, tuple[str, dict[str, Any], tuple[str, ...]]] = {
    "agenda_horarios": (
        "Veja os horários livres de um serviço, já com duração, intervalo, antecedência e compromissos. Use sempre antes "
        "de oferecer horário a um cliente. inicio e fim são AAAA-MM-DD; sem eles, os próximos 7 dias.",
        {"servico": {"type": "string", "minLength": 1, "maxLength": 80},
         "inicio": {"type": "string"}, "fim": {"type": "string"}}, ("servico",)),
    "agenda_marcar": (
        "Marque um cliente em um horário livre. quando é AAAA-MM-DDTHH:MM. Com email, o Google manda o convite ao cliente; "
        "só use o e-mail que ele informou. local é o endereço do cliente, se o serviço for lá. recado aparece para o "
        "cliente: nada interno. Depois, rascunhe a mensagem de confirmação para a pessoa enviar.",
        {"servico": {"type": "string", "minLength": 1, "maxLength": 80},
         "quando": {"type": "string", "minLength": 16, "maxLength": 40},
         "cliente": {"type": "string", "minLength": 1, "maxLength": 80},
         "email": {"type": "string", "maxLength": 254}, "telefone": {"type": "string", "maxLength": 30},
         "local": {"type": "string", "maxLength": 200}, "recado": {"type": "string", "maxLength": 500}},
        ("servico", "quando", "cliente")),
    "agenda_remarcar": (
        "Mude o horário de um cliente marcado com agenda_marcar. event_id vem de agenda_consultar. Quem recebeu convite "
        "é avisado pelo Google.",
        {"event_id": {"type": "string", "minLength": 5, "maxLength": 200},
         "quando": {"type": "string", "minLength": 16, "maxLength": 40}}, ("event_id", "quando")),
    "agenda_cancelar": (
        "Cancele um horário marcado com agenda_marcar. event_id vem de agenda_consultar. Quem recebeu convite é avisado "
        "pelo Google.",
        {"event_id": {"type": "string", "minLength": 5, "maxLength": 200}}, ("event_id",)),
}
WRITE_TOOLS = frozenset(TOOLS) - {"agenda_horarios"}


def schema(name: str) -> dict[str, Any]:
    _, properties, required = TOOLS[name]
    return {"type": "object", "properties": properties, "required": list(required), "additionalProperties": False}


def arguments_ok(name: str, arguments: dict[str, Any]) -> bool:
    _, properties, required = TOOLS[name]
    if not set(required) <= set(arguments) <= set(properties):
        return False
    for key, value in arguments.items():
        limits = properties[key]
        if not isinstance(value, str) or not limits.get("minLength", 0) <= len(value.strip()) or len(value) > limits.get("maxLength", 10):
            return False
        if key not in {"local", "recado"} and re.search(r"[\r\n]", value):
            return False
        if key in {"inicio", "fim"}:
            try:
                date.fromisoformat(value)
            except ValueError:
                return False
    event_id, email = arguments.get("event_id", "aaaaa"), arguments.get("email", "").strip()
    return re.fullmatch(r"[A-Za-z0-9_]+", event_id) is not None and (not email or EMAIL.fullmatch(email) is not None)
