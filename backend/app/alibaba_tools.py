"""Tool support for the Alibaba Cloud Model Studio OpenAI-compatible APIs."""

import re
from urllib.parse import urlsplit


# https://www.alibabacloud.com/help/en/model-studio/qwen-api-via-openai-responses
# Models outside this table can have basic Responses compatibility without built-in tools.
RESPONSES_QWEN = frozenset({
    "qwen4-max", "qwen4-35b-a3b",
    "qwen3.8-max", "qwen3.8-flash", "qwen3.8-2.4t-a95b", "qwen3.8-27b",
    "qwen3.7-max", "qwen3.7-plus", "qwen3.7-flash",
    "qwen3.6-plus", "qwen3.6-flash", "qwen3.6-35b-a3b",
    "qwen3.5-plus", "qwen3.5-flash", "qwen3.5-27b", "qwen3.5-35b-a3b",
    "qwen3.5-122b-a10b", "qwen3.5-397b-a17b",
})


def model_studio(base_url: str) -> bool:
    endpoint = urlsplit(base_url)
    host = endpoint.hostname or ""
    return (
        endpoint.scheme == "https"
        and endpoint.path.rstrip("/") == "/compatible-mode/v1"
        and not host.startswith(("coding-plan.", "token-plan."))
        and bool(re.fullmatch(r"(?:dashscope(?:-[\w-]+)?|[\w-]+\.[\w-]+\.maas)\.aliyuncs\.com", host))
    )


def media_studio(base_url: str) -> bool:
    """Geração de imagem/vídeo do Model Studio, inclusive nos hosts token-plan/coding-plan.

    Os builtins de Responses continuam restritos (model_studio), mas mídia usa a API
    multimodal-generation, que esses hosts também expõem com a mesma chave.
    """
    endpoint = urlsplit(base_url)
    host = endpoint.hostname or ""
    return (
        endpoint.scheme == "https"
        and endpoint.path.rstrip("/") == "/compatible-mode/v1"
        and bool(re.fullmatch(r"(?:dashscope(?:-[\w-]+)?|[\w-]+\.[\w-]+\.maas)\.aliyuncs\.com", host))
    )


def model_family(model: str) -> str:
    # The API lists snapshots such as qwen3.8-max-0902 and qwen3.7-plus-2026-05-26.
    return re.sub(r"-(?:\d{4}-\d{2}-\d{2}|\d{4}|latest|preview)$", "", model)


def media_url(value: object) -> str:
    if not isinstance(value, str):
        return ""
    try:
        url = urlsplit(value)
        host = url.hostname or ""
        if (url.scheme == "https" and not url.username and not url.password
                and url.port in {None, 443}
                and re.fullmatch(r"dashscope-result-[a-z0-9-]+\.oss-[a-z0-9-]+\.aliyuncs\.com", host)):
            return value
    except ValueError:
        pass
    return ""


def chat_search_supported(model: str) -> bool:
    # https://www.alibabacloud.com/help/en/model-studio/web-search
    family = model_family(model)
    return (
        family in {
            "qwen-plus", "qwen-flash", "qwen-max", "qwen-turbo", "qwen3.6-27b", "qwen3.8-omni-flash",
        }
        or (family in RESPONSES_QWEN and family.startswith(("qwen3.5-", "qwen3.6-", "qwen3.7-")))
    )
