# Modo agente

O bot usa o próprio navegador para cumprir um pedido e mostra cada passo em um card.

## Partes

- `agente-card`: o pedido cria um card e o `agent-worker` pega o job.
- `agente-fim`: o card sai de `running` e o job termina como `finished`.
- `agente-controle`: `Assumir controle` pausa e `Parar` encerra.
- `agente-mensagem`: no WhatsApp, o cartão mostra a conversa e o texto. Aprovado, envia uma vez e confirma.

## Como chegar

- Conversa de um bot → `Adicionar fotos, arquivos e plugins` → marque um plugin, como
  `WhatsApp` → envie um pedido. O modo agente já vem ligado para bots.

## Como verificar

Suba com `dot.py up --browser` e rode `drive.cjs agent`. A jornada cria um bot, faz o pedido,
espera o card terminar e confere `agent_jobs`. Ela imprime o estado final.

- `done` ou `ask`: a página abriu.
- `limit`: a página não carregou conteúdo, o normal sem saída para a internet. Prova a fila,
  o worker e o serviço de navegador, mas não a leitura de um site.
- `error`: reprova.

`agente-mensagem` não tem jornada, porque o app local não tem uma conta do WhatsApp. O caminho na tela é testado em
`browser/tests/test_whatsapp.py`, contra uma página falsa, e as decisões em `backend/tests/test_whatsapp_send.py`. O teste com
conta de verdade está em `docs/whatsapp-teste-real.md`.

`agente-controle` não tem jornada. O teste mais próximo é
`test_taking_control_pauses_and_stop_ends_the_agent`.

## Armadilhas

- Com o `mock`, é o plugin que dispara o navegador. Uma URL solta no texto só recebe conversa.
- O serviço bloqueia endereços internos. Um site em `127.0.0.1` não serve de alvo.
- Sem `--browser`, o card termina em `error`.
- Rode `dot.py doctor` no fim. Já houve transação presa que só aparecia no log do `agent-worker`.
