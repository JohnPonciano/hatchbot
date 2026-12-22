# Instalação e operação

Como instalar, atualizar, abrir o cadastro e ligar os avisos no celular. Todas as variáveis estão comentadas em [`.env.example`](../.env.example).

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
`browser-profiles.tar`. Os logins de cada bot, que ficam em volumes `zaizai-profiles-*`, vão para
`logins-dos-bots.tar`. O navegador é pausado durante a cópia dos perfis.

### Backup dos logins dos bots

O deploy pelo Coolify não roda o `update.sh`, então não faz backup. No servidor, na pasta com uma cópia do repositório, rode:

```sh
./deploy/backup-logins.sh logins-$(date +%F).tar
```

Os navegadores dos bots param durante a cópia e voltam sozinhos. Rode quando nenhum bot estiver navegando, porque a tarefa em
andamento é interrompida. Se houver mais de uma instalação no servidor, escolha com `--project`. O arquivo guarda sessões
abertas: **trate como senha** e leve uma cópia para fora do servidor.

O script salva os bots que já abriram o navegador próprio. Logins de versões antigas, que ainda estão só no volume
`browser-profiles`, não entram nele.

Para devolver os logins de um bot, com o navegador dele parado, troque `ID` pelo identificador do bot:

```sh
imagem=$(docker inspect -f '{{.Image}}' $(docker ps -q --filter label=com.docker.compose.service=browser-supervisor))
docker volume create zaizai-profiles-ID
docker run --rm -i --network none --user 0 --entrypoint tar -v zaizai-profiles-ID:/bots/zaizai-profiles-ID \
  "$imagem" -C /bots -xf - ./zaizai-profiles-ID < logins.tar
```

### Servidor em casa com Cloudflare Tunnel e Supabase

Para publicar a partir de um computador comum, sem abrir portas no roteador:

1. No painel da Cloudflare, em **Zero Trust → Networks → Tunnels**, crie um túnel e adicione o hostname público (ex.: `zaizai.suaempresa.com.br`) apontando para `http://web:80`. Copie o token do conector.
2. No Supabase, abra **Connect → Session pooler** e copie a URI (porta 5432), com a senha do banco. O *Transaction pooler* (porta 6543) não funciona com o app, que usa LISTEN/NOTIFY.
3. Rode `./instalar.sh`, escolha **3) Servidor em casa** e, em banco de dados, **2) Supabase**.

O instalador ativa o perfil `tunnel` (container `cloudflared`), desliga o PostgreSQL local (`DB_REPLICAS=0`) e cria as tabelas no schema `zaizai` (`DB_SCHEMA`), fora da API de dados do Supabase, que só expõe o `public`. Faça backup do volume `integration-secrets`: sem a chave dele, as chaves de IA salvas no banco não podem ser lidas.

## Subir sem o instalador

Requer Docker com o plugin Compose v2. Sem nenhuma configuração, sobe em modo demonstração, com respostas simuladas e sem chamadas externas.

```sh
cp .env.example .env
docker compose up --build -d
docker compose ps -a
```

### Windows com Docker Desktop

No Explorador do Windows, abra a pasta do projeto e dê dois cliques em `iniciar-dot.cmd`. Ele inicia o Docker Desktop se necessário, sobe a demo local e abre o navegador quando a API responder.

Abra o Docker Desktop e espere o engine iniciar. No **PowerShell**, execute:

```powershell
Set-Location 'C:\caminho\do\projeto'
docker compose version
docker compose up --build -d
docker compose ps -a
```

Se aparecer `unknown shorthand flag: 'f'` ou `unknown flag: --build`, chame o executável do Compose diretamente no PowerShell:

```powershell
Set-Location 'C:\caminho\do\projeto'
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

## Conferir a demonstração

1. Entre como Ana e pergunte **Tem lead de formulário que não chegou no CRM?**. A resposta indica `FORM-102` e `FORM-103`.
2. Peça **Me avisa em dois minutos se ainda tem lead faltando.** e clique em **Agendar**. A tarefa só existe depois da confirmação.
3. Feche a aba e reabra depois do horário. A tarefa aparece como **Concluída**, e o aviso em **Notificações**.
4. Saia e entre como Bruno. Nada da Ana aparece para ele, que é de outra empresa.

Os leads, o CRM e os disparos dessa demonstração são fictícios.

## Cadastro e convites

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

## PWA e notificações push

Abra o Dot pela URL HTTPS do servidor. No Android e no desktop, use **Instalar** no menu do navegador. No iPhone e no iPad (iOS/iPadOS 16.4 ou mais recente), use **Compartilhar → Adicionar à Tela de Início** no Safari e abra o app pelo ícone. A tela de indisponibilidade funciona offline. As conversas e tarefas precisam de conexão.

Para habilitar Web Push em uma instalação Docker, gere uma chave VAPID:

```sh
docker compose run --build --rm --no-deps api python -m app.push
```

Copie a linha gerada para o `.env` e configure `DOT_PUSH_VAPID_SUBJECT` com um endereço de contato, como `mailto:admin@empresa.example`. Mantenha a chave privada fora do Git e preserve-a entre atualizações. Em seguida, rode `docker compose up --build -d` para aplicar a migração e atualizar a API, o worker e o frontend. Em produção, use HTTPS e `COOKIE_SECURE=1`. A instalação local em `http://127.0.0.1:8077` atende ao requisito de contexto seguro para testes em navegadores compatíveis.

Dentro do Dot, abra **Notificações → Ativar neste dispositivo** e aceite a permissão do navegador. O worker envia avisos quando um bot responde, precisa de aprovação ou uma checagem agendada encontra pendências. Ao tocar, o Dot abre a conversa ou a tela de notificações. A mensagem na tela de bloqueio é genérica. A opção **Desativar neste dispositivo** e a ação **Sair** removem a inscrição do dispositivo.

## Deploy em produção

O push na `main` roda o CI e, se tudo passar, pede o deploy ao Coolify (`.github/workflows/ci.yml`). Configure os secrets
`COOLIFY_WEBHOOK` e `COOLIFY_TOKEN` e desligue o Auto Deploy do recurso no Coolify. O workflow `uptime` confere o site de
fora a cada 15 minutos e abre uma issue quando ele cai.

- **Deploy falhou com `Failed to connect`:** o Coolify não respondeu. A versão anterior continua no ar. Confira o painel do
  Coolify e rode de novo o job `deploy`.
- **Antes de publicar:** troque `POSTGRES_PASSWORD`, `BROWSER_TOKEN` e `WORKSTATION_TOKEN`, use `DOT_DEMO_MODE=0` e
  `COOKIE_SECURE=1`, e guarde uma cópia do volume `integration-secrets`. Sem ele, as chaves salvas não abrem.
