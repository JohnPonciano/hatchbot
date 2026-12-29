# Caixa de aprovações

Uma fila com tudo que os bots prepararam e só fazem depois do OK. Junta os bots da pessoa e os
espaços de que ela participa. Quem está com o bot parado ou com um alerta urgente vem primeiro.

## Partes

- `fila`: um cartão por pedido, com o bot, o canal, há quanto tempo espera e o texto pronto.
- `decidir`: `Aprovar`, `Editar` e `Recusar`. A decisão é a mesma do cartão no chat.
- `alerta`: rascunho de um vigia. O bot não envia: `Copiar resposta` copia e marca como resolvido.
- `sugestão`: rotina, vigia ou checagem que o bot propôs. Só começa depois do OK.
- `treino`: resposta para um [cliente de teste](practice.md). Aprovar não envia nada.
- `mensagens`: "Mensagens a clientes", com o estado de cada envio, o texto, quem aprovou, quando e o motivo da falha.
- `vazia`: "Nada esperando você" e o botão para treinar.

## Permissão por contato

No cartão de uma ferramenta conectada com um único destinatário aparece `Sempre para <contato>`. Sem jornada:
`backend/tests/test_recipient_rule.py` cobre do cartão ao envio.

## Como chegar

- Menu da conta, no rodapé da lateral → `Aprovações`. A contagem aparece também ao lado do nome, com o menu fechado.
- Aviso no celular, que abre `/?page=approvals&item=<id>` com o pedido no topo.

## Como verificar

`drive.cjs approvals` monta quatro pedidos em largura de celular, edita um, recusa outro, aprova os
outros dois, um deles uma rotina, e confere no banco.

`drive.cjs sends` aprova uma mensagem sem conta conectada: nada sai, e a tela diz "Não enviada" com o motivo.
O envio que chega ao cliente está em `docs/whatsapp-teste-real.md`.

Sem jornada: o aviso no celular, a segunda pessoa decidindo o mesmo pedido e o texto editado
digitado no navegador. `backend/tests/test_inbox.py` cobre as regras.

## Armadilhas

- `Editar` só aparece quando o texto vai para o cliente.
- Rotina e vigia sugeridos saem da fila depois de 7 dias. O cartão continua no chat.
- A contagem vem da consulta de 4 em 4 segundos do app.
