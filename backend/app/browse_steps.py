"""Passos do modo agente que não são um clique: o servidor faz o caminho inteiro.

A IA diz para quem e o quê. Achar a conversa, conferir o nome, escrever, enviar e confirmar fica com o
código (`whatsapp.py` aqui e no serviço do navegador)."""

from typing import Annotated, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, StringConstraints


class Step(BaseModel):
    # Modelos costumam mandar um campo "reason" junto: ignorado em vez de recusar o passo.
    model_config = ConfigDict(extra="ignore")
    # Anotação que o bot leva para os próximos passos. Longa demais é cortada, não recusada.
    note: Annotated[str, BeforeValidator(
        lambda value: " ".join(value.split())[:300] if isinstance(value, str) else "")] = ""


class OpenChat(Step):
    """Abre uma conversa pela busca. É leitura."""
    do: Literal["open_chat"]
    to: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]


class Message(Step):
    """Envia um texto. Sem destinatário, vale a conversa que está aberta."""
    do: Literal["message"]
    to: Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)] = ""
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1), Field(max_length=2000)]
