"""Cancelamento de turnos de chat entre a API e o worker do navegador."""

from dataclasses import dataclass
from uuid import UUID

from .db import Connection


class TurnCancelled(Exception):
    pass


@dataclass(frozen=True)
class ChatTurn:
    conversation_id: UUID
    message_id: int

    def ensure(self, conn: Connection, *, lock: bool = False) -> None:
        query = """SELECT id FROM conversations WHERE id = %s
                   AND cancelled_through_message_id < %s"""
        if lock:
            query += " FOR NO KEY UPDATE"
        with conn.transaction():
            row = conn.execute(query, (self.conversation_id, self.message_id)).fetchone()
            if row is None:
                raise TurnCancelled
