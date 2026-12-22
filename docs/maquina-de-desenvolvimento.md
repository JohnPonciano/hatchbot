# Máquina de desenvolvimento

Um ambiente Linux por bot para escrever código.

Com a IA do servidor configurada, todo bot já tem uma máquina: a pasta de trabalho da empresa (um git local, sem GitHub), onde o agente padrão cria e altera arquivos com a mesma chave do servidor (`LLM_MODEL_CODE`, padrão `qwen3-coder-plus` no Alibaba). O padrão é o **OpenCode**; o operador troca com `WORKSTATION_DEFAULT_AGENT=qwen` no ambiente, e cada bot pode escolher o seu nas configurações. Para programar num repositório do GitHub, configure a máquina do bot. Em produção, troque `WORKSTATION_TOKEN` por um segredo longo.

## Ligar a um repositório

Um bot pode ter um computador de desenvolvimento: um ambiente Linux com git, Node 22,
Python 3, ripgrep e os agentes [OpenCode](https://opencode.ai/docs),
[Claude Code](https://docs.anthropic.com/en/docs/claude-code),
[Codex](https://github.com/openai/codex) e [Qwen Code](https://github.com/QwenLM/qwen-code)
(versões pinadas no `workstation/Dockerfile`). OpenCode e Qwen Code falam com a API
compatível com OpenAI do servidor (Alibaba por padrão): a config gerada por bot usa a
chave só por variável de ambiente e nega `git push` — quem sobe código é o manager,
depois da aprovação. O serviço `workstation` sobe junto com o resto
(`docker compose up --build -d`). Para desligar, deixe `WORKSTATION_URL=` vazio.

Defina também `WORKSTATION_TOKEN` com um valor aleatório.

> **Sem tela hoje.** As configurações do bot não mostram mais a seção para ligar um repositório do GitHub. Só dá para
> configurar pela API: `POST /api/bots/{id}/machine`. A pasta de trabalho padrão funciona sem isso.

Para usar um repositório, informe:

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
4. Pergunta antes de subir, a não ser que o bot esteja em **Faz tudo**: **Subir para dev**, **Só enviar a branch** (para você
   abrir um PR) ou **Manter na máquina**. Nos outros níveis, nada vai para o GitHub sem esse OK.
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
