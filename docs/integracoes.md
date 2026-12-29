# Integrações

Google, catálogo de serviços e servidores MCP. Tudo fica em **Integrações**, e cada bot só usa o que você liberar.

## Google pessoal (Gmail, Agenda, Drive, Docs, Sheets, Slides e Tarefas)

Cada pessoa conecta a própria conta Google em **Integrações → Ferramentas**. Cada serviço (Gmail, Agenda, Drive, Docs, Sheets, Slides e Tarefas) aparece como uma ferramenta separada, e a pessoa escolhe em cada uma quais bots podem usá-la. O OAuth usa um **Web application** do Google Cloud, com a URI de redirecionamento `https://SEU-DOMINIO/api/plugins/google/callback` registrada também em `GOOGLE_REDIRECT_URI`. No servidor, configure `GOOGLE_CLIENT_ID` e `GOOGLE_CLIENT_SECRET` apenas nos secrets da implantação e ative as APIs Gmail, Google Calendar e Google Drive no mesmo projeto.

Os escopos solicitados são `openid`, `email`, `gmail.modify`, `gmail.compose`, `calendar.events` e `drive`. A leitura roda na hora. Alterações, como criar rascunho, organizar e-mail, criar evento ou editar arquivo, seguem o [nível de autonomia](bots.md#autonomia) do bot: no padrão, aparece um cartão de aprovação. O Gmail **nunca envia** mensagens, a Agenda não convida participantes e o Drive não compartilha, apaga nem move arquivos. Os bots buscam e-mails com a sintaxe do Gmail, leem o texto completo e consultam a agenda em qualquer período de até um ano. Com a tela de consentimento em modo **Testing**, o Google encerra cada login depois de 7 dias; publique o aplicativo para o login durar. Conexões feitas com os escopos antigos de leitura precisam ser refeitas para conceder as novas permissões.

Docs, Sheets, Slides e Tarefas usam os [servidores MCP oficiais do Google Workspace](https://developers.google.com/workspace/guides/configure-mcp-servers) (`docsmcp`, `sheetsmcp`, `slidesmcp` e `tasksmcp` em `googleapis.com/mcp/v1`) com o mesmo login: o token de acesso da pessoa vai no cabeçalho `Authorization` de cada chamada `tools/call` e nunca entra no contexto do modelo. Para habilitar, ative no mesmo projeto do Google Cloud as APIs **Google Docs**, **Google Sheets**, **Google Slides** e **Google Tasks** e também os serviços MCP correspondentes (`docsmcp.googleapis.com`, `sheetsmcp.googleapis.com`, `slidesmcp.googleapis.com` e `tasksmcp.googleapis.com`). Docs, Sheets e Slides aceitam o escopo `drive` já concedido; Tarefas pede o escopo `tasks`, então quem conectou antes precisa reconectar uma vez. As ferramentas são fixas e estreitas (ler documento, trocar ou acrescentar texto, ler e escrever intervalos de planilha, ler e trocar texto em slides, listar, criar e concluir tarefas); ficam atrás de `search_tools` para não lotar o prompt, e as alterações também seguem o nível de autonomia.

## WhatsApp e Instagram

No topo de **Integrações → Ferramentas**. A pessoa escolhe o bot e entra uma vez no navegador dele: o WhatsApp pelo QR code,
o Instagram pelo login. O cartão mostra quais bots estão conectados e deixa desconectar. Não é uma conexão por aplicativo, então vale para aquele bot.

Quem vende produtos vê também **Nuvemshop** e **Mercado Livre**, do mesmo jeito: a pessoa entra pelo navegador do bot. O app
não confere se essas contas seguem conectadas, e o Mercado Livre pode pedir uma verificação no primeiro acesso.

## Sugeridas para a empresa

A lista abre com as ferramentas do ramo da ficha do espaço (`company.suggest_tools`): agenda e pagamento
para quem marca horário, pagamento e planilha para loja. É regra fixa e não gasta créditos.

## Asaas e Pagar.me

Aparecem como **Em breve**, com o que dá para fazer hoje. Ainda não há conexão com eles. Ficam em `soonTools`, em `pluginApps.ts`.

## Limite de uso por dia

Cada ferramenta conectada mostra o que lê, o que altera e quanto já usou no dia. Por padrão são 200 alterações por dia
por empresa, 50 mensagens de WhatsApp e 10 acompanhamentos de clientes. Quem administra muda o número na própria ferramenta. Passou do limite, a ação
não acontece e o bot diz o motivo; ler continua liberado. A regra está em `backend/app/manifest.py`.

## Catálogo de ferramentas

Em **Integrações → Ferramentas**, a pessoa conecta 42 serviços além do Google, como Notion, Trello, Pipedrive,
Omie, Brevo, Zapier, Canva e Mercado Pago. O login usa o MCP oficial de cada serviço com OAuth 2.1 e PKCE: o ZaiZai
se registra sozinho, guarda o token criptografado e o renova. Depois, a pessoa escolhe os bots.

- **GitHub** usa um token de acesso colado na tela.
- **Slack, HubSpot, Asana e Zoom** exigem um aplicativo cadastrado antes. Crie o aplicativo no painel do serviço, com
  o retorno `https://SEU-DOMINIO/api/plugins/apps/callback`, e preencha `MCP_OAUTH_<SERVIÇO>_CLIENT_ID` e
  `MCP_OAUTH_<SERVIÇO>_CLIENT_SECRET`.
- **Zapier** só oferece as ações que a pessoa liberar na conta dela.
- Em **Mercado Pago, Stripe, PayPal, Omie e Supabase**, alterar algo sempre pede aprovação, em qualquer nível de autonomia.

Os serviços ficam em `backend/app/mcp_catalog.py`. Só entra como `auto` o servidor oficial que publica o registro
automático (`registration_endpoint` ou `client_id_metadata_document_supported`): confira com `mcp_oauth.discover(url)`.

Conector novo precisa de um playbook que o ensine: inclua o id em `apps` de uma habilidade em
`backend/app/skill_library.py`. Sem isso, `python -m evals.gate` reprova. Se o provedor exige aplicativo próprio, use
`setup`: ele aparece como indisponível até o cadastro ser feito.

## Outros servidores MCP

Em **Integrações → Avançado**, conecte servidores
[MCP](https://modelcontextprotocol.io) com transporte Streamable HTTP. Informe o
nome, a URL e, se o servidor pedir, um token. O token fica cifrado com a chave de
`integration-secrets` e nunca volta para o navegador. Ao salvar, o ZaiZai lê as
ferramentas do servidor (`tools/list`). Use o botão de atualizar quando o
servidor mudar.

Em **Configurações do bot → Ferramentas**, escolha os servidores que
ele pode usar. No chat, peça pelo que precisa (no modo mock, cite o nome da
ferramenta, por exemplo `buscar_pedido pedido: 42`):

- Ferramentas marcadas como só leitura pelo servidor (`readOnlyHint`) rodam na
  hora. O cartão mostra os argumentos e o resultado, e o bot responde com os
  dados.
- As demais seguem o [nível de autonomia](bots.md#autonomia). No padrão, aparecem num cartão
  **Aprovar e rodar**, e nada é chamado antes do seu OK. Depois de aprovada, a chamada roda no `agent-worker` e o bot conta o
  resultado. Se o worker reiniciar no meio, a chamada não é repetida.
- Cada mensagem permite até 3 chamadas seguidas por bot. Resultados acima de
  6 mil caracteres são cortados.

Rede e isolamento:

- Só servidores HTTPS em endereços públicos. A conexão fica presa ao IP conferido
  (proteção contra DNS rebinding) e redirecionamentos são recusados.
- Para usar um servidor da rede interna, o operador inclui o host em
  `MCP_ALLOWED_HOSTS`. Para esses hosts, HTTP também é aceito.
- Com as APIs externas desligadas no workspace, só os servidores internos
  liberados funcionam.
- Servidores e tokens pertencem a quem os cadastrou. Outra pessoa, mesmo da
  mesma empresa, não vê nem liga esses servidores aos bots dela.
