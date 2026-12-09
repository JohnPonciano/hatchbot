from dataclasses import dataclass, field
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, SecretStr, StringConstraints, field_validator

from .db import Connection
from .local_providers import LOCAL_MODEL_ID, LocalProviderName, is_local, local_provider
from .native_providers import MODEL_ID, NativeProviderName, native_provider
from .providers import LLMProvider, MockProvider, configured_provider
from .secret_store import decrypt_key, encrypt_key

IntegrationProvider = NativeProviderName | LocalProviderName | Literal["server", "mock"]


class IntegrationInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider: IntegrationProvider
    model: Annotated[str, StringConstraints(strip_whitespace=True, max_length=160)] = ""
    # Modelos opcionais dos níveis Rápido e Avançado; vazios usam o modelo principal.
    model_fast: Annotated[str, StringConstraints(strip_whitespace=True, max_length=160)] = ""
    model_advanced: Annotated[str, StringConstraints(strip_whitespace=True, max_length=160)] = ""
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


class IntegrationInputError(Exception):
    pass


@dataclass(frozen=True)
class IntegrationOwner:
    company_id: UUID
    user_id: UUID

    def scope(self, provider: NativeProviderName) -> str:
        return f"{self.company_id}:{self.user_id}:{provider}"


@dataclass(frozen=True)
class SavedIntegration:
    provider: NativeProviderName | LocalProviderName | Literal["mock"]
    model: str | None
    encrypted_key: str | None = field(repr=False)
    model_fast: str | None = None
    model_advanced: str | None = None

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
        model = self.model_for(tier)
        if self.provider == "ollama" or self.provider == "lmstudio":
            assert model is not None
            return local_provider(self.provider, model)
        assert model is not None and self.encrypted_key is not None
        key = decrypt_key(owner.scope(self.provider), self.encrypted_key)
        return native_provider(self.provider, model, key)


def load_integration(
    conn: Connection, owner: IntegrationOwner, *, lock: bool = False
) -> SavedIntegration | None:
    query = """SELECT provider, model, encrypted_key, model_fast, model_advanced
               FROM llm_integrations
               WHERE company_id = %s AND user_id = %s"""
    row = conn.execute(
        query + (" FOR UPDATE" if lock else ""), (owner.company_id, owner.user_id)
    ).fetchone()
    return SavedIntegration(**row) if row else None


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

        model, encrypted = None, None
        fast, advanced = None, None
        if payload.provider == "ollama" or payload.provider == "lmstudio":
            # IA local não usa chave: o servidor fala direto com a máquina do cliente.
            model = requested_model(payload)
            fast, advanced = tier_models(payload)
        elif payload.provider != "mock":
            model = requested_model(payload)
            fast, advanced = tier_models(payload)
            saved = load_integration(conn, owner, lock=True)
            key = requested_key(payload.provider, payload.api_key, saved, owner)
            encrypted = encrypt_key(owner.scope(payload.provider), key)

        conn.execute(
            """INSERT INTO llm_integrations
                   (company_id, user_id, provider, model, encrypted_key, model_fast, model_advanced)
               VALUES (%s, %s, %s, %s, %s, %s, %s)
               ON CONFLICT (company_id, user_id) DO UPDATE SET provider = excluded.provider,
                   model = excluded.model, encrypted_key = excluded.encrypted_key,
                   model_fast = excluded.model_fast, model_advanced = excluded.model_advanced""",
            (owner.company_id, owner.user_id, payload.provider, model, encrypted, fast, advanced),
        )
        return IntegrationStatus(
            provider=payload.provider,
            model=model or "",
            model_fast=fast or "",
            model_advanced=advanced or "",
            has_key=encrypted is not None,
        )


def provider_for_test(
    payload: IntegrationInput, saved: SavedIntegration | None, owner: IntegrationOwner
) -> LLMProvider:
    if payload.provider == "mock":
        return MockProvider()
    if payload.provider == "server":
        return configured_provider()
    if payload.provider == "ollama" or payload.provider == "lmstudio":
        return local_provider(payload.provider, requested_model(payload))
    return native_provider(
        payload.provider,
        requested_model(payload),
        requested_key(payload.provider, payload.api_key, saved, owner),
    )
