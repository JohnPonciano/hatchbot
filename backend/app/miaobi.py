"""Motor de slides opcional: Miaobi/Quanmiao PPT Generation (API AiMiaoBi).

É um serviço pago e separado do Model Studio, com autenticação AccessKey (AK/SK).
Fica DESLIGADO por padrão: sem configuração, a geração de PPTX usa a engine própria
(office.build_structured_pptx). Quando configurado, tentamos o Miaobi e, em qualquer
falha, caímos de volta na engine própria — o pedido nunca fica sem arquivo por causa
de um serviço externo indisponível.

Fluxo backend-only (processType=3): InitiatePptCreationV2 -> (GetPptInfo) ->
GetPptArtifactExportResult -> download do .pptx. O SDK oficial é importado de forma
preguiçosa para que o módulo e os testes não dependam dele instalado.

PENDENTE antes de usar em produção: ativar o serviço pago, fornecer AK/SK e workspace,
e confirmar disponibilidade na região internacional (o endpoint padrão é cn-beijing).
"""

import io
import logging
import os
import re
import time
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import urlsplit
from uuid import uuid4

import httpx

from .providers import FileContent

logger = logging.getLogger(__name__)

MAX_BYTES = 10 * 1024 * 1024
DEFAULT_ENDPOINT = "aimiaobi.cn-beijing.aliyuncs.com"
# Links de exportação ficam em OSS da Alibaba. Só baixamos desses hosts, via HTTPS.
OSS_HOST = re.compile(r"(?:[\w-]+\.)*oss-[\w-]+\.aliyuncs\.com")


class MiaobiError(Exception):
    pass


@dataclass(frozen=True)
class Settings:
    access_key_id: str
    access_key_secret: str
    workspace_id: str
    endpoint: str
    template_id: int | None
    deadline_seconds: float


def configured() -> Settings | None:
    """Só liga com a flag explícita e todas as credenciais presentes."""
    if os.getenv("MIAOBI_ENABLED", "0").strip().lower() not in {"1", "true", "on"}:
        return None
    key_id = os.getenv("MIAOBI_ACCESS_KEY_ID", "").strip()
    secret = os.getenv("MIAOBI_ACCESS_KEY_SECRET", "").strip()
    workspace = os.getenv("MIAOBI_WORKSPACE_ID", "").strip()
    if not key_id or not secret or not workspace:
        return None
    endpoint = os.getenv("MIAOBI_ENDPOINT", "").strip() or DEFAULT_ENDPOINT
    if urlsplit(f"https://{endpoint}").hostname != endpoint or "/" in endpoint:
        return None
    template_raw = os.getenv("MIAOBI_TEMPLATE_ID", "").strip()
    template_id = int(template_raw) if template_raw.isdigit() else None
    try:
        deadline = float(os.getenv("MIAOBI_TIMEOUT", "90"))
    except ValueError:
        deadline = 90.0
    return Settings(key_id, secret, workspace, endpoint, template_id, max(15.0, min(deadline, 240.0)))


def outline_from_content(content: FileContent) -> str:
    """Markdown de outline que o Miaobi espera. Prefere slides estruturados; senão o texto."""
    if content.slides:
        lines: list[str] = []
        for index, slide in enumerate(content.slides):
            prefix = "#" if index == 0 else "##"
            lines.append(f"{prefix} {slide.title}")
            if slide.subtitle:
                lines.append(slide.subtitle)
            for item in slide.items:
                lines.append(f"- {item}")
            if slide.layout == "table" and slide.table:
                header = " | ".join(slide.table[0])
                lines.append(f"- Tabela: {header}")
            if slide.layout == "chart" and slide.chart:
                unit = f" ({slide.chart.unit})" if slide.chart.unit else ""
                pairs = ", ".join(f"{label}: {value}" for label, value
                                  in zip(slide.chart.labels, slide.chart.values))
                lines.append(f"- Dados{unit}: {pairs}")
        outline = "\n".join(lines)
    else:
        outline = content.text.strip()
    if not outline:
        raise MiaobiError("Sem conteúdo para gerar a apresentação.")
    return outline[:8000]


def export_url(value: object) -> str:
    if not isinstance(value, str):
        return ""
    try:
        url = urlsplit(value)
        host = url.hostname or ""
        if (url.scheme == "https" and not url.username and not url.password
                and url.port in {None, 443} and OSS_HOST.fullmatch(host)):
            return value
    except ValueError:
        pass
    return ""


def looks_like_pptx(data: bytes) -> bool:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            return "ppt/presentation.xml" in archive.namelist()
    except (zipfile.BadZipFile, OSError):
        return False


def download(url: str) -> bytes:
    safe = export_url(url)
    if not safe:
        raise MiaobiError("O Miaobi devolveu um link de exportação inválido.")
    result = bytearray()
    try:
        with httpx.Client(timeout=30, follow_redirects=False, trust_env=False) as client:
            with client.stream("GET", safe) as response:
                response.raise_for_status()
                for chunk in response.iter_bytes(64 * 1024):
                    result.extend(chunk)
                    if len(result) > MAX_BYTES:
                        raise MiaobiError("O PPTX exportado passou do limite de 10 MB.")
    except httpx.HTTPError as exc:
        raise MiaobiError("O arquivo exportado expirou ou ficou indisponível.") from exc
    return bytes(result)


# Transporte: três chamadas que devolvem dicts simples. A implementação real usa o SDK
# oficial; os testes injetam um fake. Assim a orquestração é testável sem credenciais.
Transport = Callable[[str, dict], dict]


def generate_pptx(
    content: FileContent,
    settings: Settings,
    transport: Transport,
    downloader: Callable[[str], bytes] = download,
    *,
    sleep: Callable[[float], None] = time.sleep,
) -> bytes:
    outline = outline_from_content(content)
    task_id = str(uuid4())
    initiated = transport("InitiatePptCreationV2", {
        "WorkspaceId": settings.workspace_id,
        "TaskId": task_id,
        "ProcessType": 3,
        "Outline": outline,
        **({"PptTemplateId": settings.template_id} if settings.template_id else {}),
    })
    export_task_id = initiated.get("ExportTaskId") or ""
    deadline = time.monotonic() + settings.deadline_seconds
    while not export_task_id and time.monotonic() < deadline:
        sleep(3)
        info = transport("GetPptInfo", {"WorkspaceId": settings.workspace_id, "TaskId": task_id})
        export_task_id = info.get("ExportTaskId") or ""
        if info.get("ExportFileLink"):
            return _finish(info["ExportFileLink"], downloader)
    if not export_task_id:
        raise MiaobiError("O Miaobi não iniciou a exportação a tempo.")
    while time.monotonic() < deadline:
        result = transport("GetPptArtifactExportResult", {
            "WorkspaceId": settings.workspace_id, "ExportTaskId": export_task_id,
        })
        links = result.get("ExportFileLink") or []
        if links:
            return _finish(links, downloader)
        sleep(3)
    raise MiaobiError("A exportação do Miaobi passou do tempo limite.")


def _finish(links: object, downloader: Callable[[str], bytes]) -> bytes:
    if not isinstance(links, list) or not links:
        raise MiaobiError("O Miaobi não devolveu o arquivo exportado.")
    data = downloader(links[0])
    if not looks_like_pptx(data):
        raise MiaobiError("O Miaobi devolveu um arquivo que não é um PPTX válido.")
    return data


def sdk_transport(settings: Settings) -> Transport:
    """Implementação real com o SDK oficial AiMiaoBi (métodos gerados, assinatura correta).

    Import preguiçoso: o módulo e os testes não exigem o SDK instalado. Os nomes de
    método/modelo seguem o padrão do SDK Python; uma vez ativado o serviço, faça um
    smoke test real para confirmar o formato de chamada na região escolhida.
    """
    try:
        from alibabacloud_aimiaobi20230801 import models as amb_models
        from alibabacloud_aimiaobi20230801.client import Client
        from alibabacloud_tea_openapi import models as open_api_models
    except ImportError as exc:  # pragma: no cover - dependência opcional
        raise MiaobiError("SDK do Miaobi não instalado.") from exc

    client = Client(open_api_models.Config(
        access_key_id=settings.access_key_id,
        access_key_secret=settings.access_key_secret,
        endpoint=settings.endpoint,
    ))
    # action -> (classe de request, método do client, campos snake_case aceitos)
    routes = {
        "InitiatePptCreationV2": ("InitiatePptCreationV2Request", "initiate_ppt_creation_v2",
                                  {"WorkspaceId": "workspace_id", "TaskId": "task_id",
                                   "ProcessType": "process_type", "Outline": "outline",
                                   "PptTemplateId": "ppt_template_id"}),
        "GetPptInfo": ("GetPptInfoRequest", "get_ppt_info",
                       {"WorkspaceId": "workspace_id", "TaskId": "task_id"}),
        "GetPptArtifactExportResult": ("GetPptArtifactExportResultRequest", "get_ppt_artifact_export_result",
                                       {"WorkspaceId": "workspace_id", "ExportTaskId": "export_task_id"}),
    }

    def call(action: str, params: dict) -> dict:
        try:
            request_name, method_name, fields = routes[action]
            request_cls = getattr(amb_models, request_name)
            kwargs = {fields[key]: value for key, value in params.items() if key in fields}
            response = getattr(client, method_name)(request_cls(**kwargs))
            body = response.body.to_map()
            if not body.get("Success", False):
                raise MiaobiError(body.get("Message") or "Falha na API do Miaobi.")
            return body.get("Data") or {}
        except MiaobiError:
            raise
        except Exception as exc:  # noqa: BLE001 - SDK lança vários tipos de erro
            raise MiaobiError(f"Falha ao chamar o Miaobi: {exc}") from exc

    return call


def try_generate(content: FileContent) -> bytes | None:
    """Ponto de entrada usado na entrega. None = não configurado ou falhou (usar fallback)."""
    settings = configured()
    if settings is None:
        return None
    try:
        return generate_pptx(content, settings, sdk_transport(settings))
    except MiaobiError as exc:
        logger.warning("Miaobi indisponível, usando engine própria: %s", exc)
        return None
    except Exception:  # noqa: BLE001 - nunca derrubar a entrega por causa do serviço externo
        logger.warning("Erro inesperado no Miaobi, usando engine própria", exc_info=True)
        return None
