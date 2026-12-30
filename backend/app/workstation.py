"""Máquina de desenvolvimento dos bots: configuração (repositório, agente, chaves) e cliente do
serviço workstation. O serviço roda o agente de código num usuário isolado por bot; daqui só
saem pedidos autenticados por WORKSTATION_TOKEN, sempre depois de a API conferir o dono do bot.
"""

import os
import re
import secrets
import unicodedata
from dataclasses import dataclass, field
from typing import Annotated, Any, Literal
from uuid import UUID

import httpx
from pydantic import BaseModel, ConfigDict, Field, SecretStr, StringConstraints, field_validator

from .db import Connection
from .integrations import IntegrationOwner, load_integration
from .secret_store import decrypt_key, encrypt_key

Agent = Literal["opencode", "claude", "codex", "qwen", "demo"]
REPO = re.compile(r"^[A-Za-z0-9_-][A-Za-z0-9_.-]{0,99}/[A-Za-z0-9_-][A-Za-z0-9_.-]{0,99}$")
BRANCH = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,99}$")
AGENT_LABELS = {"opencode": "OpenCode", "claude": "Claude Code", "codex": "Codex",
                "qwen": "Qwen Code", "demo": "Demonstração"}
# Agentes que falam com a API compatível com OpenAI do servidor (Alibaba por padrão).
SERVER_ENDPOINT_AGENTS = {"opencode", "qwen"}
# Sem repositório: a pasta de trabalho da empresa, um git local na máquina, sem GitHub.
LOCAL_LABEL = "pasta de trabalho da empresa"
# Provedor de IA do workspace cuja chave serve para cada agente quando a máquina não tem uma.
AGENT_PROVIDERS = {"claude": "anthropic", "codex": "openai"}


class Unavailable(Exception):
    pass


class SetupError(Exception):
    pass


def demo_agent_allowed() -> bool:
    return os.getenv("WORKSTATION_DEMO", "") == "1"


def default_agent(conn: Connection | None = None) -> Agent:
    """Agente padrão de máquina nova e da pasta da empresa.

    Precedência: configuração da Plataforma (super admin) > WORKSTATION_DEFAULT_AGENT
    no ambiente > OpenCode quando o servidor tem endpoint de codificação.
    """
    if conn is not None:
        from .platform import get_setting

        stored = get_setting(conn, "workstation_default_agent")
        if stored in SERVER_ENDPOINT_AGENTS:
            return stored  # type: ignore[return-value]
    configured = os.getenv("WORKSTATION_DEFAULT_AGENT", "").strip()
    if configured in SERVER_ENDPOINT_AGENTS:
        return configured  # type: ignore[return-value]
    return "opencode" if server_coding_endpoint("opencode", conn) is not None else "qwen"


def valid_branch(name: str) -> bool:
    return (
        bool(BRANCH.fullmatch(name)) and ".." not in name and "//" not in name and "@{" not in name
        and not name.endswith((".", "/", ".lock")) and not any(p.startswith(".") for p in name.split("/"))
    )


def clean_repo(value: str) -> str:
    value = value.strip().removesuffix(".git")
    for prefix in ("https://github.com/", "http://github.com/", "github.com/", "git@github.com:"):
        if value.lower().startswith(prefix):
            value = value[len(prefix):]
    return value.strip("/")


class MachineInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    repo: Annotated[str, StringConstraints(max_length=300)]
    base_branch: Annotated[str, StringConstraints(strip_whitespace=True, max_length=100)] = "main"
    agent: Agent = Field(default_factory=default_agent)
    github_token: Annotated[SecretStr, Field(max_length=4096)] | None = None
    agent_key: Annotated[SecretStr, Field(max_length=4096)] | None = None
    clear_agent_key: bool = False

    @field_validator("repo")
    @classmethod
    def valid_repo(cls, value: str) -> str:
        value = clean_repo(value)
        if value and not REPO.fullmatch(value):
            raise ValueError("Informe o repositório como dono/nome, por exemplo minha-empresa/site.")
        return value

    @field_validator("base_branch")
    @classmethod
    def valid_base(cls, value: str) -> str:
        if not valid_branch(value or "main"):
            raise ValueError("Nome de branch inválido.")
        return value or "main"

    @field_validator("github_token", "agent_key")
    @classmethod
    def one_line(cls, value: SecretStr | None) -> SecretStr | None:
        if value is None or not value.get_secret_value().strip():
            return None
        secret = value.get_secret_value().strip()
        if any(not 33 <= ord(char) <= 126 for char in secret):
            raise ValueError("Cole a chave numa linha só, sem espaços.")
        return SecretStr(secret)


@dataclass(frozen=True)
class Machine:
    bot_id: UUID
    repo: str
    base_branch: str
    agent: Agent
    encrypted_github_token: str | None = field(repr=False)
    encrypted_agent_key: str | None = field(repr=False)
    # Máquina padrão: a pasta da empresa (chave = id da empresa), sem nada salvo para o bot.
    company_id: UUID | None = None

    @property
    def key(self) -> UUID:
        """Pasta da máquina no serviço: a da empresa na padrão, a do bot quando ele tem uma."""
        return self.company_id or self.bot_id

    @property
    def label(self) -> str:
        return self.repo or LOCAL_LABEL

    def public(self, uses_workspace_key: bool) -> dict[str, Any]:
        return {
            "repo": self.repo, "base_branch": self.base_branch, "agent": self.agent,
            "default": self.company_id is not None, "label": self.label,
            "agent_label": AGENT_LABELS[self.agent],
            "has_github_token": self.encrypted_github_token is not None,
            "has_agent_key": self.encrypted_agent_key is not None,
            "uses_workspace_key": uses_workspace_key,
        }


def scope(owner: IntegrationOwner, bot_id: UUID, what: str) -> str:
    return f"{owner.company_id}:{owner.user_id}:dev:{bot_id}:{what}"


def _model_setting(conn: Connection | None, key: str) -> str | None:
    from .platform import get_setting, get_setting_cached

    return get_setting(conn, key) if conn is not None else get_setting_cached(key)


def server_coding_endpoint(
    agent: Agent = "opencode", conn: Connection | None = None
) -> tuple[str, str, str] | None:
    """Endereço, modelo e chave de codificação do servidor (API compatível com OpenAI).

    Para o OpenCode: Plataforma (coding_provider/coding_model) > WORKSTATION_MODEL_* >
    chave OpenCode no ambiente (modelo padrão: Muse Ember 1.1 Free) > LLM do chat.
    Sem nenhuma chave do OpenCode, o padrão continua sendo o endpoint do servidor.
    """
    from .providers import tier_model

    provider_setting = _model_setting(conn, "coding_provider") if agent == "opencode" else None
    db_model = _model_setting(conn, "coding_model")
    if agent == "opencode" and provider_setting == "opencode":
        base_url = (os.getenv("WORKSTATION_MODEL_BASE_URL", "").strip()
                    or "https://opencode.ai/inference/openai/v1")
        model = db_model or os.getenv("WORKSTATION_MODEL", "").strip() or "muse-ember-1.1-free"
        key = (os.getenv("WORKSTATION_MODEL_API_KEY", "").strip()
               or os.getenv("OPENCODE_API_KEY", "").strip())
        if base_url and model and key:
            return base_url, model, key
        # Sem chave dedicada configurada, cai para o endpoint do servidor abaixo.
    if agent == "opencode":
        dedicated = (
            os.getenv("WORKSTATION_MODEL_BASE_URL", "").strip(),
            db_model or os.getenv("WORKSTATION_MODEL", "").strip(),
            os.getenv("WORKSTATION_MODEL_API_KEY", "").strip(),
        )
        if all(dedicated):
            return dedicated  # type: ignore[return-value]
        # Chave do OpenCode configurada (sem provedor forçado no painel) => modelo padrão
        # é o Muse Ember 1.1 Free pela inferência da OpenCode, não o Alibaba do chat.
        opencode_key = (os.getenv("WORKSTATION_MODEL_API_KEY", "").strip()
                        or os.getenv("OPENCODE_API_KEY", "").strip())
        if provider_setting is None and opencode_key:
            return (
                os.getenv("WORKSTATION_MODEL_BASE_URL", "").strip()
                or "https://opencode.ai/inference/openai/v1",
                db_model or os.getenv("WORKSTATION_MODEL", "").strip() or "muse-ember-1.1-free",
                opencode_key,
            )
    base_url = os.getenv("LLM_BASE_URL", "").strip()
    key = os.getenv("LLM_API_KEY", "").strip()
    if os.getenv("LLM_PROVIDER", "mock") != "openai_compatible" or not base_url or not key:
        return None
    alibaba = "dashscope" in base_url or "aliyuncs.com" in base_url
    model = (
        (db_model if agent in SERVER_ENDPOINT_AGENTS and provider_setting in (None, "server") else "")
        or os.getenv("LLM_MODEL_CODE", "").strip()
        or ("qwen3-coder-plus" if alibaba else tier_model("avancado", conn))
    )
    return (base_url, model, key) if model else None


def company_machine(owner: IntegrationOwner, bot_id: UUID,
                    conn: Connection | None = None) -> Machine | None:
    """Máquina padrão de todo bot: a pasta de trabalho da empresa, com o agente padrão global."""
    if not configured() or server_coding_endpoint(default_agent(conn), conn) is None:
        return None
    return Machine(bot_id, "", "main", default_agent(conn), None, None, company_id=owner.company_id)


def load(conn: Connection, owner: IntegrationOwner, bot_id: UUID) -> Machine | None:
    return stored(conn, owner, bot_id) or company_machine(owner, bot_id, conn)


def stored(conn: Connection, owner: IntegrationOwner, bot_id: UUID) -> Machine | None:
    row = conn.execute(
        """SELECT w.bot_id, w.repo, w.base_branch, w.agent, w.encrypted_github_token, w.encrypted_agent_key
           FROM bot_workstations w JOIN bots b ON b.id = w.bot_id
           WHERE w.bot_id = %s AND b.company_id = %s AND b.user_id = %s""",
        (bot_id, owner.company_id, owner.user_id),
    ).fetchone()
    return Machine(**row) if row else None


def workspace_key(conn: Connection, owner: IntegrationOwner, agent: Agent) -> str | None:
    provider = AGENT_PROVIDERS.get(agent)
    integration = load_integration(conn, owner)
    if not provider or integration is None or integration.provider != provider or not integration.encrypted_key:
        return None
    return decrypt_key(owner.scope(provider), integration.encrypted_key)


def server_pays(conn: Connection, owner: IntegrationOwner) -> bool:
    """No plano com chave própria, a programação também não roda na IA do ZaiZai."""
    row = conn.execute("SELECT own_key FROM companies WHERE id = %s", (owner.company_id,)).fetchone()
    return row is not None and not row["own_key"]


def describe(conn: Connection, owner: IntegrationOwner, bot_id: UUID) -> dict[str, Any] | None:
    machine = load(conn, owner, bot_id)
    if machine is None:
        return None
    shared = machine.encrypted_agent_key is None and (
        workspace_key(conn, owner, machine.agent) is not None
        or (machine.agent in SERVER_ENDPOINT_AGENTS and server_pays(conn, owner)
            and (server_coding_endpoint(machine.agent, conn) is not None
                 or server_coding_endpoint("opencode", conn) is not None))
    )
    return machine.public(shared)


def save(conn: Connection, owner: IntegrationOwner, bot_id: UUID, payload: MachineInput,
         allow_external_ai: bool) -> dict[str, Any]:
    if payload.agent == "demo" and not demo_agent_allowed():
        raise SetupError("O agente de demonstração só existe no modo demo.")
    if payload.agent != "demo" and not allow_external_ai:
        raise SetupError("O administrador desligou as APIs externas: o agente de código manda o código para a IA.")
    with conn.transaction():
        bot = conn.execute(
            "SELECT 1 FROM bots WHERE id = %s AND company_id = %s AND user_id = %s FOR UPDATE",
            (bot_id, owner.company_id, owner.user_id),
        ).fetchone()
        if bot is None:
            raise LookupError("Bot não encontrado.")
        saved = stored(conn, owner, bot_id)
        github = (
            encrypt_key(scope(owner, bot_id, "github"), payload.github_token.get_secret_value())
            if payload.github_token else
            saved.encrypted_github_token if saved and saved.repo == payload.repo else None
        )
        if payload.github_token is None and saved and saved.repo != payload.repo and saved.encrypted_github_token:
            raise SetupError("Mudou o repositório: informe o token do GitHub de novo.")
        key = (
            encrypt_key(scope(owner, bot_id, "agent"), payload.agent_key.get_secret_value())
            if payload.agent_key else
            None if payload.clear_agent_key or (saved and saved.agent != payload.agent)
            else saved.encrypted_agent_key if saved else None
        )
        conn.execute(
            """INSERT INTO bot_workstations
                   (bot_id, repo, base_branch, agent, encrypted_github_token, encrypted_agent_key)
               VALUES (%s, %s, %s, %s, %s, %s)
               ON CONFLICT (bot_id) DO UPDATE SET repo = excluded.repo,
                   base_branch = excluded.base_branch, agent = excluded.agent,
                   encrypted_github_token = excluded.encrypted_github_token,
                   encrypted_agent_key = excluded.encrypted_agent_key, updated_at = clock_timestamp()""",
            (bot_id, payload.repo, payload.base_branch, payload.agent, github, key),
        )
        described = describe(conn, owner, bot_id)
        assert described is not None
        return described


def forget(conn: Connection, owner: IntegrationOwner, bot_id: UUID) -> None:
    with conn.transaction():
        conn.execute(
            """DELETE FROM bot_workstations w USING bots b
               WHERE w.bot_id = b.id AND w.bot_id = %s AND b.company_id = %s AND b.user_id = %s""",
            (bot_id, owner.company_id, owner.user_id),
        )


def secrets_for(conn: Connection, owner: IntegrationOwner, machine: Machine) -> tuple[str, str]:
    """Token do GitHub e chave do agente, decifrados só na hora de mandar ao serviço."""
    github = (
        decrypt_key(scope(owner, machine.bot_id, "github"), machine.encrypted_github_token)
        if machine.encrypted_github_token else ""
    )
    if machine.agent == "demo":
        return github, ""
    key = (
        decrypt_key(scope(owner, machine.bot_id, "agent"), machine.encrypted_agent_key)
        if machine.encrypted_agent_key else workspace_key(conn, owner, machine.agent)
    )
    if not key and not server_pays(conn, owner):
        # A chave do administrador responde pelos colegas, mas não é copiada para a máquina deles.
        raise SetupError(f"O plano da empresa usa chave própria. Informe uma chave para o "
                         f"{AGENT_LABELS[machine.agent]} nas configurações desta máquina.")
    if not key and machine.agent in SERVER_ENDPOINT_AGENTS:
        server = server_coding_endpoint(machine.agent, conn) or server_coding_endpoint("opencode", conn)
        key = server[2] if server else None
    if not key:
        if machine.agent in SERVER_ENDPOINT_AGENTS:
            raise SetupError(
                "Configure a IA do servidor (LLM_BASE_URL, LLM_MODEL_CODE/LLM_MODEL e "
                f"LLM_API_KEY) para o {AGENT_LABELS[machine.agent]}."
            )
        provider = "Anthropic" if machine.agent == "claude" else "OpenAI"
        raise SetupError(f"Falta a chave da {provider} para o {AGENT_LABELS[machine.agent]} desta máquina.")
    return github, key


def endpoint_for(machine: Machine, conn: Connection | None = None) -> dict[str, str]:
    """Para OpenCode e Qwen Code: o endereço e o modelo de codificação do servidor."""
    if machine.agent not in SERVER_ENDPOINT_AGENTS:
        return {}
    server = server_coding_endpoint(machine.agent, conn) or server_coding_endpoint("opencode", conn)
    return {"agent_base_url": server[0], "agent_model": server[1]} if server else {}


def branch_for(goal: str) -> str:
    text = unicodedata.normalize("NFKD", goal).encode("ascii", "ignore").decode().lower()
    slug = re.sub(r"[^a-z0-9]+", "-", text).strip("-")[:40].strip("-") or "tarefa"
    return f"zaizai/{slug}-{secrets.token_hex(2)}"


# ---------------------------------------------------------------- serviço


def configured() -> bool:
    from .platform import get_setting_cached

    if get_setting_cached("workstation_enabled") == "0":
        return False
    return bool(os.getenv("WORKSTATION_URL", "").strip())


def _base_url() -> str:
    return os.getenv("WORKSTATION_URL", "http://workstation:9100").rstrip("/")


def _headers() -> dict[str, str]:
    token = os.getenv("WORKSTATION_TOKEN", "")
    if not token:
        raise Unavailable("Configure WORKSTATION_TOKEN para usar a máquina de desenvolvimento.")
    return {"X-Workstation-Token": token}


def _call(method: str, path: str, *, json: dict | None = None, params: dict | None = None,
          timeout: float = 15) -> Any:
    if not configured():
        raise Unavailable("A máquina de desenvolvimento não está ligada neste servidor.")
    try:
        with httpx.Client(timeout=timeout, trust_env=False) as client:
            response = client.request(method, f"{_base_url()}{path}", headers=_headers(), json=json, params=params)
    except httpx.HTTPError as exc:
        raise Unavailable("A máquina de desenvolvimento está indisponível. Tente de novo.") from exc
    if response.status_code >= 400:
        try:
            detail = str(response.json().get("detail") or "")
        except ValueError:
            detail = ""
        raise SetupError(detail or f"A máquina respondeu HTTP {response.status_code}.")
    return response.json() if response.content else None


def status(bot_id: UUID) -> dict[str, Any]:
    try:
        return {"available": True, **_call("GET", f"/machines/{bot_id}")}
    except (Unavailable, SetupError):
        return {"available": False, "exists": False, "disk_mb": 0, "repos": [], "busy": False}


def start(bot_id: UUID, body: dict[str, Any]) -> dict[str, Any]:
    return _call("POST", f"/machines/{bot_id}/jobs", json=body, timeout=30)


def job(bot_id: UUID, job_id: str) -> dict[str, Any]:
    return _call("GET", f"/machines/{bot_id}/jobs/{job_id}")


def push(bot_id: UUID, body: dict[str, Any]) -> dict[str, Any]:
    return _call("POST", f"/machines/{bot_id}/push", json=body, timeout=360)


def reset(bot_id: UUID, *, retire: bool = False) -> None:
    if not configured():
        return
    _call("DELETE", f"/machines/{bot_id}", params={"retire": "true"} if retire else None, timeout=30)
