# Bots: o que fazem e como trabalham

Capacidades, autonomia, navegador, rotinas e vigias.

## Conversar e montar a equipe

A **ZaiZai** é a assistente principal, e cada pessoa tem a própria conversa com ela. Peça **Preciso de um bot para acompanhar
os leads** e ela sugere um especialista, que você revisa antes de criar. Cada bot tem uma conversa própria. Escreva `@Nome`
para chamar outro bot na mesma conversa; até quatro respondem por mensagem.

Os bots, as instruções, as conversas e os logins são **da pessoa que criou**. Colegas da mesma empresa não os veem,
a não ser em um [espaço de trabalho](empresa-e-equipe.md#espaços-de-trabalho).

Para delegar uma entrega, abra **+ → Delegar tarefa**, escolha o responsável e descreva o que precisa. O cartão mostra a tarefa
antes de **Aprovar**. O `agent-worker` processa a fila e devolve a resposta, as fontes e os arquivos na conversa de origem.
Tarefas de bots diferentes rodam em paralelo (`AGENT_JOB_WORKERS`, padrão 2).

## O que um bot consegue fazer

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
- **Habilidades.** O ZaiZai traz 20, escritas por nós: 8 de vendas e atendimento (preço, cliente que achou caro, cobrança, horário, reclamação, orçamento, cliente que sumiu, avaliação) e 12 de trabalho (Gmail, Agenda, planilhas, documentos, pesquisa, metas e outras). A habilidade é um passo a passo e chega ao bot de três jeitos: fixada nas configurações dele (até 3), junto da mensagem quando o pedido é óbvio, sem outra chamada de IA, ou aberta pelo próprio bot com `skill_abrir`, a partir de uma lista curta que ele sempre vê. Vale para a ZaiZai, os bots, as rotinas e as tarefas. Os rascunhos de resposta e os alertas também recebem a habilidade do que o cliente escreveu. A resposta mostra qual foi usada em **Feito nesta resposta**: as fixadas aparecem em toda resposta do bot, como `(sempre ligada)`, e o roteador só completa as vagas. O texto das skills é sempre o da versão no ar, mesmo em bot antigo. As 20 são playbooks em `backend/app/playbooks`, com quando usar, o que coletar, passos, regras, formato, o que fazer quando falta informação e exemplos. Nas 8 de vendas e atendimento (`sourced`), `claims.py` confere preço, percentual, parcela e horário da resposta: o que não estiver nas instruções, na ficha, no que a pessoa escreveu ou numa consulta volta uma vez para o bot reescrever. Rascunhos e alertas passam sempre por essa conferência. Desconto, reembolso ou brinde dado como certo sem a regra da empresa ou o sim da pessoa também volta, e o preço do concorrente não vira preço da casa. Conta com valores certos passa. Se o bot insistir, a frase é cortada e vira "confirmo com o responsável". Essas respostas não aparecem ao vivo, para o cliente não ver um preço antes da conferência. Prazos em dias ficam só na regra escrita. A lista custa cerca de 0,3 crédito por resposta, e cada passo a passo que vai junto, mais 0,2 a 0,3. Em qualquer bot, `done.py` confere quem diz que fez: se a pessoa pediu para enviar, marcar, editar, gerar arquivo, publicar, pagar ou apagar e nenhuma ação rodou, a resposta volta uma vez e, se o bot insistir, a frase vira "Ainda não fiz isso". Respostas a esses pedidos também só aparecem depois da conferência. Habilidade só ensina: enviar, pagar e apagar pedem a mesma autorização de sempre. Para criar outra, escreva o playbook, acrescente um item em `backend/app/skill_library.py` e o nome dela em `frontend/src/catalog.ts`; `tests/test_skill_library.py` confere os dois. Toda habilidade precisa também de um cenário em `backend/evals/playbooks.yaml`, ou o CI reprova.
- **Loop de agente.** Numa mesma mensagem o bot encadeia até 12 etapas (20 em rotinas e tarefas delegadas): roda código, busca imagens, consulta uma ferramenta MCP de leitura, guarda na memória e só então responde. Cada etapa aparece no chat (o card com o código ou a galeria) e o que o bot está fazendo aparece ao vivo ao lado dos pontinhos ("Pensando…", "Rodando código…"). Na última etapa ele tem que responder. Uma escolha inválida do modelo volta para ele corrigir, até duas vezes, em vez de encerrar o pedido. Se uma rotina parar no meio, ela entrega o que já levantou, marcada como parcial.
- **Subagentes.** Para comparar itens ou cobrir vários assuntos, o bot divide a pesquisa em 2 ou 3 partes que rodam ao mesmo tempo, no chat, em rotinas e em tarefas delegadas. Cada subagente só pesquisa, lê páginas públicas e calcula, por isso não pede aprovação. Não envia, não grava, não usa o navegador e não chama outros subagentes. O gasto sai dos créditos do próprio bot. Ficam desligados no modo econômico, quando a pessoa pede para não usar a internet e na resposta que continua um pedido depois do navegador.
- **Navegação longa.** O navegador do bot trabalha em trechos de 15 passos e ganha outro trecho, até 45 passos, só se tiver chegado a páginas novas ou anotado dados novos. As anotações acompanham a tarefa e entram no resultado parcial. O teto de créditos por tarefa continua valendo.
- **Pensar e Buscar na web.** Os dois botões ficam na caixa de mensagem e valem para o próximo envio. Podem ser usados juntos. **Pensar** pede raciocínio ao Qwen no modelo do nível do bot. **Buscar na web** começa com uma consulta textual, usando as fontes para responder ou continuar a tarefa.
- **Roteador por mensagem.** Regras fixas em `app/router.py`, sem outra chamada de IA. Cumprimentos e perguntas que a ficha responde usam o nível **Rápido**. Análises e documentos para criar usam o **Avançado**, se o bot estiver no **Automático**. Um “sim” a uma pergunta do bot continua o pedido anterior e não desce de nível. `LLM_THINKING=manual`, padrão do Compose, habilita o botão **Pensar**. Com `auto`, pedidos difíceis e rotinas também pedem raciocínio automaticamente. `0` desliga o raciocínio no chat. Com `1`, o provedor decide por padrão e o botão continua pedindo raciocínio explicitamente. Com um nível fixo, o roteador nunca sobe acima dele. A resposta com raciocínio no Qwen usa streaming.
- **Respostas maiores.** Até 4.000 caracteres por resposta.
- **Próximos passos.** O bot pode terminar com até três sugestões curtas; elas aparecem como botões embaixo da última resposta e mandam o texto ao tocar.
- **Memória longa.** Quando você conta algo que vale para as próximas conversas ("lembra que a loja abre às 9h"), o bot guarda. No chat e nas rotinas, o bot consulta até 40 itens. Até oito vagas podem recuperar informações antigas por palavras em comum com o pedido, ignorando maiúsculas e acentos. As demais priorizam as informações mais recentes. **Perfil → O que os bots lembram** lista tudo e deixa apagar um item ou tudo; no chat, "esquece…" também funciona. Até 200 itens por pessoa; senhas, documentos e dados de cartão ou saúde nunca são guardados. Quando um fato muda (o preço subiu, o horário é outro), o item novo entra no lugar do antigo. Se você não pediu para lembrar, um cartão mostra **Antes** e **Agora**, e a troca só vale depois do seu OK. **Trazer de outra IA**, na mesma tela, dá o pedido para copiar no ChatGPT ou no Gemini, lê a resposta que você colar e guarda só o que você marcar. Senhas, documentos e ordens para a IA ficam de fora, não gasta créditos e nada que já estava guardado sai.
- **Permissão por contato.** Quando uma ferramenta conectada vai mandar algo para um único contato, o cartão oferece **Sempre para** aquele e-mail ou telefone. A permissão vale para o mesmo bot, a mesma ferramenta e só aquele contato, com qualquer texto. Outro destinatário ou uma cópia a mais volta a pedir. Pagar, apagar e os serviços de pagamento nunca entram. O WhatsApp pelo navegador continua com um OK por mensagem, e o Gmail da integração Google só cria rascunhos. Para tirar: **Perfil → Aprovações automáticas**.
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
público, o agente pode abrir esse endereço no navegador para leitura.
Vale a preferência de modo agente da conversa.

## Autonomia

Cada bot tem um nível, em **Configurações do bot → Permissões** (`app/autonomy.py`):

| Nível | Enviar e alterar | Publicar código | Aviso |
|---|---|---|---|
| **Pergunta antes** (padrão) | pergunta | pergunta | — |
| **Faz e me avisa** | sozinho | pergunta | conta no chat o que fez |
| **Faz tudo** | sozinho | sozinho | só o cartão de cada ferramenta |

Em todos, pagar, apagar e mexer em arquivos ou programas do computador da pessoa pedem confirmação.

Colocar um e-mail na lixeira ou no spam conta como apagar. Baixar o nível vale até para uma tarefa em andamento.

## O que o bot fez e quanto custou

Toda resposta traz, logo abaixo, o que ela custou em créditos. Ao abrir, aparecem o tempo, os passos, as fontes lidas
e de onde saiu o crédito. O registro nasce em `trace.py`, no mesmo ponto que desconta o crédito, então a soma das
respostas bate com o consumo.

**Uso e limites → O que os bots fizeram** resume hoje, ontem ou 7 dias por bot: respostas, tarefas, mensagens a
clientes, decisões e créditos. **Baixar** gera uma planilha com até 31 dias. Quem administra vê a empresa inteira; os
outros, só o que é deles. Nem a tela nem o arquivo trazem o texto das mensagens.

## Painel Hoje

A tela **Hoje**, no menu da conta, mostra só o espaço aberto: as conversas não lidas no WhatsApp, os pedidos que esperam o
OK, as respostas aprovadas no dia e o estado das conexões. É a tela inicial de quem montou a equipe pronta. O que
ainda não tem fonte confiável (orçamentos parados, pedidos do dia e tempo da primeira resposta) volta vazio na
API e não aparece.

**Saúde das conexões.** Um app passa a ser acompanhado quando o bot entra nele ou quando a pessoa abre o passo
"Conecte o WhatsApp". O worker confere de hora em hora, das 8h às 20h, de segunda a sábado, sem IA e sem abrir
conversa. Se a conta saiu, o bot avisa no chat e no celular uma vez, e no máximo a cada 4 horas. Três falhas
seguidas para carregar viram "fora do ar", sem aviso. Contas Google conectadas em **Integrações** não entram aqui.

O que aconteceu fica em `product_events` (rascunho criado, aprovado, editado ou recusado, alerta, app conectado,
queda e volta), sem nenhum trecho de conversa. Rascunhos e alertas são gravados por gatilho no banco (migração 077).

## Caixa de aprovações

A tela **Aprovações**, no menu da conta, junta em uma fila tudo que espera a pessoa: os pedidos
dos bots dela e os dos [espaços](empresa-e-equipe.md#espaços-de-trabalho) de que ela participa. Os bots
pessoais de um colega não aparecem. Primeiro vêm os urgentes (bot parado no navegador, pedido de
acesso e alerta de vigia) e, em cada grupo, quem espera há mais tempo.

- **Aprovar** executa pelo mesmo caminho do cartão no chat. O pedido some para todos do espaço, e quem
  tocar depois vê quem já decidiu.
- **Editar** muda o texto que vai para o cliente. No navegador, o bot digita o texto aprovado palavra por
  palavra naquele campo. O original e a versão editada ficam em `approval_edits`, para o bot aprender o
  jeito da empresa depois. Eles são apagados junto com a conversa ou o bot.
- **Rotina, vigia e checagem sugeridos** entram na mesma fila e só começam depois do OK. Rotina e vigia
  sem resposta por 7 dias saem da fila, mas o cartão continua no chat.
- **Alerta de vigia**: o bot não envia. O botão copia a resposta e marca o alerta como resolvido.

No celular, bot parado avisa na hora, e o toque abre no pedido. O que pode esperar sai no máximo a cada
30 minutos por aparelho, com a contagem. As regras estão em `inbox.py`, `inbox_api.py` e `push.py`.

## Primeiros passos

O bot criado pela tela, por uma sugestão da ZaiZai, em uma equipe ou no primeiro acesso já abre a conversa pedindo o que
falta para o trabalho dele (`app/first_steps.py`). Quem cuida de mensagens pede o WhatsApp e a ficha com preços e
horários; quem cuida da agenda pede Google Agenda, Calendly ou Cal.com; quem analisa números pede as planilhas. O
cartão marca sozinho o que já foi feito em outra tela, e nada impede a pessoa de conversar antes.

## Pedir acesso no chat

Quando um pedido depende de algo que o bot ainda não tem, ele mostra um cartão na conversa e
continua sozinho depois do toque, sem a pessoa repetir o pedido (`app/access.py`):

- **Serviço que falta.** Gmail, Agenda, Drive e os outros do Google, ou um servidor MCP já
  cadastrado. Se a conta já está conectada, um toque libera só aquele bot. Se não está, o toque
  abre o login do Google e a volta cai na conversa, com a tarefa andando. Reconectar a mesma
  conta mantém os acessos que os outros bots já tinham; trocar de conta tira todos.
- **Navegador parado.** Antes de escrever, enviar ou publicar, o bot pergunta **Permitir nesta
  tarefa**, **Sempre permitir** ou **Parar**. A navegação volta da mesma página, com o que já leu e os créditos já gastos.
- **Login de um site.** O cartão tem campos de usuário e senha, e o bot entra e continua. O login fica cifrado em
  `site_logins`, com a chave de `integration-secrets`, e vale só para aquele bot e aquele endereço exato em HTTPS. A
  senha não vai para a conversa, para a IA (nem nas capturas de tela, que cobrem o campo) nem para a auditoria (`app/site_logins.py`, `browser/site_login.py`). O bot
  tenta uma vez por tarefa; se o site recusar, pede de novo. Quem prefere, ou precisa de código por SMS, toca em
  **Entrar pelo navegador**. No computador da pessoa, só existe esse caminho. Para apagar: **Configurações do bot →
  Ferramentas → Cofre de logins**, ou o **Perfil**, que junta os de todos os bots.
- **Navegador aberto.** Quando a página mostra um formulário de login, o navegador sai da frente e o cartão aparece na conversa
  do bot, com campos de verdade: usuário e senha e, se o site pedir, o código do SMS ou e-mail no mesmo cartão. O login só vai
  para o cofre depois que o site aceita, e da próxima vez entra com um toque; o código não é guardado. **Abrir o site** volta para
  a página, onde, no celular, tocar num campo mostra uma barra que abre o teclado. WhatsApp continua por QR, e no navegador do
  computador da pessoa o login é feito lá (`frontend/src/LoginCard.tsx`, `BrowserType.tsx`, `backend/app/site_logins_api.py`,
  `browser/site_login.py`).
- **Chave de ferramenta.** O GitHub e um servidor MCP novo recebem a chave no próprio cartão.
- **Pagar e apagar.** Nenhuma permissão cobre essas ações: cada uma pede a própria confirmação.
  **Sempre permitir** muda o bot para o nível **Faz e me avisa**.

**Num app de mensagem** (WhatsApp, Instagram, Messenger, Telegram, Gmail, LinkedIn, X, TikTok), a aprovação vale só para o
texto ou o passo do cartão, uma vez. Outro texto, outra conversa ou um segundo envio pede outro cartão. Procurar uma conversa
na busca não pede. Nos outros sites, **Permitir nesta tarefa** vale até o fim do pedido (`app/send_guard.py`).

O bot só pede. Quem libera é a pessoa dona da conversa, e cada liberação fica na auditoria do
workspace. Rotinas e tarefas em segundo plano ainda não usam estes cartões.

## Navegador

O bot navega sozinho com o **Modo agente** ligado, que é o padrão. Antes de escrever, enviar ou clicar em algo que altera, vale o
nível de autonomia. No painel do navegador, **Assumir controle** passa a direção para você, e **Como respondo?** lê a
conversa aberta e sugere uma resposta para você enviar.

Quando um site recusa o navegador da nuvem ("Access Denied", comum em portais com proteção contra
robôs), o bot para e indica o app do computador, que usa o navegador da própria pessoa
(`app/site_blocks.py`). O ZaiZai não disfarça o navegador para passar pela proteção.

O bot só clica no que leu. Se a lista andou ou o alvo mudou entre a leitura e o clique, ele não clica e lê a página de novo.
Ao escrever, quebra de linha nunca aperta Enter. Num app de mensagem ele troca o que havia no campo e confere o texto antes de
enviar (`browser/targets.py`).

### Mensagem pelo WhatsApp

No WhatsApp Web da nuvem, a IA só diz para quem e o quê. O caminho na tela é código (`browser/whatsapp.py`), conferido a cada
etapa: deslogado, carregando, lista, conversa, campo, escrito, enviado, confirmado.

- **Quem recebe.** Procura pela busca e confere o nome no topo da conversa. Se mais de uma pessoa serve, ou nenhuma, o bot
  mostra os nomes e pergunta. Um nome só parecido sempre pede aprovação, mesmo com a autonomia ligada.
- **Aprovação.** O cartão mostra o nome da conversa e o texto. Aprovado, o servidor envia exatamente aquele texto, sem passar
  pela IA de novo (`app/whatsapp.py`).
- **Envio.** Uma vez só. "Enviado" aparece depois que o balão novo surge na conversa e o campo esvazia. Sem isso, o bot diz que
  não conseguiu confirmar, anexa a tela e não reenvia. Dentro da mesma tarefa, o mesmo texto não vai duas vezes para a mesma
  conversa.
- **Quando para.** QR code, WhatsApp aberto em outra janela, aviso na frente, conversa sem campo de mensagem ou mudança no
  WhatsApp Web têm mensagem própria. As falhas de tela levam uma captura para a conversa, nunca para a IA.

No navegador do computador da pessoa vale o caminho comum, com clique e digitação. Para conferir com uma conta de verdade, siga
o [roteiro do teste real](whatsapp-teste-real.md).

### Como funciona

- **Máquina própria.** Cada bot roda num contêiner separado, ligado pelo `browser-supervisor`. Ele dorme
  depois de 5 minutos parado (`MACHINE_IDLE_SECONDS`) e só é entregue ao bot quando o Chromium responde.
- O navegador inicia quando o agente precisa abrir uma página ou quando você abre
  a tela pelo ícone de globo no chat. O ponto verde indica
  que a sessão está aberta. As rotinas existentes aparecem em **Tarefas**.
- Cada bot tem um perfil Chromium próprio: no volume `zaizai-profiles-<id do bot>` com o supervisor, ou numa pasta de
  `browser-profiles` no serviço único. Cookies e logins sobrevivem a reinícios e atualizações.
- **Backup.** `update.sh` e `update.ps1` copiam os logins de cada bot. Em outras instalações, use o
  [script de backup](instalacao.md#backup-dos-logins-dos-bots).
- Ao parar, o serviço tem 30 segundos (`stop_grace_period`) para fechar cada
  navegador e gravar o perfil.
- Se o contêiner cair sem fechar o Chromium, as travas antigas (`Singleton*`) são
  removidas antes de reabrir. Sem isso, o perfil não abria e parecia que os
  logins tinham sumido.
- Downloads ficam desligados. Para entregar arquivos, use os anexos do chat, que
  ficam no banco, separados por empresa e usuário.
- A API só fala com o navegador de um bot depois de conferir a empresa e o dono.
  O serviço de navegador só aceita IDs no formato UUID, nunca caminhos, e só abre
  endereços web públicos. `file://`, `chrome://` e a rede interna ficam
  bloqueados.
- Ao excluir um bot, o perfil é retirado do lugar de uma vez e então apagado. O
  bot fica marcado como encerrado, então o perfil nunca é recriado. Se a exclusão
  for interrompida no meio, o que sobrou é limpo quando o serviço reinicia.
- Testes: `cd browser && python -m pytest tests`.

### Conferência periódica

> **Sem tela hoje.** O worker faz a conferência, mas o app não tem mais onde ligá-la. Só dá para criar pela API:
> `POST /api/routines` com `action: "check_computer"`, `bot_id`, `target` e `interval_minutes`.

O bot confere um item de tempos em tempos (até 5 itens por bot, mínimo de 5 minutos):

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

## Rotinas

Peça para um bot algo que se repete, por exemplo: *"Me manda as principais notícias de IA todo dia às 8h."* O bot mostra um card com o que vai fazer e quando, e a rotina só é criada depois de **Criar rotina**. Na hora marcada, mesmo com o app fechado, o worker põe o trabalho na fila do bot; ele pesquisa na internet (ou usa o navegador, se precisar entrar num site) e manda o resultado na conversa dele, com aviso no celular.

A tela **Tarefas** lista as rotinas de todos os bots e tem **Nova rotina** para criar sem passar pelo chat (bot, o que fazer, frequência e horário). Cada rotina tem **Rodar agora**, **Pausar** e apagar. Rotinas diárias seguem o relógio local (`CREDIT_TIMEZONE`, padrão `America/Sao_Paulo`). O intervalo mínimo é 15 minutos, cada bot tem até 10 rotinas ativas e uma execução que ainda não terminou não é repetida. Cada execução gasta créditos como uma resposta do bot.

## Metas

Conte no chat aonde quer chegar, por exemplo *"quero faturar R$ 30 mil em janeiro"*. O bot mostra um cartão com alvo, prazo, número de hoje, onde conferir e quem cuida. A meta só existe depois de **Criar meta**. A tela **Metas**, no menu da conta, também cria, edita e apaga (até 20 por pessoa).

- **Ritmo.** Compara o número com o esperado no dia em que ele foi medido, em linha reta do começo ao prazo. Número velho não vira atraso inventado, e meta sem medição mostra **Falta o número**.
- **Conferência.** Com um bot e uma fonte que ele acesse (planilha, ferramenta conectada), uma rotina roda toda segunda às 8h. Nela o bot só lê, registra o número e deixa um próximo passo. Gasta créditos como qualquer rotina. Sem fonte, a pessoa informa o número.
- **Custo no chat.** As ferramentas de meta só entram no contexto quando a mensagem fala de meta, vendas a aumentar ou avisos (`WANTED`, em `backend/app/goals.py`).

## Clientes e acompanhamento

Peça no chat, como *"lembra a Maria do pagamento de R$ 120"*, ou use **Clientes**, no menu da conta. O bot mostra um cartão com o cliente, os textos e as datas. Nada começa antes de **Começar**, e cada mensagem ainda pede o seu OK, a não ser que a autonomia do bot esteja ligada.

| Para quê | Intervalo | Mensagens por cliente |
|---|---|---|
| Lembrar pagamento | 3 dias | até 3 |
| Chamar de volta | 7 dias | até 2 |
| Pedir avaliação | 7 dias | até 2 |

- **Quando para.** O cliente respondeu, disse que pagou, pediu para parar, ou a pessoa parou. O bot confere a conversa antes de pedir o OK e de novo antes de enviar. Se não der para saber quem escreveu a última mensagem, nada sai.
- **Pagamento.** O ZaiZai não consulta o banco. Ele sabe que o cliente pagou pela resposta dele ou pelo botão **Já pagou**.
- **Limites.** Até 10 por dia na empresa (quem administra muda, de 0 a 30), 10 minutos entre um cliente e outro, de segunda a sábado, das 9h às 18h, e nunca o mesmo cliente duas vezes em 3 dias. São até 30 acompanhamentos ativos.
- **Aprovou tarde.** O horário e o intervalo valem também na hora de enviar. A mensagem aprovada à noite, ou junto com outras, espera a vez dela sem pedir outro OK, e a conversa é conferida de novo antes de sair.
- **Sem disparo em massa.** Um cliente por cartão. O mesmo texto para duas pessoas é recusado, e quem nunca conversou com a empresa não recebe nada.
- **Pediu para parar.** Vale para todos os acompanhamentos daquele nome, mesmo depois de apagar a memória dele. Só a pessoa libera, em **Voltar a permitir**. O pedido fica guardado sem o nome, só como código.
- **Falhas.** Três dias seguidos sem conseguir abrir a conversa param o acompanhamento, com um aviso.
- **Custo.** O envio não usa IA. Só a conversa que cria o cartão gasta créditos.

**Memória do cliente.** O bot só anota quando a pessoa pede, nunca senha nem documento. A anotação é da pessoa, ou do espaço, e só vai para a IA quando a mensagem cita aquele cliente. Fica guardada por 6 meses, ou pelo prazo que a empresa escolher (30 dias a 1 ano), e some sozinha. **Apagar memória** remove as anotações, os acompanhamentos e, se a pessoa deixar marcado, os itens da memória geral que citam o nome. Quem administra também apaga a memória da empresa inteira. As conversas do chat e o registro de mensagens enviadas continuam.

O motor fica em `backend/app/followups.py`, a memória em `customers.py` e as ferramentas do chat em `customer_tools.py`.

## Avisos

A equipe pode chamar você sem ser perguntada, no máximo uma vez por dia e sempre com o motivo. Os assuntos: meta atrasada ou sem número há mais de uma semana, conversas não lidas no WhatsApp conectado, pedido parado há mais de um dia e, se você ligar, uma ideia por semana. Só a ideia usa IA e gasta créditos.

**Agora não** segura o assunto por uma semana. Em **Perfil → Avisos** ficam os assuntos, o atraso mínimo, os dias, o horário e o que nunca citar; no chat, *"só me avisa da meta se passar de 15%"* também muda. Vigias e conexão caída avisam na hora, à parte desse limite. O worker decide em `backend/app/notices.py`, e a tabela `notices` garante o limite diário.

## Vigias

Peça para um bot "ficar de olho" em algo, por exemplo: *"Fica de olho nos leads do CRM e me chama se aparecer pedido de demonstração."* O bot mostra um card com o que vai vigiar, o que conta como urgente e a frequência, e o vigia só começa depois de **Ligar vigia**. A partir daí:

- o worker lê a fonte o tempo todo, mesmo com o app fechado;
- cada coisa nova passa por uma triagem curta no nível Rápido (gasta poucos créditos; o extrato mostra como `watch`);
- se for urgente, o bot posta um alerta no chat com o que aconteceu, por que importa e um rascunho de resposta, e manda um push de alerta para o celular;
- o que não é urgente entra no resumo do dia, às 18h;
- **Não era urgente** ensina o vigia a não chamar de novo para coisas parecidas.

O bot nunca responde nem envia nada sozinho. Quando você pede algo que ele ainda não consegue ler (e-mail, WhatsApp, Instagram, agenda), ele diz isso em vez de prometer.

A página **Vigias** lista os alertas abertos e os vigias, onde dá para criar um vigia direto (**Novo vigia**), pausar, mudar a frequência e o critério de urgência, testar o alerta e apagar. Notícias, preços e sites não são fontes de vigia: um pedido como *"fica de olho nas notícias do Banco Central"* vira uma proposta de rotina.

Fontes de hoje:

- `inbox`: um endereço de entrada para qualquer sistema mandar avisos. É a única ligada a dados reais.
- `leads` (formulários x CRM) e `campaign` (disparos que falharam): leem as tabelas da demonstração. Falta ligá-las a um CRM.

 Gere a chave em Vigias e envie:

```sh
curl -X POST "$DOT_PUBLIC_URL/api/hooks/watches/<id-do-vigia>/events" \
  -H "X-Watch-Key: <chave>" -H "Content-Type: application/json" \
  -d '{"id":"pedido-123","from":"Loja","subject":"Pedido parado","text":"O pedido 123 está parado."}'
```

`id` é opcional e evita duplicados. O limite é de 120 avisos por hora por vigia. Uma integração nova (o e-mail nativo, por exemplo) entra como uma função em `SOURCES`, em `backend/app/watch.py`, ou entregando os eventos nesse mesmo endereço.

## Marketplace

No **Marketplace**, escolha **Criar template**, selecione um bot e revise o nome, a descrição, as instruções e as ferramentas. **Publicar template** torna essa configuração visível às contas da mesma instalação. **Baixar JSON** permite compartilhar o arquivo para uso em outra instalação. A pessoa que recebe pode usar **Importar JSON** ou abrir um template do catálogo e escolher **Criar minha cópia**.

Um template leva as configurações do bot e os identificadores dos plugins selecionados. Chats, arquivos, perfis de navegador, logins e chaves ficam na conta de origem. Revise o texto antes de compartilhar, pois as instruções escritas manualmente podem conter dados pessoais. Em **Meus templates**, você pode retirar uma publicação. Cópias já criadas continuam disponíveis aos respectivos donos.
