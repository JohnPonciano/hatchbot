import argparse

from pydantic import ValidationError

from .db import connect
from .enterprise import InviteInput, audit, issue_invite


def main() -> None:
    parser = argparse.ArgumentParser(description="Provisione um workspace privado do Dot.")
    parser.add_argument("workspace", help="Nome da empresa")
    parser.add_argument("admin_email", help="E-mail do primeiro administrador")
    parser.add_argument("--url", default="http://127.0.0.1:8077", help="Endereço privado do Dot")
    args = parser.parse_args()
    name = args.workspace.strip()
    if not 1 <= len(name) <= 100:
        parser.error("Use um nome de workspace entre 1 e 100 caracteres.")
    try:
        invite = InviteInput(email=args.admin_email, role="admin")
    except ValidationError:
        parser.error("Informe um e-mail de administrador válido.")
    with connect() as conn, conn.transaction():
        exists = conn.execute(
            "SELECT 1 FROM users WHERE lower(email) = %s", (invite.email,)
        ).fetchone()
        if exists:
            parser.error("Este e-mail já está vinculado a uma conta.")
        company = conn.execute(
            """INSERT INTO companies (id, name, allow_external_ai)
               VALUES (gen_random_uuid(), %s, false) RETURNING id""",
            (name,),
        ).fetchone()
        assert company is not None
        audit(conn, company["id"], None, "workspace_created", name)
        link = issue_invite(conn, company["id"], None, invite)
    print(f"{args.url.rstrip('/')}/#convite={link.token}")


if __name__ == "__main__":
    main()
