import os

from .auth import demo_mode, hash_password
from .platform import promote
from .db import Connection, connect, migrate
from .secret_store import initialize_key

COMPANY_A = "00000000-0000-4000-8000-000000000001"
COMPANY_B = "00000000-0000-4000-8000-000000000002"


def seed(conn: Connection, password: str) -> None:
    if not password:
        raise ValueError("Configure DEMO_PASSWORD para criar as contas de teste.")
    with conn.transaction():
        for company_id, name in ((COMPANY_A, "Estúdio Aurora"), (COMPANY_B, "Estúdio Horizonte")):
            conn.execute(
                """INSERT INTO companies (id, name, is_demo) VALUES (%s, %s, true)
                   ON CONFLICT DO NOTHING""",
                (company_id, name),
            )
        for user_id, company, email, name in (
            ("00000000-0000-4000-8000-000000000011", COMPANY_A, "ana@demo.local", "Ana"),
            ("00000000-0000-4000-8000-000000000012", COMPANY_B, "bruno@demo.local", "Bruno"),
        ):
            conn.execute(
                """INSERT INTO users (id, company_id, email, name, password_hash, role)
                   VALUES (%s, %s, %s, %s, %s, 'admin')
                   ON CONFLICT (id) DO UPDATE SET password_hash = excluded.password_hash""",
                (user_id, company, email, name, hash_password(password)),
            )
        # Na demonstração a Ana também é super admin, para testar o painel da plataforma.
        conn.execute(
            "UPDATE users SET platform_admin = true WHERE id = '00000000-0000-4000-8000-000000000011'"
        )
        for lead in (
            (COMPANY_A, "FORM-101", "Página de contato"),
            (COMPANY_A, "FORM-102", "Campanha de inverno"),
            (COMPANY_A, "FORM-103", "Pedido de demonstração"),
            (COMPANY_B, "FORM-201", "Inscrição no evento"),
            (COMPANY_B, "FORM-202", "Página de contato"),
        ):
            conn.execute("INSERT INTO form_leads VALUES (%s, %s, %s) ON CONFLICT DO NOTHING", lead)
        conn.execute(
            "INSERT INTO crm_records VALUES (%s, %s), (%s, %s) ON CONFLICT DO NOTHING",
            (COMPANY_A, "FORM-101", COMPANY_B, "FORM-201"),
        )
        for send in (
            (
                COMPANY_A,
                "SEND-1001",
                "FORM-101",
                "Marina Costa",
                "marina.costa@example.com",
                "Campanha de inverno",
                "delivered",
                None,
                "2026-12-01T13:00:00Z",
            ),
            (
                COMPANY_A,
                "SEND-1002",
                "FORM-102",
                "Rafael Lima",
                "rafael.lima@example.com",
                "Campanha de inverno",
                "bounced",
                "Caixa postal inexistente",
                "2026-12-01T13:00:05Z",
            ),
            (
                COMPANY_A,
                "SEND-1003",
                "FORM-103",
                "Júlia Prado",
                "julia.prado@example.com",
                "Campanha de inverno",
                "failed",
                "Servidor recusou a mensagem",
                "2026-12-01T13:00:09Z",
            ),
            (
                COMPANY_B,
                "SEND-2001",
                "FORM-201",
                "Caio Nunes",
                "caio.nunes@example.com",
                "Lançamento de verão",
                "delivered",
                None,
                "2026-12-02T15:30:00Z",
            ),
            (
                COMPANY_B,
                "SEND-2002",
                "FORM-202",
                "Lara Mendes",
                "lara.mendes@example.com",
                "Lançamento de verão",
                "bounced",
                "Domínio não encontrado",
                "2026-12-02T15:30:04Z",
            ),
        ):
            conn.execute(
                "INSERT INTO campaign_sends VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)"
                " ON CONFLICT DO NOTHING",
                send,
            )


if __name__ == "__main__":
    with connect() as conn:
        migrate(conn)
        if demo_mode():
            seed(conn, os.environ["DEMO_PASSWORD"])
        # Super admins da plataforma, separados por vírgula (a conta precisa já existir).
        for email in filter(None, os.getenv("DOT_PLATFORM_ADMINS", "").split(",")):
            if not promote(conn, email):
                print(f"DOT_PLATFORM_ADMINS: nenhuma conta com o e-mail {email.strip()}")
    initialize_key()
