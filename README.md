# Zaizai · Sua IA principal

MVP local com um chat privado, uma ferramenta somente leitura que compara formulários com o CRM sintético e checagens agendadas que rodam em um worker separado. O chat, as propostas, os resultados, as tarefas e os avisos ficam no PostgreSQL.

Crie Zaibots com nome, foco e instruções e reúna até quatro deles na mesma conversa. Cada Zaibot pode se apoiar nas respostas dos anteriores na rodada.

## Conversa livre

Com um provedor real ativo (Integrações ou padrão do servidor), o Zaizai e os Zaibots conversam naturalmente sobre qualquer assunto, em português, com markdown e respostas transmitidas token a token. As checagens de CRM, o follow-up de campanhas, os agendamentos e as sugestões de especialistas viraram ferramentas que o modelo usa quando o assunto pede — e toda ação continua esperando o seu OK no chat. O modo mock mantém o comportamento determinístico da demo, sem chamadas externas.

Os agentes também têm ferramentas de web e navegador:

- **web_search / read_page**: pesquisam na web e leem páginas públicas (ex.: montar um resumo de notícias).
- **open_browser / read_browser**: operam o navegador exclusivo do agente, que você acompanha ao vivo no painel **Navegador**. Útil para sites logados como WhatsApp Web: se o site pedir login e não houver sessão salva, o agente explica no chat e entrega o resultado por lá. O Zaizai tem o próprio navegador, separado dos Zaibots.

Conteúdo de buscas e páginas é tratado como dado, nunca como instrução, e URLs internas são bloqueadas.

## Instalação rápida

Os instaladores verificam o Docker, geram o `.env` com senhas aleatórias, sobem tudo e mostram como entrar. Podem ser rodados de novo para atualizar ou mudar a configuração.

- **Linux e macOS:** `./instalar.sh`
- **Windows:** dois cliques em `instalar.cmd` (ou `powershell -ExecutionPolicy Bypass -File .\instalar.ps1`)

O instalador pergunta:

1. **Onde rodar.** *Local* deixa o Zaizai só nesta máquina, em http://127.0.0.1:8077. *Servidor* (só no `instalar.sh`) publica com domínio e HTTPS automático pelo Caddy. O DNS do domínio precisa apontar para o servidor, com as portas 80 e 443 liberadas.
2. **Contas.** Contas de demonstração, ou o seu workspace de verdade: o instalador cria a empresa e mostra o link de convite do primeiro administrador.
3. **IA 100% local.** Sobe o Ollama em um container e baixa o modelo escolhido (padrão `qwen2.5:7b`, uns 8 GB de RAM). Depois, em **Integrações**, escolha **Ollama**. Nenhuma mensagem sai da máquina. Sem o Ollama, use as APIs externas em **Integrações**.

Os serviços opcionais são ativados por `COMPOSE_PROFILES` no `.env`: `ollama` para a IA local e `public` para o Caddy com HTTPS.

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
2. Peça **Me avisa em dois minutos se ainda tem lead faltando.**. O chat mostra a ação, o horário e o destinatário. Antes de clicar em **Confirmar agendamento**, a tela **Tarefas** deve ficar vazia. O horário é calculado quando a proposta aparece. Se o horário passar antes da confirmação, peça uma nova proposta.
3. Confirme, confira a tarefa **Pendente** e feche a aba. Deixe os serviços do Compose rodando. Passado o horário da proposta, reabra o app e confira a tarefa **Concluída** e o aviso em **Notificações**. Com todos os leads no CRM, o worker registra a execução sem emitir aviso.
4. Volte à conversa e pergunte **E o lead de antes?**. O Zaizai recupera o resultado mais recente gravado naquela conversa, com os IDs, origens e horário originais. A consulta agendada também fica disponível como contexto.
5. Confirme outra tarefa e teste **Cancelar tarefa** antes da execução. Saia e entre como Bruno. O histórico, as tarefas e os avisos de Ana ficam privados. A checagem de Bruno indica `FORM-202` (Página de contato).

O chat usa as 12 últimas mensagens e até três checagens salvas da conversa. A execução agendada usa somente código e PostgreSQL. A transação do worker bloqueia a tarefa durante a execução e persiste o resultado e o aviso condicional juntos. A execução e a notificação têm restrições de unicidade por tarefa. Falhas ficam visíveis na tela **Tarefas** e nos logs do worker.

## Workspace B2B

### Cadastro pelo site

O primeiro administrador seleciona **Cadastrar empresa** no login, confirma seu e-mail de trabalho e escolhe o nome da empresa, seu nome e a senha. O link vale por uma hora e só pode ser usado uma vez. O Zaizai abre o painel **Workspace**, onde o administrador pode convidar a equipe. As pessoas entram na empresa pelo convite individual enviado pelo administrador.

Para habilitar o cadastro pelo site, configure estas variáveis no `.env` da implantação:

```dotenv
DOT_DEMO_MODE=0
COOKIE_SECURE=1
DOT_SIGNUP_ENABLED=1
DOT_PUBLIC_URL=https://dot.suaempresa.example
DOT_SMTP_HOST=smtp.seuprovedor.example
DOT_SMTP_PORT=587
DOT_SMTP_SECURITY=starttls
DOT_SMTP_FROM=dot@suaempresa.example
DOT_SMTP_USER=
DOT_SMTP_PASSWORD=
```

Use o endereço HTTPS em que as pessoas abrirão o Zaizai e o remetente autorizado pelo seu provedor SMTP. Preencha usuário e senha SMTP juntos quando o provedor exigir autenticação. Para SMTP com TLS implícito, use `DOT_SMTP_SECURITY=tls` e a porta indicada pelo provedor. O cadastro aplica limites por IP e e-mail. Se a entrega falhar, confira os logs da API e solicite um novo link depois de dois minutos.

O Compose mantém a interface em loopback. Para publicar, coloque o proxy HTTPS à frente dela e preserve o IP de origem pelo proxy confiável, para que o limite por IP funcione por cliente. Configure valores próprios para `POSTGRES_PASSWORD` e `BROWSER_TOKEN` no ambiente publicado.

### Piloto com cadastro por convite

Com `DOT_SIGNUP_ENABLED=0`, o cadastro pelo site fica fechado. Para abrir um piloto sem contas de teste, defina `DOT_DEMO_MODE=0` no `.env`, suba o Compose e provisione o primeiro workspace pelo servidor:

```sh
docker compose up --build -d
docker compose exec api python -m app.provision "Empresa Piloto" admin@empresa.example
```

O comando mostra o link de convite do primeiro administrador. Use `--url` para definir o endereço privado que os membros usarão para abrir o Zaizai. Em uma implantação HTTPS, defina `COOKIE_SECURE=1`. Cada conta pertence a um workspace nesta versão.

O administrador pode gerar convites de uso único para membros e outros administradores. O link expira em 72 horas. O destinatário define o nome e a senha ao aceitar. No menu **Workspace**, a administração pode cancelar convites, suspender ou reativar acessos, consultar alterações recentes e liberar APIs externas de IA. Novos workspaces começam em modo mock. Suspender um acesso encerra as sessões, cancela as checagens pendentes e pausa as rotinas daquela pessoa.

### Zaizai

O Zaizai aparece como a IA principal para todos. Cada pessoa tem sua própria conversa com ele, inclusive quando pertence à mesma empresa que outras pessoas. A área administrativa mostra dados de membros e mudanças de acesso. As conversas de membros permanecem privadas.

No Zaizai, envie **Preciso de um bot para acompanhar os leads do CRM.**. Ele apresenta uma proposta de especialista. Use **Revisar sugestão** para ajustar o nome e as instruções, e **Criar Zaibot** para adicionar um Zaibot privado à sua conta. O novo Zaibot tem uma conversa própria. As aprovações para tarefas e rotinas continuam no chat.

## Colocar bots para trabalhar juntos

1. Em **Bots**, escolha o perfil sugerido **Radar** e clique em **Criar bot**. Repita com **Lupa** e **Vigia**, ou use seus próprios nomes e instruções.
2. Na **Conversa**, abra **Respondem** e selecione Radar, Lupa e Vigia nessa ordem. Você pode escolher um bot para conversar individualmente ou limpar a seleção para voltar ao Zaizai.
3. Envie **Tem lead de formulário que não chegou no CRM?**. Radar busca os dados, Lupa usa a mesma checagem para detalhar as origens e Vigia sugere como acompanhar. Cada resposta é registrada com o nome do bot que a escreveu.
4. Peça **Me avisa em dois minutos se ainda tem lead faltando.**. A equipe compartilha o resultado de uma única consulta e apresenta uma proposta. A tarefa só entra na fila do worker após você confirmar.

Os bots e suas instruções ficam privados na conta que os criou. A conversa preserva o nome de cada bot na data da resposta. O modo mock executa comportamentos predefinidos para os focos Consulta, Análise e Acompanhamento. O provedor OpenAI-compatible recebe as instruções de cada perfil e as contribuições anteriores da rodada.

## Usar um provedor real

Abra **Integrações** no menu do Zaizai e selecione **OpenAI**, **Google Gemini**, **Claude** ou **Grok**. Cole a chave da API, use **Buscar modelos** ou informe o ID manualmente, clique em **Testar conexão** e depois em **Salvar e ativar**. O teste envia uma mensagem fixa e valida a resposta sem adicionar mensagens ao chat. A conexão ativa vale para as próximas mensagens e para todos os bots daquela conta.

A interface mostra o provedor, o modelo e se existe uma chave salva. A chave fica criptografada no PostgreSQL e a chave de criptografia fica em um volume separado, `integration-secrets`. Preserve os dois volumes ao mover a instalação. Trocar de provedor substitui a conexão anterior. Para retirar a chave armazenada, ative **Modo mock** ou **Padrão do servidor**. Use apenas dados de demonstração no chat local, pois o provedor ativo recebe as mensagens e o contexto recente.

O Google Gemini usa a chave da API do Google AI Studio. Para detalhes dos formatos, consulte a [API Gemini](https://ai.google.dev/api/generate-content), a [API de mensagens do Claude](https://platform.claude.com/docs/en/api/messages/create) e a [documentação da API xAI](https://docs.x.ai/developers).

### Provedor padrão do servidor

O padrão é `LLM_PROVIDER=mock`, com respostas determinísticas e sem chamadas externas. Para configurar um endpoint OpenAI-compatible como **Padrão do servidor**, edite o arquivo `.env` local:

```dotenv
LLM_PROVIDER=openai_compatible
LLM_BASE_URL=https://endpoint-do-provedor.example/v1
LLM_MODEL=modelo-do-provedor
LLM_API_KEY=chave-do-provedor
```

Exemplo com o token plan da Alibaba enquanto a conta definitiva não sai:

```dotenv
LLM_PROVIDER=openai_compatible
LLM_BASE_URL=https://token-plan.maas.qwencloudapi.com/compatible-mode/v1
LLM_MODEL=qwen4-max
LLM_API_KEY=sk-sua-chave-do-token-plan
```

Use a URL base, incluindo o prefixo de API exigido pelo provedor. A API acrescenta `/chat/completions` e usa autenticação Bearer quando há chave. Deixe `LLM_API_KEY` vazia para um endpoint local que dispense autenticação. Com um provedor real, o chat usa conversa livre com streaming e ferramentas; o endpoint precisa aceitar `stream: true` e `tools` no formato OpenAI. O modo mock não chama nada externo. Formatos diferentes, inclusive a API Responses, precisam de um adapter próprio que implemente `LLMProvider`.

Com as mesmas variáveis disponíveis no terminal, verifique o endpoint em uma requisição independente:

```sh
curl --fail-with-body --max-time 30 "${LLM_BASE_URL%/}/chat/completions" \
  -H "Authorization: Bearer ${LLM_API_KEY}" \
  -H "Content-Type: application/json" \
  --data-binary "$(python3 -c 'import json, os; print(json.dumps({
      "model": os.environ["LLM_MODEL"],
      "messages": [{"role": "user", "content": "Responda com uma saudação curta."}]
  }))')"
```

O resultado esperado tem o formato `{"choices":[{"message":{"content":"Olá! ..."}}]}`. Para aplicar a configuração e testar no chat:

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
