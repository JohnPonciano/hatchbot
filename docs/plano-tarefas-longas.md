# Tarefas longas no modo agente

> **Já entregue fora deste plano.** O navegador continua por até três trechos de 15 passos no mesmo
> processo, com anotações (`notes`) no checkpoint de leitura. O tempo de pausa não conta, e um job
> vivo não expira. O que segue pendente é sobreviver a reinício em tarefas que agem (`pending_effect`),
> esperar a pessoa (`waiting`) e o botão de continuar. As descrições de hoje abaixo são anteriores.

Proposta. Só a parte citada na nota acima está implementada.

## Objetivo

Uma tarefa de navegador deve continuar depois do 15º passo, de um reinício ou de uma
pergunta à pessoa, sem recomeçar do zero e sem repetir um envio.

Fora do escopo: vários navegadores para o mesmo bot, troca do motor de navegação e
tarefas longas de `dev` e `computer`.

## O que acontece hoje

| Situação | Comportamento | Onde |
|---|---|---|
| 15 passos ou 15 minutos | Encerra e apaga o `payload`. "Continuar" vira uma tarefa nova | `agent.py`, `drive` e `run` |
| Bot faz uma pergunta (`ask`) | Encerra da mesma forma. A resposta não volta para a tarefa | `agent.py`, `run` |
| Worker reinicia | Só a leitura (`read_only`) é retomada, uma vez. As demais terminam em erro | `jobs.py`, `_execute_inner` |
| Tarefa com mais de 30 minutos | Encerrada pela data de criação, incluindo tempo de fila e de pausa | `jobs.py`, `expire_stale_browse` |
| Pessoa assume o controle | A pausa consome os 15 minutos da tarefa e ocupa uma thread do worker | `agent.py`, `wait_while_paused` |
| Navegadores do plano ocupados | Encerra com "tente de novo" | `agent.py`, `drive` |

Já existe uma boa base: o checkpoint de leitura (`browse_checkpoint`), gravado na mesma
transação da cobrança, a fila no Postgres e o lock por bot. O desenho amplia essas peças.

## Desenho

A tarefa passa a ser uma sequência de **trechos**. Cada trecho usa os limites atuais
(15 passos, 15 minutos). Ao fim dele, a tarefa salva o progresso e volta para a fila, ou
espera a pessoa. A tarefa inteira tem limites próprios.

```
queued ──> running ──> finished
  ^           │
  │           ├── fim do trecho, com progresso ──> queued
  │           └── pergunta, crédito, envio incerto ──> waiting
  └────────────── pessoa responde ou continua ───────────┘
```

### Banco

Próxima migração disponível:

```sql
ALTER TABLE agent_jobs DROP CONSTRAINT agent_jobs_state_check;
ALTER TABLE agent_jobs ADD CONSTRAINT agent_jobs_state_check
    CHECK (state IN ('queued', 'running', 'waiting', 'finished'));
ALTER TABLE agent_jobs
    ADD COLUMN ready_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    ADD COLUMN touched_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    ADD COLUMN wait_reason text
        CHECK (wait_reason IN ('ask', 'credits', 'steps', 'uncertain'));
CREATE INDEX agent_jobs_ready ON agent_jobs (ready_at, id)
    WHERE state IN ('queued', 'running');
```

- `process_one` busca só `queued` e `running` com `ready_at <= clock_timestamp()`, em
  ordem de `ready_at, id`. Se continuasse por `id`, a tarefa longa voltaria sempre para
  a frente da fila.
- `running` continua entre os candidatos: é assim que uma tarefa órfã é encontrada. O
  advisory lock impede que uma tarefa viva seja executada duas vezes.
- `touched_at` muda a cada passo e a cada volta do laço de pausa. `expire_stale_browse`
  usa essa coluna, só em `running`. Fila e espera deixam de contar.

### Checkpoint

Fica em `payload.browse_checkpoint` e vale para todas as navegações:

```json
{
  "version": 2,
  "thought": 22,
  "segment": 2,
  "spent": "31.40",
  "url": "https://exemplo.com/pedidos?p=3",
  "notes": ["Pedido 1042: atrasado, 3 dias"],
  "pages": [],
  "steps": ["Abrindo exemplo.com"],
  "pending_effect": null,
  "answers": [{"question": "Qual filial?", "answer": "Campinas"}]
}
```

`notes` é a memória da tarefa. Hoje o modelo recebe os 8 últimos passos e até 6 páginas,
o que não basta para 60 passos. `BrowseStep` ganha um campo opcional `note` (até 300
caracteres), com no máximo 40 notas por tarefa. As notas vêm de páginas: entram no prompt
como dado, nunca como instrução. Quando a lista encher, o modelo deve concluir com o que tem.

### Nunca repetir um envio

É a regra mais importante. Antes de qualquer ação que possa ter efeito externo:

1. Gravar `pending_effect` com a ação, a URL e o horário, e fazer commit.
2. Executar a ação no navegador.
3. Limpar `pending_effect` na mesma transação que registra o passo.

Se a tarefa voltar com `pending_effect` preenchido, não sabemos se a ação aconteceu. Ela
vai para `waiting/uncertain` e pergunta: "Eu ia enviar X quando fui interrompido. Confira
se saiu." As opções são **Já foi**, **Pode tentar de novo** e **Encerrar**.

Efeito é tudo que não for navegar, rolar, esperar, olhar ou um clique aprovado por
`reads()`. É a mesma régua de `requires_handoff` sem autonomia, exceto por teclas de
navegação. Usar só `sends()` deixaria passar "Comprar" e "Excluir". Um erro ou timeout em
`agent_act` também mantém `pending_effect`.

A autonomia é relida antes de cada ação, como hoje. Revogar no meio da tarefa vale na hora.

### Fim do trecho

| Condição | Destino |
|---|---|
| Página nova ou nota nova no trecho, dentro dos limites | `queued`, `ready_at = agora` |
| Trecho sem progresso | `finished`, com entrega parcial |
| Pergunta, login ou captcha | `waiting/ask` |
| Teto de créditos da tarefa, ou limite da empresa | `waiting/credits` |
| Total de passos da tarefa | `waiting/steps` |
| Navegadores do plano ocupados | `queued`, `ready_at = agora + 30 s` |

Não trocar de trecho com um formulário em preenchimento: se a última ação foi digitar,
seguir por até 5 passos extras. O navegador ocioso fecha em 120 segundos, e o perfil
preserva o login, mas não o que estava digitado.

Ao retomar, usar a página que estiver aberta se a URL for a do checkpoint. Caso contrário,
navegar para `checkpoint.url`, não para `start_url`.

### Limites

| Limite | Valor inicial |
|---|---|
| Passos por trecho | 15 |
| Tempo ativo por trecho, sem contar pausas | 15 min |
| Passos por tarefa | 60 |
| Créditos por tarefa | `agent_task_cap` da empresa (padrão 150), somando todos os trechos |
| Espera pela pessoa | 72 h, depois encerra com o parcial |

O limite de passos protege quem usa chave própria, porque nesse caso não há teto de
créditos. Os trechos não contam como tarefas novas em `agent_tasks_daily`. **Continuar**
em `credits` ou `steps` libera mais um teto igual e exige clique. A tarefa nunca volta a
gastar sozinha quando o limite da empresa renova.

### API e tela

`POST /api/agent-jobs/{id}/resume`, com `{"action": "answer" | "continue" | "done" | "retry" | "stop", "text": "..."}`:

- filtra por empresa e usuário e responde 404 para tarefa de outra pessoa;
- só altera se o estado ainda for `waiting`, em um único `UPDATE`. Clique duplo recebe 409;
- `done` e `retry` valem apenas para `uncertain`.

O card ganha o estado `waiting`: mostra o motivo, um campo para responder e os botões
**Continuar** e **Encerrar**. O progresso aparece como "Passo 22 de até 60". Uma pergunta
também dispara push.

### O que mais precisa mudar

- `chat_state`: `waiting` não conta como `browsing`, senão a tela parece ocupada por dias.
- `cancel_chat_jobs` e `stop_bot_browse`: já alcançam `waiting`, por usarem
  `state <> 'finished'`. Cobrir com teste.
- `routines.start`: uma rotina em espera bloquearia as próximas execuções. Rotinas e
  delegações continuam por trechos, mas ao precisar da pessoa encerram com o parcial.
- Mover conversa: a tarefa em `waiting` bloqueia com 409. A mensagem deve pedir para
  encerrar ou continuar a tarefa.
- `Run.run`: publicar o resultado só se o job ainda não estiver `finished`. Hoje uma
  tarefa expirada durante a execução pode publicar duas mensagens.
- O checkpoint contém trechos de páginas privadas. Apagar ao concluir, parar ou expirar.

## Entregas

**1. Base segura.** Migração, ordem da fila, `touched_at`, pausa fora do orçamento de
tempo, checkpoint em toda navegação e `pending_effect`. Já resolve reinícios.

**2. Continuação automática.** Trechos, `note`, limites por tarefa e retomada pela URL.

**3. Espera pela pessoa.** Estado `waiting`, endpoint, card e push.

**4. Liberar a thread durante a pausa.** Pausa longa vira `waiting`. Só vale a pena se as
threads do worker (2 por padrão) virarem gargalo.

As entregas 1 e 2 ficam atrás de `AGENT_LONG_TASKS`, desligada por padrão.

## Testes de aceite

1. Worker cai no passo 22 de uma leitura: retoma no 23, com notas e gasto preservados.
2. Worker cai entre a gravação de `pending_effect` e a resposta do navegador: a ação não
   é executada de novo e a pessoa é consultada.
3. Duas tarefas longas de bots diferentes com um worker: os trechos se alternam.
4. Pausa de 14 minutos: a tarefa mantém o tempo que tinha.
5. Tarefa ativa por 45 minutos não expira. Tarefa sem contato por 30 minutos expira.
6. Dois cliques em **Continuar**: uma retomada e um 409.
7. O gasto somado dos trechos respeita o teto da tarefa.
8. Parar durante a espera encerra, apaga o checkpoint e não publica resultado depois.
9. Autonomia revogada entre trechos bloqueia o próximo envio.
10. Trecho sem página nem nota nova encerra com o parcial.

## Como medir

Comparar com a flag desligada e ligada, no mesmo conjunto de tarefas: taxa de conclusão,
créditos por tarefa concluída, tarefas encerradas por falta de progresso e envios
duplicados. O último precisa ser zero.
