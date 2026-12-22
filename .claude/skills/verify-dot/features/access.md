# Conectar e autorizar no chat

O bot pede o que falta em um cartão, e a tarefa continua sozinha depois do toque.

## Partes

- `acesso-servico`: falta um serviço do Google, uma ferramenta do catálogo ou um servidor MCP. `Conectar e continuar` libera
  só aquele bot, ou abre o login do serviço quando a conta ainda não está conectada.
- `acesso-navegador`: o navegador parou antes de uma ação externa (`Permitir nesta tarefa`,
  `Sempre permitir`), de pagar ou apagar (`Confirmar e continuar`) ou num login (`Já entrei, continuar`).
- `acesso-recusa`: `Agora não` e `Parar` encerram sem liberar nada.

## Como chegar

- Conversa de um bot. O cartão aparece quando o pedido precisa do acesso.

## Como verificar

`drive.cjs access` cria um bot como Bruno e pede o Gmail duas vezes: sem conta, confere a ida ao
Google; com uma conta gravada no banco, confere `Liberado`, o acesso só daquele bot e a tarefa
terminada.

`acesso-navegador` e `acesso-recusa` não têm jornada, porque o `mock` só navega e rola. Os testes
estão em `backend/tests/test_access.py`.

## Armadilhas

- Com o `mock`, o pedido sai de `pedir acesso service=gmail why=motivo`.
- O login de verdade no Google não funciona aqui: as credenciais do `dot.py` são falsas.
- Com um pedido aberto, o botão do bot na lateral se chama `Precisa de você <nome>`.
