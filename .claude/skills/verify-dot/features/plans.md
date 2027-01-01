# Planos e créditos extras

A empresa vê os planos nas duas versões do site (com IA inclusa ou com a própria chave), escolhe, confirma e paga pelo link. O plano e os créditos só mudam com o pagamento confirmado.

## Partes

- `planos-cartoes`: Personal, Starter e Equipe, com o atual marcado.
- `planos-versao`: `Com IA inclusa` e `Com minha chave de IA`, com outro preço e sem créditos.
- `planos-enterprise` e `planos-adicionais`: preço e botão para o WhatsApp. A Plataforma libera depois da conversa.
- `planos-teste`: dias que faltam, na página e em um botão no rodapé da lateral.
- `planos-confirmar`: valor, o que inclui e forma de pagamento. Sem `Confirmar pedido`, nada é criado.
- `planos-pedido`: `Aguardando pagamento`, link e `Cancelar pedido`.
- `planos-proposta`: o plano sob medida da empresa, com `Aceitar proposta` ou `Renovar`.
- `ficha-plano`: em Plataforma → `Empresas` → `Ficha`, plano fixo com extras ou sob medida, com `Enviar proposta`, `Aplicar agora` e `Retirar proposta`.
- `planos-pix`: com o Pix do C6 ligado, QR code e código no pedido. A tela percebe o pagamento sozinha.
- `pedidos-banco` e `pedidos-conferir`: em Plataforma → `Pedidos`, a situação do banco e o Pix que entrou sem liberar nada.
- `creditos-extras`: a mesma confirmação em `Uso e limites`.
- `pedidos`: em Plataforma → `Pedidos`, confirmar o pagamento e guardar o link de cada item.

## Como chegar

- Menu da conta → `Planos`, ou o botão do teste grátis.

## Como verificar

`drive.cjs plans` escolhe, volta, confirma e cancela um plano, confere créditos e libera pela Plataforma.

`drive.cjs offer` propõe um plano sob medida, aceita pela empresa e confirma o pagamento. As regras estão em `backend/tests/test_custom_plans.py`.

`drive.cjs pix` simula no banco de dados o código, o pagamento e a falha. O C6 de verdade não entra. As regras estão em `backend/tests/test_pix.py`.

Sem jornada: um pagamento de verdade. As regras estão em `backend/tests/test_billing.py`.

## Armadilhas

- Os preços copiam `planos.js`, de xunseen.com. A estimativa de respostas não: ela segue o gasto medido no app.
- No plano com chave própria, sem chave conectada os bots param. A chave de um administrador vale para a empresa toda.
- Só quem administra a empresa pede e cancela.
- Na demonstração, `ana@demo.local` compra créditos já pagos.
