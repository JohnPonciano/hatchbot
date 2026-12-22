# Entrar e sair

A pessoa entra com e-mail e senha e volta para a tela de entrada ao sair.

## Partes

- `login-ok`: senha certa abre a conversa com a ZaiZai.
- `login-recusado`: senha errada mostra um alerta e mantém a pessoa na tela.
- `sair`: encerra a sessão. Recarregar não volta para dentro.

## Como chegar

- Abra `/` sem sessão e preencha `E-mail` e `Senha`.
- Na demonstração, os botões com os e-mails preenchem o formulário.
- Para sair: menu da conta → `Sair`.

## Como verificar

`drive.cjs login` cobre as três partes com o Bruno.

- A sessão vale 30 dias a partir da última vez que o app abriu.
- Entrou: existe a região `Bots e atalhos` e o nome da empresa certa no rodapé.
- Recusou: alerta dentro do formulário.
- Saiu: título `Entre no seu espaço`, inclusive depois de recarregar.

Sem jornada: `Cadastrar`, `Esqueci minha senha`, convite, senha temporária e a escolha de
empresa para um e-mail que existe em mais de uma.

## Armadilhas

- `GET /api/me` responde 401 antes de entrar. É esperado.
- Muitas tentativas erradas seguidas bloqueiam o login por um tempo. Não repita em laço.
- `Entrar` é a aba. O botão que envia é `Entrar no ZaiZai`.
