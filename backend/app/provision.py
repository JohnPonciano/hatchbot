import argparse

from pydantic import ValidationError

from .db import connect
from .enterprise import InviteInput, audit, create_workspace, issue_invite


def main() -> None:
    parser = argparse.ArgumentParser(description="Provisione um workspace privado do Zaizai.")
    parser.add_argument("workspace", help="Nome da empresa")
    parser.add_argument("admin_email", help="E-mail do primeiro administrador")
    parser.add_argument("--url", default="http://127.0.0.1:8077", help="Endereço privado do Zaizai")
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
        company_id = create_workspace(conn, name)
        audit(conn, company_id, None, "workspace_created", name)
        link = issue_invite(conn, company_id, None, invite)
    print(f"{args.url.rstrip('/')}/#convite={link.token}")


if __name__ == "__main__":
    main()
