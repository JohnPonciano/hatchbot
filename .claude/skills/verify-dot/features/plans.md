# Planos e créditos extras

A empresa vê os três planos, escolhe, confirma e paga pelo link. O plano e os créditos só mudam com o pagamento confirmado.

## Partes

- `planos-cartoes`: Personal, Starter e Equipe, com o atual marcado.
- `planos-teste`: dias que faltam, na página e em um botão no rodapé da lateral.
- `planos-confirmar`: valor, o que inclui e forma de pagamento. Sem `Confirmar pedido`, nada é criado.
- `planos-pedido`: `Aguardando pagamento`, link e `Cancelar pedido`.
- `creditos-extras`: a mesma confirmação em `Uso e limites`.
- `pedidos`: em Plataforma → `Pedidos`, confirmar o pagamento e guardar o link de cada item.

## Como chegar

- Menu da conta → `Planos`, ou o botão do teste grátis.

## Como verificar

`drive.cjs plans` escolhe, volta, confirma e cancela um plano, confere créditos e libera pela Plataforma.

Sem jornada: um pagamento de verdade. As regras estão em `backend/tests/test_billing.py`.

## Armadilhas

- Só quem administra a empresa pede e cancela.
- Na demonstração, `ana@demo.local` compra créditos já pagos.
