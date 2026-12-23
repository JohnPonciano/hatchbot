"""Os três níveis de autonomia de um bot e o que cada um pode fazer sem perguntar.

- `ask` (Pergunta antes): toda alteração espera um toque da pessoa.
- `notify` (Faz e me avisa): envia e altera sozinho, e conta no chat o que fez.
- `full` (Faz tudo): igual, sem o aviso, e também publica código.

Nos três, pagar e apagar pedem confirmação, assim como mexer no computador da pessoa. O nível é
relido no banco a cada ação: baixar o nível vale até para uma tarefa em andamento. Só a pessoa muda
o nível; IA e templates não.
"""

import re
from typing import Any, Literal
from uuid import UUID

from .db import Connection

Level = Literal["ask", "notify", "full"]

# Sem volta: pergunta de novo em qualquer nível.
FINAL_WORDS = re.compile(
    r"\b(pagar|pay|pagamento|payments?|checkout|finalizar|concluir compra|place order|transferir|transfer|"
    r"assinar|subscribe|comprar|buy|purchase|refund|reembolsar|excluir|apagar|deletar|delete|remover|remove|"
    r"destroy|purge|drop|trash|lixeira)\b", re.IGNORECASE
)
# Argumentos em que uma ferramenta genérica diz o que vai fazer.
ACTION_KEYS = {"action", "acao", "operation", "operacao", "method", "command", "type"}
# No Gmail, pôr um destes marcadores manda a mensagem para a lixeira ou para o spam, que se esvaziam.
DISCARD_LABELS = {"trash", "spam", "lixeira"}
# Tira o horário do cliente e avisa por e-mail. "Cancelar" não entra em FINAL_WORDS: em sites, é o botão de desistir.
FINAL_TOOLS = {"agenda_cancelar"}


def level(conn: Connection, company_id: UUID, user_id: UUID, bot_id: UUID) -> Level:
    with conn.transaction():
        row = conn.execute(
            "SELECT autonomy FROM bots WHERE id = %s AND company_id = %s AND user_id = %s",
            (bot_id, company_id, user_id),
        ).fetchone()
    return row["autonomy"] if row is not None else "ask"


def final_call(tool: str, arguments: dict[str, Any]) -> bool:
    """A chamada paga ou apaga? `deletePage`, `delete-page` e `{"action": "delete"}` contam."""
    if tool in FINAL_TOOLS:
        return True
    said = [tool, *(value for key, value in arguments.items()
                    if key.lower() in ACTION_KEYS and isinstance(value, str) and len(value) <= 60)]
    labels = [item for key, value in arguments.items() if "label" in key.lower()
              for item in (value if isinstance(value, list) else [value])]
    if any(isinstance(item, str) and item.strip().casefold() in DISCARD_LABELS for item in labels):
        return True
    words = re.sub(r"(?<=[a-z])(?=[A-Z])|[_\-./:]+", " ", " | ".join(said))
    return bool(FINAL_WORDS.search(words))


def free_call(
    conn: Connection, company_id: UUID, user_id: UUID, bot_id: UUID, tool: str, arguments: dict[str, Any],
) -> Level | None:
    """O nível que deixa esta ferramenta rodar sem cartão, ou None quando é preciso perguntar."""
    current = level(conn, company_id, user_id, bot_id)
    return None if current == "ask" or final_call(tool, arguments) else current
