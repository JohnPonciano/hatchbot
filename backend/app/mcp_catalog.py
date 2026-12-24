"""Catálogo de ferramentas que a pessoa conecta com um toque, pelos servidores MCP oficiais.

Cada conexão vira um servidor MCP comum: aprovação de alterações, escolha dos bots e pedido de
acesso no chat funcionam igual aos demais. `login` diz como conectar:

- `auto`: o ZaiZai se cadastra sozinho no serviço; a pessoa só faz login.
- `setup`: o serviço exige um aplicativo cadastrado por quem administra o servidor
  (MCP_OAUTH_<ID>_CLIENT_ID e MCP_OAUTH_<ID>_CLIENT_SECRET). Sem isso, a tela avisa.
- `token`: a pessoa cola uma chave criada no próprio serviço.
"""

from dataclasses import dataclass
from typing import Any, Literal
from uuid import UUID

from psycopg.types.json import Jsonb

from . import mcp, mcp_oauth
from .db import Connection
from .enterprise import audit
from .integrations import IntegrationOwner


@dataclass(frozen=True)
class App:
    id: str
    name: str
    category: str
    detail: str
    url: str
    login: Literal["auto", "setup", "token"] = "auto"
    token_help: str = ""
    # Mexe com dinheiro ou apaga dados de produção: alterar pede confirmação mesmo com autonomia ligada.
    protected: bool = False


APPS = {app.id: app for app in (
    App("calendly", "Calendly", "agenda", "Consulta horários livres e cria agendamentos. Precisa de conta no Calendly com os tipos de evento prontos.",
        "https://mcp.calendly.com"),
    App("calcom", "Cal.com", "agenda", "Consulta horários livres e cria agendamentos. Precisa de conta no Cal.com com os tipos de evento prontos.",
        "https://mcp.cal.com/mcp"),
    App("zoom", "Zoom", "agenda", "Marca reuniões e consulta gravações.",
        "https://mcp.zoom.us/mcp/zoom/streamable", "setup"),
    App("fireflies", "Fireflies", "agenda", "Busca transcrições e resumos das suas reuniões.",
        "https://api.fireflies.ai/mcp"),
    App("granola", "Granola", "agenda", "Consulta as anotações das suas reuniões.",
        "https://mcp.granola.ai/mcp"),
    App("fathom", "Fathom", "agenda", "Busca resumos, transcrições e pendências das suas reuniões.",
        "https://api.fathom.ai/mcp"),
    App("otter", "Otter", "agenda", "Busca transcrições e resumos das suas conversas gravadas.",
        "https://mcp.otter.ai/mcp"),
    App("readai", "Read AI", "agenda", "Consulta resumos e transcrições das suas reuniões.",
        "https://api.read.ai/mcp"),
    App("tldv", "tl;dv", "agenda", "Consulta gravações, transcrições e anotações das suas reuniões.",
        "https://mcp.tldv.io/mcp"),
    App("notion", "Notion", "docs", "Busca, lê e edita páginas e bases de dados.",
        "https://mcp.notion.com/mcp"),
    App("airtable", "Airtable", "docs", "Lê e atualiza registros das suas bases.",
        "https://mcp.airtable.com/mcp"),
    App("typeform", "Typeform", "docs", "Cria formulários e lê as respostas.",
        "https://api.typeform.com/mcp"),
    App("jotform", "Jotform", "docs", "Cria formulários e lê as respostas.",
        "https://mcp.jotform.com"),
    App("slack", "Slack", "projetos", "Busca conversas e envia mensagens nos canais.",
        "https://mcp.slack.com/mcp", "setup"),
    App("linear", "Linear", "projetos", "Cria e acompanha tarefas, projetos e ciclos.",
        "https://mcp.linear.app/mcp"),
    App("trello", "Trello", "projetos", "Cria e atualiza cartões e consulta seus quadros.",
        "https://mcp.trello.com/v1"),
    App("jira", "Jira e Confluence", "projetos", "Cria e atualiza tarefas do Jira e lê o Confluence.",
        "https://mcp.atlassian.com/v1/mcp"),
    App("asana", "Asana", "projetos", "Cria e acompanha tarefas e projetos.",
        "https://mcp.asana.com/v2/mcp", "setup"),
    App("monday", "monday.com", "projetos", "Consulta quadros e atualiza itens.",
        "https://mcp.monday.com/mcp"),
    App("clickup", "ClickUp", "projetos", "Cria tarefas, comenta e consulta listas.",
        "https://mcp.clickup.com/mcp"),
    App("todoist", "Todoist", "projetos", "Cria, organiza e conclui suas tarefas.",
        "https://ai.todoist.net/mcp"),
    App("zapier", "Zapier", "projetos", "Usa as ações que você liberar no Zapier, em milhares de aplicativos.",
        "https://mcp.zapier.com/api/v1/connect"),
    App("make", "Make", "projetos", "Roda e consulta seus cenários de automação do Make.",
        "https://mcp.make.com"),
    App("hubspot", "HubSpot", "vendas", "Consulta contatos, empresas e negócios do CRM.",
        "https://mcp.hubspot.com", "setup"),
    App("attio", "Attio", "vendas", "Consulta e atualiza contatos e negócios do CRM.",
        "https://mcp.attio.com/mcp"),
    App("pipedrive", "Pipedrive", "vendas", "Consulta e atualiza contatos, negócios e atividades do CRM.",
        "https://mcp.pipedrive.ai/mcp"),
    App("omie", "Omie", "vendas", "Consulta e registra dados do seu ERP: clientes, pedidos e financeiro.",
        "https://api.omie.com.br/mcp", protected=True),
    App("brevo", "Brevo", "vendas", "Cuida de contatos, listas e campanhas de e-mail.",
        "https://mcp.brevo.com/v1/brevo/mcp"),
    App("klaviyo", "Klaviyo", "vendas", "Consulta clientes e campanhas e prepara e-mails da loja.",
        "https://mcp.klaviyo.com/mcp"),
    App("intercom", "Intercom", "vendas", "Busca conversas e contatos do atendimento.",
        "https://mcp.intercom.com/mcp"),
    App("mercadopago", "Mercado Pago", "vendas", "Consulta e gerencia sua conta de pagamentos.",
        "https://mcp.mercadopago.com/mcp", protected=True),
    App("stripe", "Stripe", "vendas", "Consulta clientes, cobranças e assinaturas.",
        "https://mcp.stripe.com/", protected=True),
    App("paypal", "PayPal", "vendas", "Consulta transações e gerencia faturas.",
        "https://mcp.paypal.com/mcp", protected=True),
    App("metricool", "Metricool", "criacao", "Agenda posts e consulta os números das suas redes sociais.",
        "https://ai.metricool.com/mcp"),
    App("gamma", "Gamma", "criacao", "Cria apresentações, documentos e páginas.",
        "https://mcp.gamma.app/mcp"),
    App("canva", "Canva", "criacao", "Busca, cria e exporta designs.", "https://mcp.canva.com/mcp"),
    App("miro", "Miro", "criacao", "Lê e cria conteúdo nos seus quadros.", "https://mcp.miro.com/"),
    App("webflow", "Webflow", "criacao", "Edita páginas e conteúdo do seu site.",
        "https://mcp.webflow.com/mcp"),
    App("wix", "Wix", "criacao", "Gerencia seu site e o conteúdo dele.", "https://mcp.wix.com/mcp"),
    App("github", "GitHub", "dev", "Lê repositórios e gerencia issues e pull requests.",
        "https://api.githubcopilot.com/mcp/", "token",
        "Crie em github.com, Settings, Developer settings, Personal access tokens."),
    App("sentry", "Sentry", "dev", "Investiga erros e alertas dos seus projetos.",
        "https://mcp.sentry.dev/mcp"),
    App("supabase", "Supabase", "dev", "Consulta e altera seus projetos e bancos.",
        "https://mcp.supabase.com/mcp", protected=True),
)}
PREFIX = "app:"


def find(app_id: str) -> App:
    if app_id not in APPS:
        raise LookupError("Ferramenta não encontrada no catálogo.")
    return APPS[app_id]


def ready(app: App) -> bool:
    return app.login != "setup" or mcp_oauth.configured_client(app.id) is not None


def token_help(service: str) -> str | None:
    """Onde criar a chave, para as ferramentas que conectam por uma. None nas que abrem um login."""
    app = APPS.get(service.removeprefix(PREFIX)) if service.startswith(PREFIX) else None
    return app.token_help if app is not None and app.login == "token" else None


def protected(app_id: str | None) -> bool:
    return app_id in APPS and APPS[app_id].protected


def listing(conn: Connection, owner: IntegrationOwner) -> list[dict[str, Any]]:
    servers = {row["app"]: row for row in mcp.listing(conn, owner) if row["app"]}
    return [{
        "id": app.id, "name": app.name, "category": app.category, "detail": app.detail,
        "login": app.login, "ready": ready(app), "token_help": app.token_help,
        "server": servers.get(app.id),
    } for app in APPS.values()]


def suggestions(conn: Connection, owner: IntegrationOwner) -> dict[str, str]:
    """Ferramentas ainda não conectadas que um login ou uma chave resolve, para o bot pedir no chat."""
    linked = {row["app"] for row in conn.execute(
        "SELECT app FROM mcp_servers WHERE company_id = %s AND user_id = %s AND app IS NOT NULL",
        (owner.company_id, owner.user_id),
    ).fetchall()}
    return {PREFIX + app.id: app.name for app in APPS.values()
            if app.id not in linked and ready(app)}


def connect(
    conn: Connection, owner: IntegrationOwner, app_id: str, base: str, approval_id: UUID | None,
) -> str:
    app = find(app_id)
    if app.login == "token":
        raise mcp_oauth.OAuthError(f"Cole a chave do {app.name} em Integrações.")
    if not ready(app):
        raise mcp_oauth.NeedsSetup(f"Quem administra o ZaiZai ainda precisa cadastrar o {app.name}.", "setup")
    return mcp_oauth.start(conn, owner, app.id, app.url, base, approval_id)


def _free_name(conn: Connection, owner: IntegrationOwner, app: App) -> str:
    """O nome é único por pessoa e pode já estar num servidor cadastrado à mão."""
    taken = {row["name"].casefold() for row in conn.execute(
        """SELECT name FROM mcp_servers WHERE company_id = %s AND user_id = %s
               AND app IS DISTINCT FROM %s""", (owner.company_id, owner.user_id, app.id)).fetchall()}
    names = [app.name, f"{app.name} (conta)", *(f"{app.name} {number}" for number in range(2, 99))]
    return next(name for name in names if name.casefold() not in taken)


def _store(
    conn: Connection, owner: IntegrationOwner, app: App, tools: list[dict[str, Any]],
    login: dict[str, Any] | None, token: str | None,
) -> None:
    """Reconectar mantém a linha, e com ela os bots que já usavam a ferramenta."""
    from .secret_store import encrypt_key

    with conn.transaction():
        row = conn.execute(
            """INSERT INTO mcp_servers (company_id, user_id, name, url, app, tools, synced_at)
               VALUES (%s, %s, %s, %s, %s, %s, clock_timestamp())
               ON CONFLICT (company_id, user_id, app) WHERE app IS NOT NULL DO UPDATE SET
                   url = EXCLUDED.url, tools = EXCLUDED.tools, synced_at = EXCLUDED.synced_at,
                   last_error = NULL
               RETURNING id""",
            (owner.company_id, owner.user_id, _free_name(conn, owner, app), app.url, app.id, Jsonb(tools)),
        ).fetchone()
        assert row is not None
        conn.execute(
            "UPDATE mcp_servers SET encrypted_oauth = %s, encrypted_token = %s WHERE id = %s",
            (mcp_oauth.seal(owner, row["id"], login) if login else None,
             encrypt_key(mcp.scope(owner, row["id"]), token) if token else None, row["id"]),
        )
        audit(conn, owner.company_id, owner.user_id, "app.connected", app.name)


def finish(
    conn: Connection, owner: IntegrationOwner, state: str, code: str, iss: str,
) -> tuple[App, UUID | None]:
    """Volta do login: troca o código, lê as ferramentas e guarda a conexão."""
    flow = mcp_oauth.take(conn, owner, state)
    app = find(flow["app"])
    login = mcp_oauth.finish(conn, flow, code, iss)
    tools = mcp.fetch_tools(mcp.check_url(app.url), {"Authorization": f"Bearer {login['access']}"})
    _store(conn, owner, app, tools, login, None)
    return app, flow["approval_id"]


def use_token(conn: Connection, owner: IntegrationOwner, app_id: str, token: str) -> None:
    app = find(app_id)
    if app.login != "token":
        raise mcp_oauth.OAuthError(f"O {app.name} conecta pelo login, sem chave.")
    tools = mcp.fetch_tools(mcp.check_url(app.url), {"Authorization": f"Bearer {token}"})
    _store(conn, owner, app, tools, None, token)


def disconnect(conn: Connection, owner: IntegrationOwner, app_id: str) -> None:
    app = find(app_id)
    with conn.transaction():
        row = conn.execute(
            """DELETE FROM mcp_servers WHERE company_id = %s AND user_id = %s AND app = %s
               RETURNING id, encrypted_oauth""", (owner.company_id, owner.user_id, app.id)).fetchone()
        if row is None:
            raise LookupError(f"O {app.name} não está conectado.")
        audit(conn, owner.company_id, owner.user_id, "app.disconnected", app.name)
    if row["encrypted_oauth"]:
        mcp_oauth.revoke(mcp_oauth.unseal(owner, row["id"], row["encrypted_oauth"]))


def link(conn: Connection, owner: IntegrationOwner, app_id: str, bot_id: UUID, enabled: bool) -> bool:
    """Liga ou desliga a ferramenta num bot da pessoa. False quando ela não está conectada.
    Roda na transação de quem chama."""
    bot = conn.execute("SELECT 1 FROM bots WHERE id = %s AND company_id = %s AND user_id = %s",
                       (bot_id, owner.company_id, owner.user_id)).fetchone()
    if bot is None:
        raise LookupError("Bot não encontrado.")
    server = conn.execute(
        "SELECT id FROM mcp_servers WHERE company_id = %s AND user_id = %s AND app = %s",
        (owner.company_id, owner.user_id, app_id)).fetchone()
    if server is None:
        return False
    conn.execute(
        "INSERT INTO bot_mcp_servers (bot_id, server_id) VALUES (%s, %s) ON CONFLICT DO NOTHING"
        if enabled else "DELETE FROM bot_mcp_servers WHERE bot_id = %s AND server_id = %s",
        (bot_id, server["id"]))
    return True
