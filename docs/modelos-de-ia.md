# Modelos de IA e créditos

Como ligar um provedor, escolher o modelo de cada nível e controlar o gasto.

## Provedor de cada pessoa

Abra **Integrações** no menu do Dot e selecione **OpenAI**, **Google Gemini**, **Claude** ou **Grok**. Cole a chave da API, use **Buscar modelos** ou informe o ID manualmente, clique em **Testar conexão** e depois em **Salvar e ativar**. O teste envia uma mensagem fixa e valida a resposta sem adicionar mensagens ao chat. A conexão ativa vale para as próximas mensagens e para todos os bots daquela conta.

A interface mostra o provedor, o modelo e se existe uma chave salva. A chave fica criptografada no PostgreSQL e a chave de criptografia fica em um volume separado, `integration-secrets`. Preserve os dois volumes ao mover a instalação. Trocar de provedor substitui a conexão anterior. Para retirar a chave armazenada, ative **Modo mock** ou **Padrão do servidor**. Use apenas dados de demonstração no chat local, pois o provedor ativo recebe as mensagens e o contexto recente.

O Google Gemini usa a chave da API do Google AI Studio. Para detalhes dos formatos, consulte a [API Gemini](https://ai.google.dev/api/generate-content), a [API de mensagens do Claude](https://platform.claude.com/docs/en/api/messages/create) e a [documentação da API xAI](https://docs.x.ai/developers).

## Ollama no Docker ou IA em outro computador

Para o Ollama do próprio Docker Compose, abra **Integrações → Ollama → Ollama no Docker do ZaiZai** e clique em **Buscar modelos instalados**. O backend acessa `http://ollama:11434/v1` pela rede do Compose. O serviço pode estar ativo sem aparecer em `localhost:11434`, pois o Compose mantém a porta interna. Para verificar os modelos, use `docker compose --profile ollama exec ollama ollama list`.

Se o Ollama ou o LM Studio roda em outro computador da mesma rede:

1. No computador do modelo, habilite o acesso pela rede local. No Ollama, configure `OLLAMA_HOST=0.0.0.0:11434` e reinicie o serviço. No LM Studio, ative **Serve on Local Network** no servidor de API. Permita no firewall as conexões da máquina do ZaiZai.
2. No `.env` do ZaiZai, adicione o IP desse computador em `LOCAL_LLM_ALLOWED_HOSTS`, por exemplo `LOCAL_LLM_ALLOWED_HOSTS=192.168.1.50`. Para mais de um IP, separe por vírgulas. Aplique a configuração com `docker compose up -d api`.
3. Dentro de **Integrações**, escolha o provedor e **Outro computador na rede**. Informe `http://192.168.1.50:11434/v1` para Ollama ou `http://192.168.1.50:1234/v1` para LM Studio. Preencha a chave se o servidor exigir autenticação. Busque os modelos, selecione um e clique em **Testar conexão**. Depois, clique em **Salvar e ativar**.

A opção **Configuração do servidor** continua usando `OLLAMA_URL` ou `LMSTUDIO_URL` do `.env`. Em todos os casos, a conexão parte do servidor do ZaiZai, que precisa alcançar o computador do modelo.

## Provedor padrão do servidor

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

### IA reserva

Um segundo provedor compatível com OpenAI responde quando o principal cai:

```dotenv
LLM_FALLBACK_BASE_URL=https://outro-provedor.example/v1
LLM_FALLBACK_API_KEY=chave-do-outro-provedor
LLM_FALLBACK_MODEL_EQUILIBRADO=modelo-do-outro-provedor
LLM_FALLBACK_MODEL_RAPIDO=
LLM_FALLBACK_MODEL_AVANCADO=
```

Entra em falha de rede, prazo estourado ou erro 5xx, uma vez por chamada, e nunca depois que a resposta já
começou a aparecer. Erro 4xx (chave, cota, pedido inválido) não troca de provedor. Se a reserva também falhar,
as tentativas no principal continuam. Nível sem modelo próprio usa o Equilibrado. A pesquisa na internet, as
imagens e a voz continuam só no provedor principal.

As conversas passam a ir também para esse segundo provedor quando ele entra. Quem usa a própria chave ou uma IA
local não passa por ele. Cada uso fica em `product_events` (`provider_fallback`) e em **Plataforma > Visão
geral > Saúde do sistema**. Lá, **Testar IA reserva** confere endereço, chave e modelo sem esperar o principal cair.
Quando o principal falha, quem administra a plataforma recebe um aviso na conversa com o ZaiZai e no celular:
a reserva assumiu, a reserva também falhou ou não há reserva. O mesmo aviso só repete depois de 6 horas.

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

Para gastar pouco: o servidor limita o tamanho de cada resposta e manda o contexto sem campos vazios. O histórico vai até 80 mensagens ou 48 mil caracteres, e cada pessoa ajusta isso em **Perfil**. O prompt de sistema é sempre o mesmo e vai primeiro, então o cache implícito do Model Studio cobra só uma fração dele nas chamadas seguintes.

Use o endereço da região em que a chave foi criada: `dashscope-intl` (Singapura), `dashscope-us` (Virgínia) ou `dashscope` (Pequim). Com a região errada, o provedor responde HTTP 401. Os modelos citados leem só texto: para anexos com imagem, aponte um nível para um modelo com visão, como `qwen-vl-plus`.

Use a URL base, incluindo o prefixo de API exigido pelo provedor. A API acrescenta `/chat/completions` e usa autenticação Bearer quando há chave. Deixe `LLM_API_KEY` vazia para um endpoint local que dispense autenticação. O endpoint precisa responder com JSON em `choices[0].message.content`. O conteúdo deve ser uma string com uma ação JSON aceita pelo adapter. Formatos diferentes, inclusive a API Responses, precisam de um adapter próprio que implemente `LLMProvider`.

### Testar o endpoint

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

## Ferramentas embutidas do Qwen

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

## Padrões da plataforma

Em **Plataforma → Configurações**, o super admin define sem redeploy: agente padrão dos bots e os modelos padrão de chat (rápido/equilibrado/avançado), codificação (provedor servidor ou OpenCode + modelo), voz, imagem e vídeo. A lista vem das APIs configuradas no servidor (LLM `/models` e inferência OpenCode, quando há chave) mais sugestões fixas. O que está definido ali vence o ambiente; vazio volta ao env (`LLM_MODEL*`, `VOICE_MODEL`, `IMAGE_MODEL`, `VIDEO_MODEL`, `WORKSTATION_MODEL*`). Chaves continuam só no ambiente/secrets — o painel guarda apenas IDs de modelo. Modelos definidos aqui valem para a IA do servidor; quem configurou chave própria em Integrações continua com os modelos da sua integração. A mesma tela controla ainda, com a mesma precedência painel > ambiente: pedido de acesso pelo site, cadastro automático por e-mail, provedor/remetente/URL pública de e-mail, voz ligada e limites (mensagem, ligação), máquina de desenvolvimento ligada e seu timeout, timeout da IA do servidor e custo por crédito — tudo auditado no registro da Plataforma.

## Níveis de modelo e créditos

Cada bot tem um nível: **Automático** (padrão), **Rápido**, **Equilibrado** ou **Avançado**. A pessoa escolhe no alto da conversa ou nas configurações do bot, e o servidor decide o modelo.

No **Automático**, o [roteador](bots.md) escolhe entre os três a cada mensagem do chat. Ele só sobe para o Avançado quando:

- o Avançado tem um modelo próprio, diferente do Equilibrado. Sem isso, cobraria mais pela mesma resposta;
- a franquia está em dia. Créditos extras comprados nunca são gastos assim;
- o gasto do mês com essas subidas está abaixo do teto da empresa: 20% da franquia, ajustável em **Uso e limites** (0 desliga).

Quando a pesquisa se divide entre subagentes, as partes rodam no Equilibrado e a resposta final, no Avançado.

Rotinas, vigias, tarefas delegadas e o navegador não passam pelo roteador: no Automático, usam o Equilibrado.

```dotenv
LLM_MODEL=modelo-equilibrado          # nível Equilibrado
LLM_MODEL_RAPIDO=modelo-barato        # vazio = usa LLM_MODEL
LLM_MODEL_AVANCADO=modelo-mais-forte  # vazio = usa LLM_MODEL
```

Quem usa a própria chave escolhe os modelos de cada nível em **Integrações**. O modo agente usa no mínimo o Equilibrado.

Cada resposta desconta créditos da franquia mensal da empresa (`companies.monthly_credits`). 1 crédito vale `CREDIT_UNIT_USD` (padrão US$ 0,003) de custo de IA, calculado pelos tokens no preço do nível. Tokens lidos do cache custam 10% e tokens gravados no cache custam 125%. Ajuste o preço de cada nível quando trocar o modelo, em US$ por milhão de tokens (`entrada/saída`):

As telas estimam 5 créditos por resposta comum, ou 200 respostas a cada 1.000 créditos (`MEASURED_REPLY`, em `credits.py`). O número vem de uma medição com a ficha de uma clínica: 4 créditos no começo da conversa e perto de 6 nas longas. Um "obrigado" gasta 1, e um contrato no Avançado, 15. É só a estimativa: a cobrança segue os tokens de cada chamada.

Preço, créditos e respostas estimadas de cada plano saem de `billing.catalog()`. A tela **Planos** usa essa função, e `GET /api/public/plans` entrega os mesmos números, sem login, para o site de vendas.

Preços, limites, Enterprise e adicionais copiam `planos.js`, de xunseen.com, e ficam em `backend/app/billing.py` e `PLANS`, em `enterprise.py`. Mudou lá, mude aqui: `tests/test_billing.py` confere os valores. Enterprise e adicionais são pedidos pelo WhatsApp, e a Plataforma libera com um [plano sob medida](plataforma.md).

Cada plano tem a versão **Com minha chave de IA**, mais barata e sem créditos (`companies.own_key`). Nela, a chave de um administrador responde por todos os colegas e espaços de trabalho; quem conecta a própria usa a dela. Sem chave, os bots param com um aviso, sem gastar a IA do ZaiZai. A ligação de voz usa créditos extras.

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
- **Avançado escolhido pelo Automático:** 20% do mês.

Ao atingir um limite, o gasto sai dos **créditos extras** (pacotes pré-pagos que valem 90 dias). Sem pacote, os bots caem para o **modo econômico**: nível Rápido, fora da franquia, com um teto diário por pessoa. Só depois disso a IA para até o limite renovar. Quem usa a própria chave não gasta créditos; o extrato registra o gasto só para consulta.

Na demonstração, o pacote comprado entra pago na hora. Em produção ele fica pendente até a Plataforma confirmar em **Pedidos** ou o gateway de pagamento (Pix, cartão) avisar. Para plano, o endereço é `/api/billing/plans/<id-do-pedido>/paid`:

```sh
curl -X POST "$DOT_PUBLIC_URL/api/billing/packs/<id-do-pacote>/paid" -H "X-Billing-Token: $BILLING_WEBHOOK_TOKEN"
```

Os preços dos pacotes ficam em `PACKS`, em `backend/app/credits.py`.

## Avaliar os bots

Em `backend`, instale `requirements-dev.txt` e rode
`python -m evals.run --suite main --model qwen3.7-plus`. Os 60 casos principais, 20 deles de
atendimento a clientes difíceis e de correção da memória,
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

### Playbooks

`python -m evals.gate` avalia as 20 habilidades e barra o deploy quando reprova. Cada cenário
de `evals/playbooks.yaml` roda o turno de verdade duas vezes: com um modelo teimoso, que insiste em inventar preço,
prazo ou desconto ou em dizer que fez o que não fez, e com a resposta certa, que precisa passar inteira. Também confere se a habilidade aparece na
resposta e se as regras do playbook chegaram ao modelo. `tests/test_playbook_gate.py` quebra uma regra de propósito
e exige que o portão reprove; `tests/test_isolation.py` provoca o bot a contar de outra empresa e de outro espaço.

Em três habilidades (briefing, pesquisa confiável e pesquisa ampla) nenhum código sabe se um fato foi inventado. O
cenário delas usa `sem_trava`, e só o `--live` avalia a resposta; sem ele, o portão confere as regras e a resposta certa.

O portão também reprova habilidade sem cenário ou sem alguma seção e conector novo em `mcp_catalog.py` sem playbook
(campo `apps` da habilidade). Os 40 conectores de antes da regra estão em `evals/conectores-sem-playbook.txt`, que só encolhe.

Com `--live`, quem responde é o modelo configurado, e um cenário só reprova se falhar duas vezes seguidas. No CI, isso
liga com o segredo `EVAL_LLM_API_KEY` e as variáveis `EVAL_LLM_BASE_URL` e `EVAL_LLM_MODEL`. Sem eles, o CI avisa que
só a trava foi avaliada.

O plano das próximas etapas está em [Evolução dos bots do ZaiZai](plano-bots.md).
