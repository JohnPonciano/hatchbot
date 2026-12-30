# Conectar e autorizar no chat

O bot pede o que falta em um cartão, e a tarefa continua sozinha depois do toque.

## Partes

- `acesso-servico`: falta um serviço do Google, uma ferramenta do catálogo ou um servidor MCP. `Conectar e continuar` libera
  só aquele bot, ou abre o login do serviço quando a conta ainda não está conectada.
- `acesso-navegador`: o navegador parou antes de uma ação externa (`Permitir nesta tarefa`,
  `Sempre permitir`; num app de mensagem, `Aprovar este texto` ou `Permitir só este passo`), de pagar ou apagar (`Confirmar e continuar`) ou num login.
- `acesso-login`: o site pede conta. O cartão tem usuário e senha (`Entrar e continuar`); `Entrar pelo navegador` leva ao
  caminho manual (`Já entrei, continuar`). A senha vai para o cofre e nunca para a conversa.
- `acesso-cartao`: com o navegador aberto, um formulário de login fecha o navegador e põe o cartão `Entrar na conta` no chat:
  `Entrar`, `Entrar como <usuário>` se já está no cofre, `Confirmar código` quando o site manda um, `Abrir o site` ou `Agora não`.
  Pelo site, no celular, tocar num campo mostra a barra que abre o teclado.
- `acesso-cofre`: `Perfil` → `Cofre de logins` lista e apaga os logins de todos os bots.
- `acesso-chave`: ferramenta que conecta por chave (GitHub) ou servidor MCP novo. A chave é digitada no cartão.
- `acesso-inicio`: a primeira mensagem do bot pede o que falta para o trabalho dele: WhatsApp e ficha, agenda ou planilhas.
- `acesso-recusa`: `Agora não` e `Parar` encerram sem liberar nada.

## Como chegar

- Conversa de um bot. O cartão aparece quando o pedido precisa do acesso.

## Como verificar

`drive.cjs access` cria um bot como Bruno e pede o Gmail duas vezes: sem conta, confere a ida ao
Google; com uma conta gravada no banco, confere `Liberado`, o acesso só daquele bot e a tarefa
terminada.

`drive.cjs start` cria bots como Bruno, confere o pedido inicial, preenche um cartão de login gravado no banco, procura a
senha nas mensagens e apaga o login em `Configurações do bot` → `Ferramentas`. O preenchimento no site de verdade é testado
em `browser/tests/test_site_login.py`.

`drive.cjs vault` (com `dot.py up --browser`) faz `acesso-cartao` e `acesso-cofre` num iPhone emulado: senha recusada, senha certa,
código pela barra e um toque da segunda vez. O site é servido dentro do Chromium do bot.

`acesso-navegador` e `acesso-recusa` não têm jornada, porque o `mock` só navega e rola. Os testes
estão em `backend/tests/test_access.py`, `test_send_guard.py`, `test_site_logins.py` e `test_first_steps.py`.

## Armadilhas

- Com o `mock`, o pedido sai de `pedir acesso service=gmail why=motivo`.
- O login de verdade no Google não funciona aqui: as credenciais do `dot.py` são falsas.
- Com um pedido aberto, o botão do bot na lateral se chama `Precisa de você <nome>`.
