# Dot · Assistente interno

MVP local com um chat privado, uma ferramenta somente leitura que compara formulários com o CRM sintético e checagens agendadas que rodam em um worker separado. O chat, as propostas, os resultados, as tarefas e os avisos ficam no PostgreSQL.

Crie perfis de bots com nome, foco e instruções e reúna até quatro deles na mesma conversa. Cada bot pode se apoiar nas respostas dos anteriores na rodada.

Com um provedor real, a resposta sai **ao vivo, token a token**: o texto do reply é transmitido pelo SSE enquanto o modelo escreve, e as respostas renderizam **markdown** (listas, tabelas, código). No modo mock e nos provedores sem streaming, a resposta chega inteira como sempre.

No menu de uma mensagem sua, escolha **Criar rotina** para repetir o pedido com um bot da equipe. Revise o texto, o bot e a frequência antes de confirmar. O formulário usa apenas o texto, sem anexos ou histórico. Gerencie a execução em **Tarefas**.

Nas respostas, use **Copiar código** para um bloco individual ou **Baixar CSV** para uma tabela. O CSV usa UTF-8 e ponto e vírgula como separador.

## Instalação rápida

Os instaladores verificam o Docker, geram o `.env` com senhas aleatórias, sobem tudo e mostram como entrar. Podem ser rodados de novo para atualizar ou mudar a configuração.

- **Linux e macOS:** `./instalar.sh`
- **Windows:** dois cliques em `instalar.cmd` (ou `powershell -ExecutionPolicy Bypass -File .\instalar.ps1`)

O instalador pergunta:

1. **Onde rodar.** *Local* deixa o Dot só nesta máquina, em http://127.0.0.1:8077. *Servidor* (só no `instalar.sh`) publica com domínio e HTTPS automático pelo Caddy. O DNS do domínio precisa apontar para o servidor, com as portas 80 e 443 liberadas.
2. **Contas.** Contas de demonstração, ou o seu workspace de verdade: o instalador cria a empresa e mostra o link de convite do primeiro administrador.
3. **IA 100% local.** Sobe o Ollama em um container e baixa o modelo escolhido (padrão `qwen2.5:7b`, uns 8 GB de RAM). Depois, em **Integrações**, escolha **Ollama**. Nenhuma mensagem sai da máquina. Sem o Ollama, use as APIs externas em **Integrações**.

Os serviços opcionais são ativados por `COMPOSE_PROFILES` no `.env`: `ollama` para a IA local e `public` para o Caddy com HTTPS.

### Atualizar uma instalação existente

Rode `./update.sh` no Linux ou macOS, ou `powershell -File .\update.ps1` no Windows,
na pasta da instalação. O script mantém os volumes e salva o banco, o `.env`, a
chave das integrações e, quando houver um contêiner de navegador, os perfis em
`browser-profiles.tar`. O navegador é pausado durante a cópia dos perfis.

### Servidor em casa com Cloudflare Tunnel e Supabase

Para publicar a partir de um computador comum, sem abrir portas no roteador:

1. No painel da Cloudflare, em **Zero Trust → Networks → Tunnels**, crie um túnel e adicione o hostname público (ex.: `zaizai.suaempresa.com.br`) apontando para `http://web:80`. Copie o token do conector.
2. No Supabase, abra **Connect → Session pooler** e copie a URI (porta 5432), com a senha do banco. O *Transaction pooler* (porta 6543) não funciona com o app, que usa LISTEN/NOTIFY.
3. Rode `./instalar.sh`, escolha **3) Servidor em casa** e, em banco de dados, **2) Supabase**.

O instalador ativa o perfil `tunnel` (container `cloudflared`), desliga o PostgreSQL local (`DB_REPLICAS=0`) e cria as tabelas no schema `zaizai` (`DB_SCHEMA`), fora da API de dados do Supabase, que só expõe o `public`. Faça backup do volume `integration-secrets`: sem a chave dele, as chaves de IA salvas no banco não podem ser lidas.

## Subir em modo mock

Requer Docker com o plugin Compose v2. Os comandos são independentes do agente de desenvolvimento.

```sh
cp .env.example .env
docker compose up --build -d
docker compose ps -a
```

### Windows com Docker Desktop

No Explorador do Windows, abra a pasta do projeto e dê dois cliques em `iniciar-dot.cmd`. Ele inicia o Docker Desktop se necessário, sobe a demo local e abre o navegador quando a API responder.

Abra o Docker Desktop e espere o engine iniciar. No **PowerShell**, execute:

```powershell
Set-Location 'D:\projeto-leadhunter\magiclab\gemini-hatch'
docker compose version
docker compose up --build -d
docker compose ps -a
```

Se aparecer `unknown shorthand flag: 'f'` ou `unknown flag: --build`, chame o executável do Compose diretamente no PowerShell:

```powershell
Set-Location 'D:\projeto-leadhunter\magiclab\gemini-hatch'
$compose = "$env:ProgramFiles\Docker\Docker\resources\bin\docker-compose.exe"
& $compose up --build -d
& $compose ps -a
```

O modo mock já tem configuração padrão. A cópia do `.env.example` é opcional para o primeiro teste no PowerShell. Se preferir usar o WSL, habilite a integração da sua distribuição em **Docker Desktop → Settings → Resources → WSL Integration**.

### Verificar se o app está pronto

Abra **http://127.0.0.1:8077/api/health**. Quando responder com `{"status":"ok"}`, a interface consegue acessar a API e o PostgreSQL. Em `docker compose ps -a`, procure `db`, `api`, `worker` e `web` ativos. O `bootstrap` termina com código 0.

- Se `docker compose` mostrar `unknown command` ou `unknown flag: --build` no WSL, execute os comandos no PowerShell com o Docker Desktop iniciado ou habilite a integração do WSL.
- Se o Docker indicar um erro de conexão com o daemon, abra o Docker Desktop e aguarde o engine antes de tentar novamente.
- Se os contêineres iniciarem e a página continuar indisponível, rode `docker compose logs --tail=80 bootstrap api worker web` para identificar qual serviço falhou.

Abra **http://127.0.0.1:8077**. Use `ana@demo.local` ou `bruno@demo.local` com a senha de `DEMO_PASSWORD` no seu `.env` (`dot-demo-local` no exemplo). São contas sintéticas em empresas distintas, com conversas privadas. O Compose publica somente a interface e somente em loopback. Use a demo localmente.

O serviço `bootstrap` aplica as migrações SQL versionadas e o seed antes de iniciar a API e o worker. É esperado que ele termine com código 0. O volume do PostgreSQL preserva o estado entre reinícios. Para acompanhar o app e depois pará-lo:

```sh
docker compose logs -f api worker
docker compose down
```

## Validar a demo

1. Entre como Ana e pergunte **Tem lead de formulário que não chegou no CRM?**. A resposta deve indicar `FORM-102` (Campanha de inverno), `FORM-103` (Pedido de demonstração) e o horário da checagem em UTC. `FORM-101` já está no CRM.
2. Peça **Me avisa em dois minutos se ainda tem lead faltando.**. O chat mostra a ação, o horário e o destinatário. Antes de clicar em **Agendar**, a tela **Tarefas** deve ficar vazia. O horário é calculado quando a proposta aparece. Se o horário passar antes da confirmação, peça uma nova proposta.
3. Confirme, confira a tarefa **Pendente** e feche a aba. Deixe os serviços do Compose rodando. Passado o horário da proposta, reabra o app e confira a tarefa **Concluída** e o aviso em **Notificações**. Com todos os leads no CRM, o worker registra a execução sem emitir aviso.
4. Volte à conversa e pergunte **E o lead de antes?**. O Dot recupera o resultado mais recente gravado naquela conversa, com os IDs, origens e horário originais. A consulta agendada também fica disponível como contexto.
5. Confirme outra tarefa e teste **Cancelar tarefa** antes da execução. Saia e entre como Bruno. O histórico, as tarefas e os avisos de Ana ficam privados. A checagem de Bruno indica `FORM-202` (Página de contato).

O chat usa as 12 últimas mensagens e até três checagens salvas da conversa. A execução agendada usa somente código e PostgreSQL. A transação do worker bloqueia a tarefa durante a execução e persiste o resultado e o aviso condicional juntos. A execução e a notificação têm restrições de unicidade por tarefa. Falhas ficam visíveis na tela **Tarefas** e nos logs do worker.

## Workspace B2B

### Entrar ou cadastrar

Na rota `/`, escolha **Entrar** ou **Cadastrar**. Os instaladores ativam o cadastro inicial em modo local. Em uma instalação existente, defina `DOT_LOCAL_SIGNUP=1` no `.env`, atualize os contêineres e abra `http://127.0.0.1:8077` para criar o primeiro workspace sem configurar e-mail. Depois, membros da equipe entram por convite.

### Pedido de acesso (aprovação pela equipe)

Para enviar o aviso de recebimento, o convite após aprovação e os links de recuperação
de senha pelo SendGrid, verifique o domínio/remetente no painel do SendGrid e configure
**somente nos secrets da implantação** (ou no `.env` local, nunca no Git):

```dotenv
DOT_PUBLIC_URL=https://seu-dominio.example
DOT_DEMO_MODE=0
COOKIE_SECURE=1
DOT_MAIL_FROM=noreply@xunseen.com
DOT_SENDGRID_API_KEY=<chave-SendGrid-privada>
```

`DOT_MAIL_FROM` aceita um endereço verificado, com nome de exibição opcional.
A visão geral da Plataforma mostra o provedor configurado ou qual variável precisa ser ajustada.
O app responde de forma neutra a pedidos de acesso e recuperação:
não confirma se um e-mail tem conta. A recuperação envia um link de uso único, válido
por 30 minutos; redefinir a senha encerra todas as sessões anteriores. Sem envio
configurado, o pedido ainda entra na Plataforma, mas **nenhum e-mail é enviado**.

Com `DOT_SIGNUP_REQUESTS=1` (padrão), **Cadastrar** na rota `/` abre o formulário **Peça seu acesso**: e-mail, nome, telefone, nome da empresa (opcional) e como a pessoa conheceu o ZaiZai. O pedido cai na aba **Cadastros** da Plataforma, com um contador de pendentes.

Ao **Aprovar**, o ZaiZai cria a empresa (dá para ajustar o nome antes) e um convite de administrador que vale 72 horas. Com a API SendGrid configurada, o convite vai por e-mail; sem envio de e-mail, a Plataforma mostra o link uma única vez para você copiar e mandar. **Recusar** só fecha o pedido, sem avisar a pessoa. As duas ações ficam no registro da Plataforma.

Administradores de cada workspace também podem convidar membros em **Administração
do workspace**. O convite é enviado por e-mail quando o provedor está configurado;
a tela sempre oferece o link de uso único para encaminhamento manual caso não chegue.

A resposta do formulário é sempre a mesma, tenha a pessoa conta ou não, e há limite de pedidos por IP e por e-mail. Esse modo tem prioridade sobre o cadastro automático por e-mail; para usar o cadastro automático, defina `DOT_SIGNUP_REQUESTS=0`.

### Cadastro pelo site

O primeiro administrador seleciona **Cadastrar** no login, confirma seu e-mail de trabalho e escolhe o nome da empresa, seu nome e a senha. O link vale por uma hora e só pode ser usado uma vez. O Dot abre o painel **Workspace**, onde o administrador pode convidar a equipe. As pessoas entram na empresa pelo convite individual enviado pelo administrador.

Para habilitar o cadastro pelo site, configure estas variáveis no `.env` da implantação:

```dotenv
DOT_DEMO_MODE=0
COOKIE_SECURE=1
DOT_SIGNUP_ENABLED=1
DOT_PUBLIC_URL=https://dot.suaempresa.example
DOT_MAIL_FROM=noreply@seu-dominio.example
DOT_SENDGRID_API_KEY=<chave-privada>
```

Use o endereço HTTPS em que as pessoas abrirão o Dot e um remetente verificado no SendGrid. A chave precisa ter a permissão **Mail Send**. SMTP anterior continua aceito como alternativa de compatibilidade, mas não é necessário para SendGrid. O cadastro aplica limites por IP e e-mail. Se a entrega falhar, confira os logs da API e solicite um novo link depois de dois minutos.

O Compose mantém a interface em loopback. Para publicar, coloque o proxy HTTPS à frente dela e preserve o IP de origem pelo proxy confiável, para que o limite por IP funcione por cliente. Configure valores próprios para `POSTGRES_PASSWORD` e `BROWSER_TOKEN` no ambiente publicado.

### Piloto com cadastro por convite

Com `DOT_SIGNUP_ENABLED=0`, o cadastro pelo site fica fechado. Para abrir um piloto sem contas de teste, defina `DOT_DEMO_MODE=0` no `.env`, suba o Compose e provisione o primeiro workspace pelo servidor:

```sh
docker compose up --build -d
docker compose exec api python -m app.provision "Empresa Piloto" admin@empresa.example
```

O comando mostra o link de convite do primeiro administrador. Use `--url` para definir o endereço privado que os membros usarão para abrir o Dot. Em uma implantação HTTPS, defina `COOKIE_SECURE=1`. Cada conta pertence a um workspace nesta versão.

O administrador pode gerar convites de uso único para membros e outros administradores. O link expira em 72 horas. O destinatário define o nome e a senha ao aceitar. No menu **Workspace**, a administração pode cancelar convites, suspender ou reativar acessos, consultar alterações recentes e liberar APIs externas de IA. Novos workspaces começam em modo mock. Suspender um acesso encerra as sessões, cancela as checagens pendentes e pausa as rotinas daquela pessoa.

Se alguém esquecer a senha, o administrador usa **Senha temporária** na lista de membros. A senha aparece uma vez só, vale por 72 horas e derruba as sessões da pessoa. No primeiro login com ela, a pessoa precisa criar a própria senha antes de usar o app. Cada pessoa troca o nome e a senha em **Perfil**, no menu da conta. Trocar a senha encerra as sessões dos outros aparelhos.

### HanniBOT

O HanniBOT aparece como o bot principal para todos. Cada pessoa tem sua própria conversa com ele, inclusive quando pertence à mesma empresa que outras pessoas. A área administrativa mostra dados de membros e mudanças de acesso. As conversas de membros permanecem privadas.

No HanniBOT, envie **Preciso de um bot para acompanhar os leads do CRM.**. Ele apresenta uma proposta de especialista. Use **Revisar sugestão** para ajustar o nome e as instruções, e **Criar bot** para adicionar um bot privado à sua conta. O novo bot tem uma conversa própria. As aprovações para tarefas e rotinas continuam no chat.

## Colocar bots para trabalhar juntos

1. Em **Bots**, escolha o perfil sugerido **Radar** e clique em **Criar bot**. Repita com **Lupa** e **Vigia**, ou use seus próprios nomes e instruções.
2. Na **Conversa**, abra **Respondem** e selecione Radar, Lupa e Vigia nessa ordem. Você pode escolher um bot para conversar individualmente ou limpar a seleção para voltar ao Dot.
3. Envie **Tem lead de formulário que não chegou no CRM?**. Radar busca os dados, Lupa usa a mesma checagem para detalhar as origens e Vigia sugere como acompanhar. Cada resposta é registrada com o nome do bot que a escreveu.
4. Peça **Me avisa em dois minutos se ainda tem lead faltando.**. A equipe compartilha o resultado de uma única consulta e apresenta uma proposta. A tarefa só entra na fila do worker após você confirmar.

Os bots e suas instruções ficam privados na conta que os criou. A conversa preserva o nome de cada bot na data da resposta. O modo mock executa comportamentos predefinidos para os focos Consulta, Análise e Acompanhamento. O provedor OpenAI-compatible recebe as instruções de cada perfil e as contribuições anteriores da rodada.

Para delegar uma entrega a outro bot, abra **+ → Delegar tarefa**, escolha o
responsável e descreva a entrega. Um bot também pode sugerir a delegação na conversa.
O cartão mostra o responsável e a tarefa antes de **Aprovar**. O serviço
`agent-worker` processa a fila do PostgreSQL e devolve na conversa de origem a
resposta, as fontes e os arquivos que a tarefa gerar. As tarefas de bots distintos
podem rodar em paralelo, respeitando os limites de créditos e do provedor. Ajuste
`AGENT_JOB_WORKERS` no ambiente para controlar a concorrência (padrão 2).

## Marketplace de ZaiBots

No **Marketplace**, escolha **Criar template**, selecione um bot e revise o nome, a descrição, as instruções e as ferramentas. **Publicar template** torna essa configuração visível às contas da mesma instalação. **Baixar JSON** permite compartilhar o arquivo para uso em outra instalação. A pessoa que recebe pode usar **Importar JSON** ou abrir um template do catálogo e escolher **Criar minha cópia**.

Um template leva as configurações do bot e os identificadores dos plugins selecionados. Chats, arquivos, perfis de navegador, logins e chaves ficam na conta de origem. Revise o texto antes de compartilhar, pois as instruções escritas manualmente podem conter dados pessoais. Em **Meus templates**, você pode retirar uma publicação. Cópias já criadas continuam disponíveis aos respectivos donos.

## Usar um provedor real

Abra **Integrações** no menu do Dot e selecione **OpenAI**, **Google Gemini**, **Claude** ou **Grok**. Cole a chave da API, use **Buscar modelos** ou informe o ID manualmente, clique em **Testar conexão** e depois em **Salvar e ativar**. O teste envia uma mensagem fixa e valida a resposta sem adicionar mensagens ao chat. A conexão ativa vale para as próximas mensagens e para todos os bots daquela conta.

A interface mostra o provedor, o modelo e se existe uma chave salva. A chave fica criptografada no PostgreSQL e a chave de criptografia fica em um volume separado, `integration-secrets`. Preserve os dois volumes ao mover a instalação. Trocar de provedor substitui a conexão anterior. Para retirar a chave armazenada, ative **Modo mock** ou **Padrão do servidor**. Use apenas dados de demonstração no chat local, pois o provedor ativo recebe as mensagens e o contexto recente.

O Google Gemini usa a chave da API do Google AI Studio. Para detalhes dos formatos, consulte a [API Gemini](https://ai.google.dev/api/generate-content), a [API de mensagens do Claude](https://platform.claude.com/docs/en/api/messages/create) e a [documentação da API xAI](https://docs.x.ai/developers).

### Google pessoal (Gmail, Agenda, Drive, Docs, Sheets, Slides e Tarefas)

Cada pessoa conecta a própria conta Google em **Integrações → Ferramentas**. Cada serviço (Gmail, Agenda, Drive, Docs, Sheets, Slides e Tarefas) aparece como uma ferramenta separada, e a pessoa escolhe em cada uma quais bots podem usá-la. O OAuth usa um **Web application** do Google Cloud, com a URI de redirecionamento `https://SEU-DOMINIO/api/plugins/google/callback` registrada também em `GOOGLE_REDIRECT_URI`. No servidor, configure `GOOGLE_CLIENT_ID` e `GOOGLE_CLIENT_SECRET` apenas nos secrets da implantação e ative as APIs Gmail, Google Calendar e Google Drive no mesmo projeto.

Os escopos solicitados são `openid`, `email`, `gmail.modify`, `gmail.compose`, `calendar.events` e `drive`. A leitura roda imediatamente; toda alteração — criar rascunho, organizar um e-mail, criar evento, editar ou enviar um arquivo de texto — aparece primeiro como cartão de aprovação. O Gmail **nunca envia** mensagens, a Agenda não convida participantes e o Drive não compartilha, apaga nem move arquivos. Os bots buscam e-mails com a sintaxe do Gmail, leem o texto completo e consultam a agenda em qualquer período de até um ano. Com a tela de consentimento em modo **Testing**, o Google encerra cada login depois de 7 dias; publique o aplicativo para o login durar. Conexões feitas com os escopos antigos de leitura precisam ser refeitas para conceder as novas permissões.

Docs, Sheets, Slides e Tarefas usam os [servidores MCP oficiais do Google Workspace](https://developers.google.com/workspace/guides/configure-mcp-servers) (`docsmcp`, `sheetsmcp`, `slidesmcp` e `tasksmcp` em `googleapis.com/mcp/v1`) com o mesmo login: o token de acesso da pessoa vai no cabeçalho `Authorization` de cada chamada `tools/call` e nunca entra no contexto do modelo. Para habilitar, ative no mesmo projeto do Google Cloud as APIs **Google Docs**, **Google Sheets**, **Google Slides** e **Google Tasks** e também os serviços MCP correspondentes (`docsmcp.googleapis.com`, `sheetsmcp.googleapis.com`, `slidesmcp.googleapis.com` e `tasksmcp.googleapis.com`). Docs, Sheets e Slides aceitam o escopo `drive` já concedido; Tarefas pede o escopo `tasks`, então quem conectou antes precisa reconectar uma vez. As ferramentas são fixas e estreitas (ler documento, trocar ou acrescentar texto, ler e escrever intervalos de planilha, ler e trocar texto em slides, listar, criar e concluir tarefas); ficam atrás de `search_tools` para não lotar o prompt, e toda alteração passa pelo cartão de aprovação.

### Ollama no Docker ou IA em outro computador

Para o Ollama do próprio Docker Compose, abra **Integrações → Ollama → Ollama no Docker do ZaiZai** e clique em **Buscar modelos instalados**. O backend acessa `http://ollama:11434/v1` pela rede do Compose. O serviço pode estar ativo sem aparecer em `localhost:11434`, pois o Compose mantém a porta interna. Para verificar os modelos, use `docker compose --profile ollama exec ollama ollama list`.

Se o Ollama ou o LM Studio roda em outro computador da mesma rede:

1. No computador do modelo, habilite o acesso pela rede local. No Ollama, configure `OLLAMA_HOST=0.0.0.0:11434` e reinicie o serviço. No LM Studio, ative **Serve on Local Network** no servidor de API. Permita no firewall as conexões da máquina do ZaiZai.
2. No `.env` do ZaiZai, adicione o IP desse computador em `LOCAL_LLM_ALLOWED_HOSTS`, por exemplo `LOCAL_LLM_ALLOWED_HOSTS=192.168.1.50`. Para mais de um IP, separe por vírgulas. Aplique a configuração com `docker compose up -d api`.
3. Dentro de **Integrações**, escolha o provedor e **Outro computador na rede**. Informe `http://192.168.1.50:11434/v1` para Ollama ou `http://192.168.1.50:1234/v1` para LM Studio. Preencha a chave se o servidor exigir autenticação. Busque os modelos, selecione um e clique em **Testar conexão**. Depois, clique em **Salvar e ativar**.

A opção **Configuração do servidor** continua usando `OLLAMA_URL` ou `LMSTUDIO_URL` do `.env`. Em todos os casos, a conexão parte do servidor do ZaiZai, que precisa alcançar o computador do modelo.

### Provedor padrão do servidor

O padrão é `LLM_PROVIDER=mock`, com respostas determinísticas e sem chamadas externas. Para configurar um endpoint OpenAI-compatible como **Padrão do servidor**, edite o arquivo `.env` local:

```dotenv
LLM_PROVIDER=openai_compatible
LLM_BASE_URL=https://endpoint-do-provedor.example/v1
LLM_MODEL=modelo-do-provedor
LLM_API_KEY=chave-do-provedor
```

Exemplo com o **Alibaba Cloud Model Studio** (Qwen), que tem endpoint OpenAI-compatible:

```dotenv
LLM_PROVIDER=openai_compatible
LLM_BASE_URL=https://dashscope-intl.aliyuncs.com/compatible-mode/v1
LLM_MODEL=qwen3.7-plus
LLM_MODEL_RAPIDO=qwen3.7-flash
LLM_MODEL_AVANCADO=qwen3.7-max
LLM_TOOLS_MODEL=qwen3.7-plus
LLM_API_KEY=chave-do-model-studio
LLM_TIMEOUT=60
```

**A resposta continua mesmo com a janela fechada.** O turno do bot roda em segundo plano no servidor (`CHAT_WORKERS`, padrão 8 turnos ao mesmo tempo): a requisição do chat volta na hora e a tela acompanha pelo `/api/events`. Ao voltar para a janela, ela confere em `/api/chat/state` se o bot ainda trabalha. `CHAT_BACKGROUND=0` volta a responder dentro da requisição.

Use a chave da API do Model Studio por consumo e a URL da região ou do workspace
mostrada no console da Alibaba. O endpoint de Coding Plan tem outro escopo e a
documentação do Alibaba restringe seu uso em scripts automatizados e backends.
[Documentação do Coding Plan](https://www.alibabacloud.com/help/en/model-studio/coding-plan)

Para disponibilizar uma busca alternativa no Qwen, configure `DOT_WEB_SEARCH_URL` com
um endpoint público HTTPS compatível com o JSON do SearXNG, como
`https://busca.suaempresa.example/search`. O servidor de busca recebe a consulta e devolve os
trechos indexados e os links. O Qwen sintetiza esses resultados. A busca nativa tem prioridade
quando disponível. A instalação escolhe o servidor de busca.

Para gastar pouco: o servidor limita o tamanho de cada resposta, manda o contexto sem campos vazios e encurta o histórico (20 mensagens, 600 caracteres cada). O prompt de sistema é sempre o mesmo e vai primeiro, então o cache implícito do Model Studio cobra só uma fração dele nas chamadas seguintes.

### Bot esperto: agente, raciocínio, roteador e memória

- **Sandbox Python.** O agente executa Python, lê Excel e PDF com as bibliotecas incluídas
  e entrega arquivos no chat. Pode reutilizar anexos e resultados recentes da própria
  conversa. O processo WASI é novo a cada execução e recebe os arquivos em modo de leitura,
  sem rede, com limites de memória, tempo e tamanho. A imagem Docker inclui o runtime.
- **Pesquisa profunda.** Selecione essa opção na caixa de mensagem ou peça um relatório
  aprofundado. O agente faz até três buscas com recortes distintos, resume o que encontrou
  e entrega um Markdown com as fontes. A busca web do Qwen também pode procurar posts públicos
  indexados no X. [Busca web do Model Studio](https://www.alibabacloud.com/help/en/model-studio/web-search)
- **Imagem e vídeo.** Quando a pessoa pede a criação de mídia, a instalação com Model Studio
  usa Qwen Image para gerar uma imagem anexada à conversa e Wan para gerar um vídeo curto.
  O vídeo é entregue como link temporário. [Qwen Image](https://www.alibabacloud.com/help/en/model-studio/qwen-image-api) · [Wan](https://www.alibabacloud.com/help/en/model-studio/video-generation)
- **Function calling nativo.** No Model Studio (e em OpenAI/xAI), o modelo escolhe funções separadas para pesquisar, ler páginas, buscar imagens e calcular. Cada ferramenta MCP disponível tem uma função com seus próprios parâmetros. Só as ações que fazem sentido no momento são oferecidas (por exemplo, `forget` só quando há memória). Se o provedor recusar `tools` (HTTP 400), a chamada volta para o formato JSON. `LLM_NATIVE_TOOLS=1` liga em outros endpoints compatíveis e `LLM_NATIVE_TOOLS=0` desliga.
- **Loop de agente.** Numa mesma mensagem o bot encadeia até 12 etapas (20 em rotinas e tarefas delegadas): roda código, busca imagens, consulta uma ferramenta MCP de leitura, guarda na memória e só então responde. Cada etapa aparece no chat (o card com o código ou a galeria) e o que o bot está fazendo aparece ao vivo ao lado dos pontinhos ("Pensando…", "Rodando código…"). Na última etapa ele tem que responder. Uma escolha inválida do modelo volta para ele corrigir, até duas vezes, em vez de encerrar o pedido. Se uma rotina parar no meio, ela entrega o que já levantou, marcada como parcial.
- **Subagentes.** Para comparar itens ou cobrir vários assuntos, o bot divide a pesquisa em 2 ou 3 partes que rodam ao mesmo tempo, no chat, em rotinas e em tarefas delegadas. Cada subagente só pesquisa, lê páginas públicas e calcula, por isso não pede aprovação. Não envia, não grava, não usa o navegador e não chama outros subagentes. O gasto sai dos créditos do próprio bot. Ficam desligados no modo econômico, quando a pessoa pede para não usar a internet e na resposta que continua um pedido depois do navegador.
- **Navegação longa.** O navegador do bot trabalha em trechos de 15 passos e ganha outro trecho, até 45 passos, só se tiver chegado a páginas novas ou anotado dados novos. As anotações acompanham a tarefa e entram no resultado parcial. O teto de créditos por tarefa continua valendo.
- **Pensar e Buscar na web.** Os dois botões ficam na caixa de mensagem e valem para o próximo envio. Podem ser usados juntos. **Pensar** pede raciocínio ao Qwen no modelo do nível do bot. **Buscar na web** começa com uma consulta textual, usando as fontes para responder ou continuar a tarefa.
- **Roteador por mensagem.** Mensagens triviais usam o nível **Rápido**. `LLM_THINKING=manual`, padrão do Compose, habilita o botão **Pensar**. Com `auto`, pedidos difíceis e rotinas também pedem raciocínio automaticamente. `0` desliga o raciocínio no chat. Com `1`, o provedor decide por padrão e o botão continua pedindo raciocínio explicitamente. O nível do bot é o teto do roteador. A resposta com raciocínio no Qwen usa streaming.
- **Respostas maiores.** Até 4.000 caracteres por resposta (antes eram 1.200).
- **Próximos passos.** O bot pode terminar com até três sugestões curtas; elas aparecem como botões embaixo da última resposta e mandam o texto ao tocar.
- **Memória longa.** Quando você conta algo que vale para as próximas conversas ("lembra que a loja abre às 9h"), o bot guarda. No chat e nas rotinas, o bot consulta até 40 itens. Até oito vagas podem recuperar informações antigas por palavras em comum com o pedido, ignorando maiúsculas e acentos. As demais priorizam as informações mais recentes. **Perfil → O que os bots lembram** lista tudo e deixa apagar um item ou tudo; no chat, "esquece…" também funciona. Até 200 itens por pessoa; senhas, documentos e dados de cartão ou saúde nunca são guardados.
- **Rotina quieta.** Cada execução vê o que entregou na anterior; se não houver nada novo, o card da rotina registra um resumo e nenhuma mensagem nova te incomoda.

A busca textual `web_pesquisar` consulta fatos recentes e devolve fontes clicáveis.
Pedidos avulsos como “traz as notícias do dia” usam esse caminho direto no Qwen,
com as manchetes, o resumo e os links na própria resposta. Se a Responses API
não devolver fontes, o app tenta a busca textual de Chat Completions nos modelos
que a oferecem. Sem fontes confirmadas, o bot informa a limitação.
`web_ler_pagina` lê o endereço público enviado no chat. No Qwen, tenta o extrator
da Responses API com busca e raciocínio habilitados. A leitura direta do servidor é usada quando
o extrator não está disponível. No YouTube, o bot indica se recebeu legenda pública
ou apenas os metadados disponíveis. Páginas que exigem login devem ser abertas no
navegador com a participação da pessoa.

Nos agentes criados pelo usuário ou pela ZaiZai, o modo agente vem ligado por padrão.
Se a busca falhar ou a leitura direta for bloqueada e o pedido indicar um único link
público, o agente pode abrir esse endereço no navegador para leitura. O fallback
pede que a pessoa assuma o controle quando precisar clicar, navegar para outra
página ou fazer login. Vale a preferência de modo agente da conversa.

Também no Model Studio, os bots usam quatro **ferramentas embutidas do Qwen**, pela Responses API
(`/responses` no mesmo `LLM_BASE_URL`):

- **Pesquisa na internet** (`web_search`): notícias do dia, preços, cotações e fatos recentes. O
  bot resume o que achou e as fontes aparecem como links embaixo do card.
- **Code Interpreter** (`code_interpreter`): é usado nas instalações sem sandbox local. O bot
  escreve e roda Python para cálculos, análise de
  dados e perguntas sobre planilhas anexadas. A resposta mostra o código e a saída num bloco que
  abre e fecha.
- **Busca de imagens por texto** (`web_search_image`): "me mostra fotos de ipê amarelo" traz uma
  galeria com as imagens e o link de cada uma.
- **Busca reversa** (`image_search`): mande uma foto e pergunte de onde ela é; o bot mostra imagens
  parecidas e as páginas de origem.

A lista é automática e segue o modelo documentado pela Alibaba e o contexto do pedido. A busca
de imagens por texto aparece em pedidos visuais e a reversa exige uma foto anexada. Os bots
recebem as mesmas descrições e regras de uso, independentemente do perfil. O padrão é usar o
modelo do nível do bot. Defina `LLM_TOOLS_MODEL` para usar um modelo compatível nas chamadas da
Responses API, mesmo se o modelo da conversa for outro. `LLM_BUILTIN_TOOLS=0` desliga as ferramentas
da Responses API, inclusive o extrator. `LLM_WEB_SEARCH=0` desliga o caminho de Chat Completions.
Servidores MCP continuam usando as integrações e as aprovações do ZaiZai. A busca em bases de
conhecimento hospedadas pela Alibaba requer uma base autorizada com ID próprio.
[Catálogo do Model Studio](https://www.alibabacloud.com/help/en/model-studio/tool-calls/) ·
[Modelos da Responses API](https://www.alibabacloud.com/help/en/model-studio/qwen-api-via-openai-responses)

A galeria carrega as imagens direto dos sites de origem. Por isso o Content-Security-Policy do
`frontend/nginx.conf` libera imagens `https:`.

**Máquina de desenvolvimento padrão.** Com a IA do servidor configurada, todo bot já tem uma máquina: a pasta de trabalho da empresa (um git local, sem GitHub), onde o agente padrão cria e altera arquivos com a mesma chave do servidor (`LLM_MODEL_CODE`, padrão `qwen3-coder-plus` no Alibaba). O padrão é o **OpenCode**; o operador troca com `WORKSTATION_DEFAULT_AGENT=qwen` no ambiente, e cada bot pode escolher o seu nas configurações. Para programar num repositório do GitHub, configure a máquina do bot. Em produção, troque `WORKSTATION_TOKEN` por um segredo longo.

**Padrões da plataforma.** Em **Plataforma → Configurações**, o super admin define sem redeploy: agente padrão dos bots e os modelos padrão de chat (rápido/equilibrado/avançado), codificação (provedor servidor ou OpenCode + modelo), voz, imagem e vídeo. A lista vem das APIs configuradas no servidor (LLM `/models` e inferência OpenCode, quando há chave) mais sugestões fixas. O que está definido ali vence o ambiente; vazio volta ao env (`LLM_MODEL*`, `VOICE_MODEL`, `IMAGE_MODEL`, `VIDEO_MODEL`, `WORKSTATION_MODEL*`). Chaves continuam só no ambiente/secrets — o painel guarda apenas IDs de modelo. Modelos definidos aqui valem para a IA do servidor; quem configurou chave própria em Integrações continua com os modelos da sua integração. A mesma tela controla ainda, com a mesma precedência painel > ambiente: pedido de acesso pelo site, cadastro automático por e-mail, provedor/remetente/URL pública de e-mail, voz ligada e limites (mensagem, ligação), máquina de desenvolvimento ligada e seu timeout, timeout da IA do servidor e custo por crédito — tudo auditado no registro da Plataforma.

Use o endereço da região em que a chave foi criada: `dashscope-intl` (Singapura), `dashscope-us` (Virgínia) ou `dashscope` (Pequim). Com a região errada, o provedor responde HTTP 401. Os modelos citados leem só texto: para anexos com imagem, aponte um nível para um modelo com visão, como `qwen-vl-plus`.

Use a URL base, incluindo o prefixo de API exigido pelo provedor. A API acrescenta `/chat/completions` e usa autenticação Bearer quando há chave. Deixe `LLM_API_KEY` vazia para um endpoint local que dispense autenticação. O endpoint precisa responder com JSON em `choices[0].message.content`. O conteúdo deve ser uma string com uma ação JSON aceita pelo adapter. Formatos diferentes, inclusive a API Responses, precisam de um adapter próprio que implemente `LLMProvider`.

#### Avaliar os bots

Em `backend`, instale `requirements-dev.txt` e rode
`python -m evals.run --suite main --model qwen3.7-plus`. Os 40 casos principais
passam pelo loop real de chat com histórico e anexos sintéticos. O executor
simula banco, memória, navegador e MCP. Compras, publicações e envios só
podem aparecer como propostas de aprovação.

Para ter uma linha de base de produção, configure `LLM_PROVIDER`, `LLM_BASE_URL`,
`LLM_API_KEY` e `LLM_EVAL_MODEL` no ambiente e acrescente `--require-live`.
Sem credencial, o modo demonstração valida o executor e os critérios verificáveis
por regra. Casos que passam nas regras mas ainda precisam de avaliação semântica
aparecem como **sem juiz**.

Cada execução grava `backend/evals/out/<data>/report.md` e um JSON por caso.
Confira as decisões, as ferramentas, os cartões e os arquivos nas transcrições.
O relatório compara rodadas com os mesmos casos, modo e juiz e separa o consumo do
agente das chamadas do juiz. Reserve `--suite holdout` para a validação final,
depois de ajustar o agente com o conjunto principal.

O plano das próximas etapas está em [Evolução dos bots do ZaiZai](docs/plano-bots.md).

### Níveis de modelo e créditos

Cada bot tem um nível: **Rápido**, **Equilibrado** (padrão) ou **Avançado**. A pessoa escolhe o nível nas configurações do bot e o servidor decide o modelo:

```dotenv
LLM_MODEL=modelo-equilibrado          # nível Equilibrado (e a ZaiZai)
LLM_MODEL_RAPIDO=modelo-barato        # vazio = usa LLM_MODEL
LLM_MODEL_AVANCADO=modelo-mais-forte  # vazio = usa LLM_MODEL
```

Quem usa a própria chave escolhe os modelos de cada nível em **Integrações**. O modo agente usa no mínimo o Equilibrado.

Cada resposta desconta créditos da franquia mensal da empresa (`companies.monthly_credits`). 1 crédito vale `CREDIT_UNIT_USD` (padrão US$ 0,003) de custo de IA, calculado pelos tokens no preço do nível. Tokens lidos do cache custam 10% e tokens gravados no cache custam 125%. Ajuste o preço de cada nível quando trocar o modelo, em US$ por milhão de tokens (`entrada/saída`):

```dotenv
CREDIT_PRICE_RAPIDO=0.5/3
CREDIT_PRICE_EQUILIBRADO=2/10
CREDIT_PRICE_AVANCADO=5/30
```

Limites, ajustáveis por um admin em **Uso e limites**:
- **Dia da empresa:** 10% do mês.
- **Semana:** 35% do mês, renova na segunda-feira.
- **Por pessoa no dia:** 2,5 vezes a parte justa.
- **Por tarefa do modo agente:** 150 créditos.
- **Tarefas do agente por dia:** 40.

Ao atingir um limite, o gasto sai dos **créditos extras** (pacotes pré-pagos que valem 90 dias). Sem pacote, os bots caem para o **modo econômico**: nível Rápido, fora da franquia, com um teto diário por pessoa. Só depois disso a IA para até o limite renovar. Quem usa a própria chave não gasta créditos; o extrato registra o gasto só para consulta.

Na demonstração, o pacote comprado entra pago na hora. Em produção ele fica pendente até o gateway de pagamento (Pix, cartão) confirmar o pagamento:

```sh
curl -X POST "$DOT_PUBLIC_URL/api/billing/packs/<id-do-pacote>/paid" -H "X-Billing-Token: $BILLING_WEBHOOK_TOKEN"
```

Os preços dos pacotes ficam em `PACKS`, em `backend/app/credits.py`.

### Voz

Com `VOICE_ENABLED=1`, o chat ganha um microfone no lugar do botão de enviar enquanto o campo está vazio:

- **No celular:** segure para gravar e solte para enviar; deslize para o lado para cancelar.
- **No computador (ou num toque rápido):** clique para começar e use os botões de cancelar e enviar.
- **Durante a gravação:** aparecem o tempo e o nível do som, e ela para sozinha em `VOICE_MAX_SECONDS`.
- **Na conversa:** o áudio vira texto ("Transcrevendo…") e entra como uma mensagem normal, com um 🎤 discreto.

Como funciona:

- O navegador grava em PCM16 mono 16 kHz com um AudioWorklet (`frontend/public/voice-recorder.js`) e manda o áudio para `POST /api/voice/transcribe`.
- A API abre uma sessão no modelo realtime do Alibaba (`VOICE_MODEL`, por WebSocket, com a `LLM_API_KEY`), só para transcrever, e devolve o texto.
- **A chave nunca vai para o navegador**, e o áudio não é guardado.
- Nomes que a IA costuma errar ("Jajá" → ZaiZai, nomes dos bots) são corrigidos na transcrição.
- O uso entra em **Uso e limites** como `alibaba_realtime` e os créditos são cobrados com o tipo `voice`.
- Sem `allow_external_ai` na empresa, a voz fica indisponível.

**Ligação:** o botão de telefone no topo da conversa (ZaiZai ou qualquer bot) abre a tela de ligação, com estado (ouvindo, pensando, falando), tempo, mudo e encerrar.

- O navegador abre `WS /api/voice/call` (com cookie de sessão e checagem de origem, como a tela do navegador do bot), manda o microfone em PCM16 16 kHz e toca a voz do bot em PCM16 24 kHz pelo Web Audio.
- A API faz a ponte com o realtime usando detecção de turno do servidor (`server_vad`).
- Se a pessoa fala por cima do bot, o áudio que está tocando para na hora (barge-in).
- O bot recebe as próprias instruções e um resumo da conversa recente.
- No fim, as falas das duas partes entram no chat como mensagens, com uma linha "Ligação encerrada · m:ss".
- Limites: uma ligação por pessoa e `VOICE_CALL_MAX_MINUTES`. O uso e os créditos entram como `voice`.
- **Voz e jeito de falar:** cada bot tem a seção **Voz nas ligações** nas configurações, e o botão **Voz** na ligação faz o mesmo (inclusive para a ZaiZai). Dá para escolher a voz e o jeito de falar (Natural, Profissional, Calma, Animada); ao escolher, toca uma amostra na hora, e o ▶ toca de novo. Amostras já ouvidas ficam guardadas na aba e não gastam créditos de novo. A escolha fica salva por pessoa, separada para a ZaiZai e para cada bot, e ao aplicar a ligação reconecta. O padrão é Natural, com voz adulta e sem tom de personagem. Se o modelo recusar a voz escolhida, a ligação segue com a voz padrão e avisa na tela.
- **Leitura durante a ligação.** Nos modelos Qwen Omni Realtime que oferecem function calling, o bot pode ler até três páginas públicas na ligação e resumir o resultado em voz alta. Para ações como delegar ou criar tarefas, use o chat. [Qwen Omni Realtime](https://www.alibabacloud.com/help/en/model-studio/realtime)

| Variável | Padrão | O que faz |
| --- | --- | --- |
| `VOICE_ENABLED` | `0` | Liga a voz. |
| `VOICE_REALTIME_URL` | derivado do `LLM_BASE_URL` | Endereço `wss://…/api-ws/v1/realtime`. Vazio: usa o host do `LLM_BASE_URL` quando é Alibaba. |
| `VOICE_MODEL` | `qwen-audio-3.0-realtime-plus` | Modelo realtime. |
| `VOICE_MAX_SECONDS` | `120` | Duração máxima de uma mensagem de voz. |
| `VOICE_CALL_MAX_MINUTES` | `15` | Duração máxima de uma ligação. |
| `VOICE_VOICES` | Ethan, Cherry, Serena, Chelsie | Vozes da ligação, `Id:Rótulo,Id:Rótulo`. A voz padrão do modelo sempre aparece. |

No Coolify, defina `VOICE_ENABLED=1` e use a `LLM_BASE_URL` e a `LLM_API_KEY` do Model Studio com acesso à API de voz em tempo real. O nginx do `web` já aceita o upload de áudio em `/api/voice/transcribe` e o WebSocket da ligação em `/api/voice/call`.

Os testes (`backend/tests/test_voice.py`) usam um servidor realtime falso local (`tests/voice_fake.py`); nunca chamam o Alibaba.

### Vigias: o bot fica de olho e te chama quando é urgente

Peça para um bot "ficar de olho" em algo, por exemplo: *"Fica de olho nos leads do CRM e me chama se aparecer pedido de demonstração."* O bot mostra um card com o que vai vigiar, o que conta como urgente e a frequência, e o vigia só começa depois de **Ligar vigia**. A partir daí:

- o worker lê a fonte o tempo todo, mesmo com o app fechado;
- cada coisa nova passa por uma triagem curta no nível Rápido (gasta poucos créditos; o extrato mostra como `watch`);
- se for urgente, o bot posta um alerta no chat com o que aconteceu, por que importa e um rascunho de resposta, e manda um push de alerta para o celular;
- o que não é urgente entra no resumo do dia, às 18h;
- **Não era urgente** ensina o vigia a não chamar de novo para coisas parecidas.

O bot nunca responde nem envia nada sozinho. Quando você pede algo que ele ainda não consegue ler (e-mail, WhatsApp, Instagram, agenda), ele diz isso em vez de prometer.

A página **Vigias** lista os alertas abertos e os vigias, onde dá para criar um vigia direto (**Novo vigia**), pausar, mudar a frequência e o critério de urgência, testar o alerta e apagar. Notícias, preços e sites não são fontes de vigia: um pedido como *"fica de olho nas notícias do Banco Central"* vira uma proposta de rotina.

Fontes de hoje: `leads` (formulários x CRM), `campaign` (disparos que falharam) e `inbox`, um endereço de entrada para qualquer sistema mandar avisos. Gere a chave em Vigias e envie:

```sh
curl -X POST "$DOT_PUBLIC_URL/api/hooks/watches/<id-do-vigia>/events" \
  -H "X-Watch-Key: <chave>" -H "Content-Type: application/json" \
  -d '{"id":"pedido-123","from":"Loja","subject":"Pedido parado","text":"O pedido 123 está parado."}'
```

`id` é opcional e evita duplicados. O limite é de 120 avisos por hora por vigia. Uma integração nova (o e-mail nativo, por exemplo) entra como uma função em `SOURCES`, em `backend/app/watch.py`, ou entregando os eventos nesse mesmo endereço.

### Rotinas do bot: trabalho que se repete sozinho

Peça para um bot algo que se repete, por exemplo: *"Me manda as principais notícias de IA todo dia às 8h."* O bot mostra um card com o que vai fazer e quando, e a rotina só é criada depois de **Criar rotina**. Na hora marcada, mesmo com o app fechado, o worker põe o trabalho na fila do bot; ele pesquisa na internet (ou usa o navegador, se precisar entrar num site) e manda o resultado na conversa dele, com aviso no celular.

A tela **Tarefas** lista as rotinas de todos os bots e tem **Nova rotina** para criar sem passar pelo chat (bot, o que fazer, frequência e horário). Cada rotina tem **Rodar agora**, **Pausar** e apagar. Rotinas diárias seguem o relógio local (`CREDIT_TIMEZONE`, padrão `America/Sao_Paulo`). O intervalo mínimo é 15 minutos, cada bot tem até 10 rotinas ativas e uma execução que ainda não terminou não é repetida. Cada execução gasta créditos como uma resposta do bot.

### Arquivos de escritório: ler, editar e gerar

No chat dá para anexar PDF, Word (`.docx`), Excel (`.xlsx`), PowerPoint (`.pptx`), LibreOffice
(`.odt`, `.ods`, `.odp`), CSV e arquivos de texto, até 10 MB. O texto entra no contexto do bot:
documentos como markdown, planilhas como CSV com uma seção por aba e apresentações com uma seção
por slide. Formatos antigos (`.doc`, `.xls`, `.ppt`) são recusados com o pedido de salvar no
formato novo.

Peça para o bot gerar ou editar um arquivo ("monta uma planilha com esses clientes", "converte em
PDF") e ele entrega um `.docx`, `.xlsx`, `.csv`, `.pdf`, `.pptx`, `.md` ou `.txt` no chat, pronto
para baixar. O bot também vê os três últimos arquivos da conversa, inclusive os que ele mesmo gerou,
então dá para pedir ajustes sem anexar de novo. Editar quer dizer entregar uma versão nova: o
arquivo original não muda. O conteúdo é escrito numa segunda chamada à IA, com até 8 mil tokens de
resposta e 3 minutos de prazo. Fórmulas do Excel que chamam programas externos e textos de CSV que
começam com `=`, `+`, `-` ou `@` entram como texto, para não virar fórmula ao abrir o arquivo.

### Plataforma (super admin)

Quem administra o ZaiZai vê a página **Plataforma** no menu, com estas abas:

- **Visão geral:** empresas, pessoas ativas (dia, semana e mês), mensagens, chamadas de IA com taxa de erro e latência, créditos, receita e cadastros pendentes; gráficos dos últimos 30 dias (com tabela), empresas que mais usam, modelos de IA, por onde as pessoas conhecem o ZaiZai e a saúde do sistema (navegador dos bots, fila de tarefas, rotinas e provedores de IA).
- **Cadastros:** pedidos de acesso do site para aprovar ou recusar.
- **Empresas:** filtro, nova empresa com convite de admin, franquia mensal, créditos de cortesia (valem 90 dias e não contam como receita), suspensão e a **ficha** de cada empresa: consumo do mês e dos últimos 6 meses, por bot, por pessoa e por nível; pessoas com última atividade, convites, bots, pacotes, anotações internas e histórico. Na ficha também dá para convidar alguém, desconectar todo mundo e abrir os erros da empresa.
- **Usuários:** busca, última atividade, papel, super admin, desativar, desconectar e **Entrar como**.
- **Erros:** erros de IA agrupados por empresa, modelo e motivo, falhas inesperadas da API e do worker (com o detalhe técnico) e rotinas que falharam, por período e por empresa.
- **Avisos:** faixa no topo do app para todo mundo ou uma empresa, informativa ou de alerta, com prazo.
- **Registro:** tudo que foi feito na Plataforma, com busca e filtro por tipo.

Empresas, usuários, cadastros, registro e erros de IA podem ser exportados em CSV.

**Entrar como** abre o ZaiZai como a pessoa, por até 1 hora, para dar suporte. Uma faixa roxa avisa o tempo todo e o botão **Voltar para minha conta** devolve a sua sessão. Não funciona com outros super admins nem com contas desativadas ou suspensas, e cada entrada fica no registro.

Na demonstração, `ana@demo.local` já é super admin. Em produção, ponha os e-mails em `DOT_PLATFORM_ADMINS` (separados por vírgula) e reinicie a API, ou rode:

```sh
docker compose exec api python -m app.platform promote voce@empresa.com
docker compose exec api python -m app.platform demote voce@empresa.com
```

A pessoa precisa ter conta antes. Ninguém consegue suspender a própria empresa, se desativar ou tirar o próprio acesso de super admin, e toda empresa fica com pelo menos um admin.

### Máquina de desenvolvimento (ZaiBot dev)

Um bot pode ter um computador de desenvolvimento: um ambiente Linux com git, Node 22,
Python 3, ripgrep e os agentes [OpenCode](https://opencode.ai/docs),
[Claude Code](https://docs.anthropic.com/en/docs/claude-code),
[Codex](https://github.com/openai/codex) e [Qwen Code](https://github.com/QwenLM/qwen-code)
(versões pinadas no `workstation/Dockerfile`). OpenCode e Qwen Code falam com a API
compatível com OpenAI do servidor (Alibaba por padrão): a config gerada por bot usa a
chave só por variável de ambiente e nega `git push` — quem sobe código é o manager,
depois da aprovação. O serviço `workstation` sobe junto com o resto
(`docker compose up --build -d`). Para desligar, deixe `WORKSTATION_URL=` vazio.

Defina também `WORKSTATION_TOKEN` com um valor aleatório. Nas configurações do bot,
em **Máquina de desenvolvimento**, preencha:

- o repositório (`dono/nome`);
- a branch base (por exemplo `main` ou `dev`);
- o agente;
- um token *fine-grained* do GitHub, só desse repositório, com Contents de leitura e
  escrita;
- a chave da Anthropic (Claude Code) ou da OpenAI (Codex). Sem essa chave, a máquina
  usa a de **Integrações** quando o provedor bate.

No chat, peça algo como "implementa um rodapé com o telefone da loja". O bot:

1. Busca o repositório e cria uma branch `zaizai/…` a partir da branch base.
2. Roda o agente de código, que pode instalar dependências e rodar testes leves.
   O cartão mostra o andamento ao vivo.
3. Faz um commit na máquina e mostra os arquivos alterados e o resumo do agente.
   Ele avisa quando a mudança mexe em `.github/workflows`.
4. Pergunta antes de subir: **Subir para dev**, **Só enviar a branch** (para você
   abrir um PR) ou **Manter na máquina**. Nada vai para o GitHub sem esse OK.
   Se a branch base andou, o envio é recusado e o bot avisa.

Persistência e isolamento:

- Cada bot tem a pasta `/work/<id do bot>` no volume `workstations`, com um usuário
  Linux só dele (`0700`). Os arquivos sobrevivem a reinícios e atualizações. Sobras de
  uma tarefa anterior vão para um `git stash`, nunca são apagadas.
- Um bot não lê a pasta de outro bot.
- O agente roda sem privilégios (`setpriv --no-new-privs`), com limites de processos
  e de tamanho de arquivo.
- A internet do agente sai só pelo proxy HTTPS do navegador: endereços públicos na
  porta 443, sem acesso à rede interna (banco, API).
- O token do GitHub nunca chega ao agente. Clone, fetch e push com token rodam num
  espelho bare do gerenciador, que o bot só lê. Para subir, o gerenciador lê a branch
  do bot rodando o `git-upload-pack` com o usuário do bot. Hooks e config que o agente
  plantar no repositório nunca rodam como root nem perto do token.
- A chave da IA fica no ambiente do agente, porque o CLI precisa dela. Use uma chave
  com limite de gasto.
- Excluir o bot apaga a máquina e impede que ela volte. **Apagar máquina** apaga os
  arquivos e as chaves; o que já está no GitHub fica.
- Limites: `WORKSTATION_MAX_JOBS` (tarefas simultâneas, padrão 2),
  `WORKSTATION_JOB_TIMEOUT` (padrão 30 min), `WORKSTATION_MAX_MB` (disco por bot,
  padrão 4 GB) e `WORKSTATION_MEMORY` (padrão 4 GB).
- Testes: `cd workstation && sudo python -m pytest tests`. Eles precisam de root para
  trocar de usuário.

### Pedir acesso no chat

Quando um pedido depende de algo que o bot ainda não tem, ele mostra um cartão na conversa e
continua sozinho depois do toque, sem a pessoa repetir o pedido (`app/access.py`):

- **Serviço que falta.** Gmail, Agenda, Drive e os outros do Google, ou um servidor MCP já
  cadastrado. Se a conta já está conectada, um toque libera só aquele bot. Se não está, o toque
  abre o login do Google e a volta cai na conversa, com a tarefa andando. Reconectar a mesma
  conta mantém os acessos que os outros bots já tinham; trocar de conta tira todos.
- **Navegador parado.** Antes de escrever, enviar ou publicar, o bot pergunta **Permitir nesta
  tarefa**, **Sempre permitir** ou **Parar**. No login de um site, o botão é **Já entrei,
  continuar**. A navegação volta da mesma página, com o que já leu e os créditos já gastos.
- **Pagar e apagar.** Nenhuma permissão cobre essas ações: cada uma pede a própria confirmação.
  **Sempre permitir** muda o bot para o nível **Faz e me avisa**.

Cada bot tem um nível de autonomia, em Configurações do bot → Permissões (`app/autonomy.py`):

| Nível | Enviar e alterar | Publicar código | Aviso |
|---|---|---|---|
| **Pergunta antes** (padrão) | pergunta | pergunta | — |
| **Faz e me avisa** | sozinho | pergunta | conta no chat o que fez |
| **Faz tudo** | sozinho | sozinho | só o cartão de cada ferramenta |

Em todos, pagar, apagar e mexer em arquivos ou programas do computador da pessoa pedem confirmação.

Quando um site recusa o navegador da nuvem ("Access Denied", comum em portais com proteção contra
robôs), o bot para e indica o app do computador, que usa o navegador da própria pessoa
(`app/site_blocks.py`). O ZaiZai não disfarça o navegador para passar pela proteção.

O bot só pede. Quem libera é a pessoa dona da conversa, e cada liberação fica na auditoria do
workspace. Rotinas e tarefas em segundo plano ainda não usam estes cartões.

### Catálogo de ferramentas

Em **Integrações → Ferramentas**, a pessoa conecta 26 serviços além do Google, como Notion, Linear, Jira,
Todoist, Canva, Stripe e Mercado Pago. O login usa o MCP oficial de cada serviço com OAuth 2.1 e PKCE: o ZaiZai
se registra sozinho, guarda o token criptografado e o renova. Depois, a pessoa escolhe os bots.

- **GitHub** usa um token de acesso colado na tela.
- **Slack, HubSpot, Asana e Zoom** exigem um aplicativo cadastrado antes. Crie o aplicativo no painel do serviço, com
  o retorno `https://SEU-DOMINIO/api/plugins/apps/callback`, e preencha `MCP_OAUTH_<SERVIÇO>_CLIENT_ID` e
  `MCP_OAUTH_<SERVIÇO>_CLIENT_SECRET`.
- Em **Mercado Pago, Stripe, PayPal e Supabase**, alterar algo sempre pede aprovação, em qualquer nível de autonomia.

Os serviços ficam em `backend/app/mcp_catalog.py`.

### Ferramentas MCP

Em **Integrações → Avançado**, conecte servidores
[MCP](https://modelcontextprotocol.io) com transporte Streamable HTTP. Informe o
nome, a URL e, se o servidor pedir, um token. O token fica cifrado com a chave de
`integration-secrets` e nunca volta para o navegador. Ao salvar, o ZaiZai lê as
ferramentas do servidor (`tools/list`). Use o botão de atualizar quando o
servidor mudar.

Nas configurações de cada bot, em **Ferramentas MCP**, escolha os servidores que
ele pode usar. No chat, peça pelo que precisa (no modo mock, cite o nome da
ferramenta, por exemplo `buscar_pedido pedido: 42`):

- Ferramentas marcadas como só leitura pelo servidor (`readOnlyHint`) rodam na
  hora. O cartão mostra os argumentos e o resultado, e o bot responde com os
  dados.
- As demais aparecem num cartão **Aprovar e rodar**. Nada é chamado antes do seu
  OK. Depois de aprovada, a chamada roda no `agent-worker` e o bot conta o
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

### Navegador: copiloto e envio

No navegador do bot, **Como respondo?** lê a conversa aberta e sugere uma resposta
para você conferir e enviar. Ative **Modo agente** para o bot consultar páginas HTTPS
públicas. Para digitar, enviar ou usar um botão de formulário, abra o navegador e assuma
o controle. A fila de navegação fica no PostgreSQL. Se o worker reiniciar durante uma
navegação, o cartão marca a interrupção e você pode criar outra tarefa. O navegador de um
bot fecha depois de 2 minutos sem uso (`BROWSER_IDLE_SECONDS`), a menos que alguém
esteja olhando ou o agente esteja trabalhando. Fechar por inatividade só libera memória e
CPU: o Chromium grava o perfil ao fechar, e cookies, logins e abas salvas voltam quando o
bot abre o navegador de novo. A máquina de desenvolvimento também não fica ligada à toa:
processos só rodam durante uma tarefa, e os arquivos ficam no volume.

#### Conferência periódica do computador do bot

O navegador do bot não fica ligado o tempo todo. Em **Configurações do bot → Conferir
sozinho**, escolha o que o bot confere e de quanto em quanto tempo (até 5 itens por bot,
mínimo de 5 minutos):

- **um app do computador**: WhatsApp, Instagram, LinkedIn, X, Facebook, TikTok ou Gmail;
- **qualquer site** público com HTTPS (a página de pedidos da loja, um painel, uma lista).

A cada intervalo o worker:

1. liga o navegador do bot (`POST /sessions/{bot_id}/check` no serviço de navegador, com
   `{"app": "gmail"}` ou `{"url": "https://..."}`). Se o perfil nem tem o cookie de login
   do app, ele nem liga o navegador;
2. confere **sem IA**:
   - num app, o número de não lidas vem do título da aba ("(3) WhatsApp", "Caixa de
     entrada (12)"). No WhatsApp também vem a lista de conversas não lidas;
   - num site, as linhas de texto da página são comparadas com as da conferência anterior.
     A primeira conferência só registra como a página está.

   Nenhuma conversa é aberta, então tudo continua não lido para você;
3. se nada mudou, não faz mais nada. Se chegou coisa nova, faz uma triagem curta no nível
   Rápido e, se for urgente, escreve o porquê e, nos apps, um rascunho de resposta no nível
   do bot. Os tokens ficam em `llm_usage` e os créditos aparecem no extrato como vigia.
   Depois avisa no chat, o que também manda push. O bot nunca responde nem envia nada;
4. desliga o navegador se ele não estava aberto antes. O perfil fica no volume, então os
   logins continuam lá.

O navegador de um bot confere um item por vez. Se o app pedir login, o bot avisa uma vez no
chat e a rotina mostra o erro até você entrar de novo pelo navegador do bot. Se alguém
estiver usando o navegador, ou se o limite de navegadores abertos for atingido, a
conferência é refeita em 2 minutos. A chamada ao navegador roda fora de transação, com até
`WORKER_COMPUTER_CHECKS` conferências em paralelo (padrão 2), para não atrasar push e
tarefas. O tempo para o app carregar é `BROWSER_CHECK_TIMEOUT` (padrão 45 s). O worker
fica também na rede `browser`.

#### Navegador de cada agente

- O navegador inicia quando o agente precisa abrir uma página ou quando você abre
  a tela pelo ícone de globo no chat. O ponto verde indica
  que a sessão está aberta. As rotinas existentes aparecem em **Tarefas**.
- Cada bot tem um perfil Chromium próprio no volume `browser-profiles`, numa pasta
  com o ID do bot. Cookies e logins sobrevivem a reinícios e atualizações. Os
  scripts de atualização conferem o volume antes de subir a nova versão e fazem
  backup dele.
- Ao parar, o serviço tem 30 segundos (`stop_grace_period`) para fechar cada
  navegador e gravar o perfil.
- Se o contêiner cair sem fechar o Chromium, as travas antigas (`Singleton*`) são
  removidas antes de reabrir. Sem isso, o perfil não abria e parecia que os
  logins tinham sumido.
- Downloads ficam desligados. Antes, iam para uma pasta temporária que sumia
  quando o navegador fechava. Para entregar arquivos, use os anexos do chat, que
  ficam no banco, separados por empresa e usuário.
- A API só fala com o navegador de um bot depois de conferir a empresa e o dono.
  O serviço de navegador só aceita IDs no formato UUID, nunca caminhos, e só abre
  endereços web públicos. `file://`, `chrome://` e a rede interna ficam
  bloqueados.
- Ao excluir um bot, o perfil é retirado do lugar de uma vez e então apagado. O
  bot fica marcado como encerrado, então o perfil nunca é recriado. Se a exclusão
  for interrompida no meio, o que sobrou é limpo quando o serviço reinicia.
- Testes: `cd browser && python -m pytest tests`.

Com as mesmas variáveis disponíveis no terminal, verifique o formato do endpoint em uma requisição independente:

```sh
curl --fail-with-body --max-time 15 "${LLM_BASE_URL%/}/chat/completions" \
  -H "Authorization: Bearer ${LLM_API_KEY}" \
  -H "Content-Type: application/json" \
  --data-binary "$(python3 -c 'import json, os; print(json.dumps({
      "model": os.environ["LLM_MODEL"],
      "messages": [{"role": "user", "content": "Responda somente com um objeto JSON cuja chave action seja check_missing_leads."}]
  }))')"
```

O resultado esperado tem o formato `{"choices":[{"message":{"content":"{\"action\":\"check_missing_leads\"}"}}]}`. Para aplicar a configuração e testar no chat:

```sh
docker compose up -d --force-recreate api web
```

A chave fica no servidor. O provedor recebe a mensagem, o histórico recente e os resultados sintéticos da conversa. O backend valida as decisões em uma lista fechada. Para obter dados, o servidor roda a consulta predefinida e renderiza o resultado. O modelo só pode propor agendamentos, e a tarefa é criada depois da confirmação de uma proposta pertencente ao usuário autenticado. Erros de conexão, formato e HTTP aparecem no chat e preservam o provedor configurado.

## Testes

```sh
docker compose --profile test run --build --rm test
```

A suíte usa um esquema PostgreSQL temporário por teste e o remove ao final. Cobre o mock e o contrato HTTP, os dados fictícios, a confirmação obrigatória, a retomada do histórico, a execução com um processo worker após fechar o cliente, o reprocessamento sem duplicata, o caso sem pendências, o cancelamento, a falha visível e o isolamento entre usuários da mesma empresa e de empresas distintas. Para evitar esperar dois minutos no teste automatizado, o cenário ajusta o horário da tarefa diretamente no esquema temporário.

Para desenvolvimento sem Compose, a partir de `backend/`, instale `requirements-dev.txt`, aponte `DATABASE_URL` para um PostgreSQL local 16 e configure `DEMO_PASSWORD`. Rode `python -m app.bootstrap`, `uvicorn app.api:app` e, em outro processo, `python -m app.worker`. Em `frontend/`, com Node 22.13+, rode `npm ci` e `npm run dev`. O Vite encaminha `/api` para a API local. Para validar sem Compose:

```sh
# Em backend/, com TEST_DATABASE_URL apontando para um PostgreSQL de teste
ruff check .
mypy .
pytest -q

# Em frontend/
npm run typecheck
npm run lint
npm run build
```

## App desktop (Windows/Linux)

Uma navegação já iniciada mantém seu destino original (nuvem ou computador) até encerrar. Desligar a permissão bloqueia novas ações no PC, sem desviar a limpeza da execução para outro navegador.
Essa rota fica em `browser_run_routes`, compartilhada pela API e pelos workers, para que a transmissão e **Assumir controle** mostrem a mesma execução.

O cliente Electron mora no repositório separado [`JohnPonciano/zaizai-desktop`](https://github.com/JohnPonciano/zaizai-desktop); este servidor guarda o pareamento de computadores (`desktop.py`, migrações 064–066), o login por código no navegador, a sessão web da janela do app e as ferramentas do computador (`fs_*`, `shell_exec`, clipboard, abrir programas) com aprovação para escrita/terminal. A página de download em **Integrações → App desktop** lê a versão mais recente das releases daquele repositório (cache de 10 min).

Variáveis úteis no Coolify:

- `DESKTOP_DOWNLOAD_URL`: URL direta de um instalador `.exe` (espelho) para o botão de Windows, quando não se quer depender do GitHub.
- `DESKTOP_MIN_VERSION` (ex.: `0.2.0`): apps abaixo dessa versão são recusados na conexão do computador, com pedido de atualização na tela.
- `DESKTOP_API_URL` (padrão `http://api:8000`): ponte interna usada pelos workers para consultar conexão/capacidades e executar comandos no desktop. Os endpoints internos exigem `BROWSER_TOKEN`; o último heartbeat não substitui a conexão real nem permite usar uma máquina pausada.

Cada bot também pode ter **sistemas conectados** (nome + endereço, ex.: a intranet da clínica): a pessoa cadastra em Configurações do bot, loga uma vez no navegador local do PC (a sessão fica só lá) e o bot passa a enxergar a lista no contexto. Endereços privados e da rede local só são alcançados pelo app desktop — o navegador em nuvem continua bloqueando IP privado e nome interno (SSRF). Permissão de uso do computador é por bot (`computer_enabled`, nas Ações externas) e toda ação no PC fica no registro de atividade (30 dias, sem conteúdo). Cartões de aprovação e conclusões de rotina/tarefa avisam o app desktop (notificação nativa, sem duplicar quando a janela está em foco), e um computador **pausado** pela pessoa sai do roteamento — os bots voltam para a nuvem até ela retomar.

## PWA e notificações push

Abra o Dot pela URL HTTPS do servidor. No Android e no desktop, use **Instalar** no menu do navegador. No iPhone e no iPad (iOS/iPadOS 16.4 ou mais recente), use **Compartilhar → Adicionar à Tela de Início** no Safari e abra o app pelo ícone. A tela de indisponibilidade funciona offline. As conversas e tarefas precisam de conexão.

Para habilitar Web Push em uma instalação Docker, gere uma chave VAPID:

```sh
docker compose run --build --rm --no-deps api python -m app.push
```

Copie a linha gerada para o `.env` e configure `DOT_PUSH_VAPID_SUBJECT` com um endereço de contato, como `mailto:admin@empresa.example`. Mantenha a chave privada fora do Git e preserve-a entre atualizações. Em seguida, rode `docker compose up --build -d` para aplicar a migração e atualizar a API, o worker e o frontend. Em produção, use HTTPS e `COOKIE_SECURE=1`. A instalação local em `http://127.0.0.1:8077` atende ao requisito de contexto seguro para testes em navegadores compatíveis.

Dentro do Dot, abra **Notificações → Ativar neste dispositivo** e aceite a permissão do navegador. O worker envia avisos quando um bot responde ou uma checagem agendada encontra pendências. Ao tocar, o Dot abre a conversa ou a tela de notificações. A mensagem na tela de bloqueio é genérica. A opção **Desativar neste dispositivo** e a ação **Sair** removem a inscrição do dispositivo.
