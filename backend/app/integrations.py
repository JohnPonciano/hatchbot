from dataclasses import dataclass, field
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, SecretStr, StringConstraints, field_validator

from .chat_models import configured_chat_model
from .db import Connection
from .free_chat import ChatModel
from .local_providers import (
    LOCAL_MODEL_ID,
    LocalProviderName,
    is_local,
    local_chat_model,
    local_provider,
)
from .native_providers import MODEL_ID, NativeProviderName, native_chat_model, native_provider
from .providers import LLMProvider, MockProvider, configured_provider
from .secret_store import decrypt_key, encrypt_key

IntegrationProvider = NativeProviderName | LocalProviderName | Literal["server", "mock"]


class IntegrationInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider: IntegrationProvider
    model: Annotated[str, StringConstraints(strip_whitespace=True, max_length=160)] = ""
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

    @property
    def local(self) -> bool:
        return is_local(self.provider)

    def public_status(self) -> IntegrationStatus:
        return IntegrationStatus(
            provider=self.provider, model=self.model or "", has_key=self.encrypted_key is not None
        )

    def build_provider(self, owner: IntegrationOwner) -> LLMProvider:
        if self.provider == "mock":
            return MockProvider()
        if self.provider == "ollama" or self.provider == "lmstudio":
            assert self.model is not None
            return local_provider(self.provider, self.model)
        assert self.model is not None and self.encrypted_key is not None
        key = decrypt_key(owner.scope(self.provider), self.encrypted_key)
        return native_provider(self.provider, self.model, key)

    def build_chat_model(self, owner: IntegrationOwner) -> ChatModel:
        """Conversa livre. O modo mock é tratado antes, em `api.send_message`."""
        assert self.provider != "mock"
        if self.provider == "ollama" or self.provider == "lmstudio":
            assert self.model is not None
            return local_chat_model(self.provider, self.model)
        assert self.model is not None and self.encrypted_key is not None
        key = decrypt_key(owner.scope(self.provider), self.encrypted_key)
        return native_chat_model(self.provider, self.model, key)


def load_integration(
    conn: Connection, owner: IntegrationOwner, *, lock: bool = False
) -> SavedIntegration | None:
    query = """SELECT provider, model, encrypted_key FROM llm_integrations
               WHERE company_id = %s AND user_id = %s"""
    row = conn.execute(
        query + (" FOR UPDATE" if lock else ""), (owner.company_id, owner.user_id)
    ).fetchone()
    return SavedIntegration(**row) if row else None


def requested_model(payload: IntegrationInput) -> str:
    if is_local(payload.provider):
        if not LOCAL_MODEL_ID.fullmatch(payload.model):
            raise IntegrationInputError("Informe um ID de modelo válido.")
        return payload.model
    if not MODEL_ID.fullmatch(payload.model) or (
        payload.provider == "gemini" and ":" in payload.model
    ):
        raise IntegrationInputError("Informe um ID de modelo válido.")
    return payload.model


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
        if payload.provider == "ollama" or payload.provider == "lmstudio":
            # IA local não usa chave: o servidor fala direto com a máquina do cliente.
            model = requested_model(payload)
        elif payload.provider != "mock":
            model = requested_model(payload)
            saved = load_integration(conn, owner, lock=True)
            key = requested_key(payload.provider, payload.api_key, saved, owner)
            encrypted = encrypt_key(owner.scope(payload.provider), key)

        conn.execute(
            """INSERT INTO llm_integrations (company_id, user_id, provider, model, encrypted_key)
               VALUES (%s, %s, %s, %s, %s)
               ON CONFLICT (company_id, user_id) DO UPDATE SET provider = excluded.provider,
                   model = excluded.model, encrypted_key = excluded.encrypted_key""",
            (owner.company_id, owner.user_id, payload.provider, model, encrypted),
        )
        return IntegrationStatus(
            provider=payload.provider, model=model or "", has_key=encrypted is not None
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


def chat_model_for_test(
    payload: IntegrationInput, saved: SavedIntegration | None, owner: IntegrationOwner
) -> ChatModel | None:
    """Modelo de conversa livre para o teste de conexão; None quando o teste é mock."""
    if payload.provider == "mock":
        return None
    if payload.provider == "server":
        return configured_chat_model()
    if payload.provider == "ollama" or payload.provider == "lmstudio":
        return local_chat_model(payload.provider, requested_model(payload))
    return native_chat_model(
        payload.provider,
        requested_model(payload),
        requested_key(payload.provider, payload.api_key, saved, owner),
    )
