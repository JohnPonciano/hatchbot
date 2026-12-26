# ZaiZai

Assistentes de IA para pequenas e médias empresas. Cada pessoa cria seus bots, conecta as ferramentas que já usa e pede o
trabalho pelo chat. O bot pesquisa, navega em sites, mexe em planilhas e agenda, e pergunta antes do que não tem volta.

No código e nas variáveis de ambiente, o produto ainda aparece como **Dot**, o nome antigo.

## O que ele faz

- **Conversa e entrega.** Responde ao vivo, pesquisa na web com fontes, roda Python e gera Word, Excel, PowerPoint e PDF.
- **Navega.** Cada bot tem um navegador próprio, que guarda os logins. Também pode usar o navegador do seu computador, pelo
  [app desktop](docs/app-desktop.md).
- **Usa suas ferramentas.** Gmail, Agenda, Drive, Docs, Planilhas e outros 42 serviços, como Notion, Trello, Pipedrive e
  Mercado Pago, além de qualquer servidor MCP.
- **Trabalha sozinho.** Rotinas com hora marcada, vigias que chamam quando algo é urgente e tarefas delegadas entre bots.
- **Fala.** Mensagens de voz e ligações com o bot.
- **Atende empresas.** Contas e convites, planos com créditos, auditoria e um painel para quem administra a instalação.

### Quanto ele decide sozinho

Você escolhe o nível de cada bot em **Configurações do bot → Permissões**:

| Nível | Enviar e alterar | Publicar código |
|---|---|---|
| **Pergunta antes** (padrão) | pergunta | pergunta |
| **Faz e me avisa** | faz e avisa | pergunta |
| **Faz tudo** | faz | faz |

Em todos, pagar, apagar e mexer nos arquivos ou programas do seu computador pedem confirmação.

### O que ainda não faz

- **WhatsApp oficial.** O acesso é pelo WhatsApp Web, no navegador do bot. Não há integração com a API da Meta.
- **CRM nos vigias.** As fontes de leads e disparos leem dados de demonstração. Dados reais entram pelo
  [endereço de entrada](docs/bots.md#vigias).
- **Baixar arquivos pelo navegador do bot.** Os downloads ficam desligados.
- **Sem tela, só pela API.** A conferência periódica de sites e apps e a ligação de um bot a um repositório do GitHub.

## Rodar

Precisa de Docker com Compose v2.

```sh
./instalar.sh
```

No Windows, dê dois cliques em `instalar.cmd`. O instalador gera as senhas, sobe os serviços e mostra como entrar. O app abre em
<http://127.0.0.1:8077>.

Para só experimentar, sem configurar nada:

```sh
docker compose up --build -d
```

Entre com `ana@demo.local` e a senha `dot-demo-local`. Nesse modo, as respostas são simuladas e nenhuma mensagem vai para uma IA externa. Para usar
uma IA de verdade, veja [Modelos de IA](docs/modelos-de-ia.md).

## Como é por dentro

```
navegador ──> web (nginx + React) ──> api (FastAPI) ──> PostgreSQL
                                         │                  ▲
                                         │                  ├── worker        rotinas, vigias e avisos
                                         │                  └── agent-worker  fila dos bots
                                         ├──> navegador dos bots  (um contêiner por bot)
                                         └──> workstation         (máquina de código)
```

O PostgreSQL guarda tudo e também é a fila. O navegador e a máquina de código saem para a internet só pelo proxy
`browser-egress`, sem acesso à rede interna.

| Pasta | O que tem |
|---|---|
| `backend/app` | API (`api.py`), `worker.py`, fila dos bots (`jobs.py`), modo agente (`agent.py`), modelos (`providers.py`) e `migrations/` |
| `backend/tests`, `backend/evals` | Testes e avaliação da qualidade dos bots |
| `frontend/src` | Interface em React e Vite |
| `browser` | Navegador dos bots, supervisor dos contêineres e proxy de saída |
| `workstation` | Máquina de desenvolvimento dos bots |
| `deploy` | Caddy, para publicar com HTTPS |

O app desktop fica em [`JohnPonciano/zaizai-desktop`](https://github.com/JohnPonciano/zaizai-desktop).

## Desenvolver

Com PostgreSQL 16, Python 3.12 e Node 22, dá para subir tudo sem Docker (só no Linux):

```sh
python3 .claude/skills/verify-dot/scripts/dot.py up
```

O app abre em <http://127.0.0.1:18100>. Troque `up` por `test` para rodar a suíte do backend, por `doctor` para conferir a
instância e por `down` para encerrar. O [guia](.claude/skills/verify-dot/SKILL.md) mostra como testar as telas.

Antes de abrir um PR:

```sh
python3 .claude/skills/verify-dot/scripts/dot.py test
(cd backend && ruff check app tests)
(cd frontend && npm run lint && npm test && npm run build)
python3 .github/ratchet.py
```

As regras do projeto estão no [CLAUDE.md](CLAUDE.md). **Push na `main` publica em produção** se o CI passar.

## Documentação

| Assunto | Onde |
|---|---|
| Instalar, atualizar, cadastro, avisos no celular e deploy | [Instalação e operação](docs/instalacao.md) |
| Provedores, níveis de modelo, créditos e avaliação | [Modelos de IA e créditos](docs/modelos-de-ia.md) |
| Primeiro acesso, ficha da empresa e espaços | [Empresa, equipe e espaços](docs/empresa-e-equipe.md) |
| Capacidades, autonomia, navegador, rotinas e vigias | [Bots](docs/bots.md) |
| Envio pelo WhatsApp com uma conta de verdade | [Roteiro do teste](docs/whatsapp-teste-real.md) |
| Google, catálogo de serviços e MCP | [Integrações](docs/integracoes.md) |
| Ler, gerar e pré-visualizar | [Arquivos](docs/arquivos.md) |
| Mensagens de voz e ligações | [Voz](docs/voz.md) |
| Navegador e arquivos do computador da pessoa | [App desktop](docs/app-desktop.md) |
| Bots que escrevem código | [Máquina de desenvolvimento](docs/maquina-de-desenvolvimento.md) |
| Painel do super admin | [Plataforma](docs/plataforma.md) |
| Equipe para lojas que vendem pelo WhatsApp | [plano-equipe-lojas.md](docs/plano-equipe-lojas.md) |
| Equipe para empresas de serviços | [plano-equipe-servicos.md](docs/plano-equipe-servicos.md) |
| Planos em andamento | [Evolução dos bots](docs/plano-bots.md) e [tarefas longas](docs/plano-tarefas-longas.md) |
