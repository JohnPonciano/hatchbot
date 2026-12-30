from collections.abc import Callable
from functools import partial
from dataclasses import dataclass, field, replace
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, SecretStr, StringConstraints, field_validator

from .db import Connection
from .local_providers import (
    LOCAL_MODEL_ID,
    LocalProviderName,
    base_url,
    is_local,
    list_local_models,
    local_provider,
)
from .native_providers import MODEL_ID, NativeProviderName, native_provider
from .providers import LLMProvider, MockProvider, ProviderError, configured_provider, server_ai_is_local
from .secret_store import decrypt_key, encrypt_key

IntegrationProvider = NativeProviderName | LocalProviderName | Literal["server", "mock"]


class IntegrationInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider: IntegrationProvider
    model: Annotated[str, StringConstraints(strip_whitespace=True, max_length=160)] = ""
    # Modelos opcionais dos níveis Rápido e Avançado; vazios usam o modelo principal.
    model_fast: Annotated[str, StringConstraints(strip_whitespace=True, max_length=160)] = ""
    model_advanced: Annotated[str, StringConstraints(strip_whitespace=True, max_length=160)] = ""
    local_endpoint: Annotated[str, StringConstraints(strip_whitespace=True, max_length=255)] = ""
    clear_api_key: bool = False
    api_key: Annotated[SecretStr, Field(max_length=4096)] | None = None

    @field_validator("api_key")
    @classmethod
    def validate_key(cls, value: SecretStr | None) -> SecretStr | None:
        if value is None:
            return None
        key = value.get_secret_value().strip()
        if not key:
            return None
        if any(not 33 <= ord(char) <= 126 for char in key):
            raise ValueError("A chave da API deve ser uma única linha, sem espaços.")
        return SecretStr(key)


class IntegrationStatus(BaseModel):
    provider: IntegrationProvider = "server"
    model: str = ""
    model_fast: str = ""
    model_advanced: str = ""
    has_key: bool = False
    local_endpoint: str = ""


class IntegrationInputError(Exception):
    pass


@dataclass(frozen=True)
class IntegrationOwner:
    company_id: UUID
    user_id: UUID

    def scope(self, provider: str) -> str:
        return f"{self.company_id}:{self.user_id}:{provider}"


@dataclass(frozen=True)
class SavedIntegration:
    provider: NativeProviderName | LocalProviderName | Literal["mock"]
    model: str | None
    encrypted_key: str | None = field(repr=False)
    model_fast: str | None = None
    model_advanced: str | None = None
    local_endpoint: str | None = None
    # De quem é a chave, quando a empresa usa a de quem administra.
    owner: IntegrationOwner | None = None

    @property
    def local(self) -> bool:
        return is_local(self.provider)

    def public_status(self) -> IntegrationStatus:
        return IntegrationStatus(
            provider=self.provider,
            model=self.model or "",
            model_fast=self.model_fast or "",
            model_advanced=self.model_advanced or "",
            has_key=self.encrypted_key is not None,
            local_endpoint=self.local_endpoint or "",
        )

    def model_for(self, tier: str) -> str | None:
        if tier == "rapido" and self.model_fast:
            return self.model_fast
        if tier == "avancado" and self.model_advanced:
            return self.model_advanced
        return self.model

    def build_provider(self, owner: IntegrationOwner, tier: str = "equilibrado") -> LLMProvider:
        if self.provider == "mock":
            return MockProvider()
        owner = self.owner or owner
        model = self.model_for(tier)
        if self.provider == "ollama" or self.provider == "lmstudio":
            assert model is not None
            key = ""
            if self.encrypted_key and self.local_endpoint:
                key = decrypt_key(local_scope(owner, self.provider, self.local_endpoint), self.encrypted_key)
            return local_provider(self.provider, model, self.local_endpoint, key)
        assert model is not None and self.encrypted_key is not None
        key = decrypt_key(owner.scope(self.provider), self.encrypted_key)
        return native_provider(self.provider, model, key)


def load_integration(
    conn: Connection, owner: IntegrationOwner, *, lock: bool = False
) -> SavedIntegration | None:
    query = """SELECT provider, model, encrypted_key, model_fast, model_advanced, local_endpoint
               FROM llm_integrations
               WHERE company_id = %s AND user_id = %s"""
    row = conn.execute(
        query + (" FOR UPDATE" if lock else ""), (owner.company_id, owner.user_id)
    ).fetchone()
    return SavedIntegration(**row) if row else None


def active_integration(conn: Connection, owner: IntegrationOwner) -> SavedIntegration | None:
    """A chave que responde por esta pessoa: a dela ou, no plano com chave própria, a de quem administra a empresa.

    Vale para os colegas e para os espaços de trabalho. A chave nunca aparece para eles.
    """
    if own := load_integration(conn, owner):
        return own
    row = conn.execute(
        """SELECT u.id FROM llm_integrations i
           JOIN users u ON u.id = i.user_id AND u.company_id = i.company_id
           JOIN companies c ON c.id = i.company_id
           WHERE i.company_id = %s AND c.own_key AND i.provider <> 'mock'
             AND u.role = 'admin' AND u.disabled_at IS NULL AND NOT u.is_space
           ORDER BY u.created_at, u.id LIMIT 1""", (owner.company_id,)).fetchone()
    if row is None:
        return None
    admin = IntegrationOwner(owner.company_id, row["id"])
    shared = load_integration(conn, admin)
    return replace(shared, owner=admin) if shared else None


def workspace_provider(
    owner: IntegrationOwner, integration: SavedIntegration | None, allow_external_ai: bool
) -> tuple[Callable[[str], LLMProvider], bool]:
    if integration and (allow_external_ai or integration.local):
        return partial(integration.build_provider, owner), True
    if not allow_external_ai and not server_ai_is_local():
        return lambda _tier: MockProvider(), False
    return configured_provider, False


def valid_model(provider: IntegrationProvider, model: str) -> bool:
    if is_local(provider):
        return LOCAL_MODEL_ID.fullmatch(model) is not None
    return MODEL_ID.fullmatch(model) is not None and not (provider == "gemini" and ":" in model)


def requested_model(payload: IntegrationInput) -> str:
    if not valid_model(payload.provider, payload.model):
        raise IntegrationInputError("Informe um ID de modelo válido.")
    return payload.model


def tier_models(payload: IntegrationInput) -> tuple[str | None, str | None]:
    """Modelos opcionais dos níveis Rápido e Avançado."""
    chosen: list[str | None] = []
    for model in (payload.model_fast, payload.model_advanced):
        if model and not valid_model(payload.provider, model):
            raise IntegrationInputError("Informe um ID de modelo válido para cada nível.")
        chosen.append(model or None)
    return chosen[0], chosen[1]


def requested_key(
    provider: NativeProviderName,
    api_key: SecretStr | None,
    saved: SavedIntegration | None,
    owner: IntegrationOwner,
) -> str:
    if api_key is not None:
        return api_key.get_secret_value()
    if saved and saved.provider == provider and saved.encrypted_key:
        return decrypt_key(owner.scope(provider), saved.encrypted_key)
    raise IntegrationInputError("Informe a chave da API do provedor selecionado.")


def local_scope(owner: IntegrationOwner, provider: LocalProviderName, endpoint: str) -> str:
    return f"{owner.scope(provider)}:{endpoint}"


def local_options(
    provider: LocalProviderName,
    payload: IntegrationInput,
    saved: SavedIntegration | None,
    owner: IntegrationOwner,
) -> tuple[str | None, str]:
    endpoint = payload.local_endpoint
    if endpoint:
        try:
            url = base_url(provider, endpoint)
        except ProviderError as exc:
            raise IntegrationInputError(str(exc)) from exc
        endpoint = "docker" if endpoint == "docker" else url
    if payload.api_key is not None:
        if not endpoint or endpoint == "docker":
            raise IntegrationInputError("A chave local só é usada na opção Outro computador.")
        return endpoint, payload.api_key.get_secret_value()
    if (
        endpoint and saved and saved.provider == provider and saved.local_endpoint == endpoint
        and saved.encrypted_key and not payload.clear_api_key
    ):
        return endpoint, decrypt_key(local_scope(owner, provider, endpoint), saved.encrypted_key)
    return endpoint or None, ""


def local_catalog(
    provider: LocalProviderName, payload: IntegrationInput,
    saved: SavedIntegration | None, owner: IntegrationOwner,
) -> list[str]:
    endpoint, key = local_options(provider, payload, saved, owner)
    return list_local_models(provider, endpoint, key)


def save_integration(
    conn: Connection, owner: IntegrationOwner, payload: IntegrationInput
) -> IntegrationStatus:
    with conn.transaction():
        if payload.provider == "server":
            conn.execute(
                "DELETE FROM llm_integrations WHERE company_id = %s AND user_id = %s",
                (owner.company_id, owner.user_id),
            )
            return IntegrationStatus()

        model, encrypted, endpoint = None, None, None
        fast, advanced = None, None
        if payload.provider == "ollama" or payload.provider == "lmstudio":
            model = requested_model(payload)
            fast, advanced = tier_models(payload)
            saved = load_integration(conn, owner, lock=True)
            endpoint, key = local_options(payload.provider, payload, saved, owner)
            if endpoint and key:
                encrypted = encrypt_key(local_scope(owner, payload.provider, endpoint), key)
        elif payload.provider != "mock":
            model = requested_model(payload)
            fast, advanced = tier_models(payload)
            saved = load_integration(conn, owner, lock=True)
            key = requested_key(payload.provider, payload.api_key, saved, owner)
            encrypted = encrypt_key(owner.scope(payload.provider), key)

        conn.execute(
            """INSERT INTO llm_integrations
                   (company_id, user_id, provider, model, encrypted_key, model_fast, model_advanced,
                    local_endpoint)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
               ON CONFLICT (company_id, user_id) DO UPDATE SET provider = excluded.provider,
                   model = excluded.model, encrypted_key = excluded.encrypted_key,
                   model_fast = excluded.model_fast, model_advanced = excluded.model_advanced,
                   local_endpoint = excluded.local_endpoint""",
            (owner.company_id, owner.user_id, payload.provider, model, encrypted, fast, advanced, endpoint),
        )
        return IntegrationStatus(
            provider=payload.provider,
            model=model or "",
            model_fast=fast or "",
            model_advanced=advanced or "",
            has_key=encrypted is not None,
            local_endpoint=endpoint or "",
        )


def provider_for_test(
    payload: IntegrationInput, saved: SavedIntegration | None, owner: IntegrationOwner
) -> LLMProvider:
    if payload.provider == "mock":
        return MockProvider()
    if payload.provider == "server":
        return configured_provider()
    if payload.provider == "ollama" or payload.provider == "lmstudio":
        endpoint, key = local_options(payload.provider, payload, saved, owner)
        return local_provider(payload.provider, requested_model(payload), endpoint, key)
    return native_provider(
        payload.provider,
        requested_model(payload),
        requested_key(payload.provider, payload.api_key, saved, owner),
    )
