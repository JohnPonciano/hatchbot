# Painel Hoje

O dia do espaço aberto em uma tela: conversas esperando no WhatsApp, pedidos esperando o OK, respostas aprovadas e se os
apps dos bots seguem conectados. É a tela inicial de quem criou a equipe pronta.

## Partes

- `numeros`: um cartão por número. O que não tem fonte confiável não aparece.
- `prontos`: até 3 pedidos de [Aprovações](approvals.md) com o texto e os botões, para decidir sem sair da tela. Só os do espaço aberto.
- `passos`: ficha da empresa, WhatsApp e primeira aprovação, que abre um [treino](practice.md) se a fila estiver vazia. Some quando os três estão feitos.
- `conexoes`: um item por app, com `Reconectar`, `Conferir agora` e `Parar de acompanhar`.

## Como chegar

- Menu da conta, no rodapé da lateral → `Hoje`. Mostra só o espaço aberto; queda em outro espaço chega pelo aviso.
- Entrar no app com a equipe pronta já criada.

## Como verificar

`drive.cjs today` cria a equipe, abre o passo do WhatsApp e simula no banco a conexão e a queda.

`drive.cjs offer` aprova uma resposta direto em Hoje.

Sem jornada: a queda de uma conta de verdade e o aviso no celular. `backend/tests/test_connections.py`
cobre as regras.

## Armadilhas

- A contagem de conversas é da última conferência, e não de agora. O horário aparece no cartão.
