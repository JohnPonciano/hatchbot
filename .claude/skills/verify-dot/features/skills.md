# Habilidades

Passos a passo do ZaiZai que o bot segue sozinho quando o pedido combina.

## Partes

- `skills-resposta`: `Feito nesta resposta` mostra a habilidade usada, como `Habilidade: Montar orçamento`. A fixada aparece em toda resposta do bot, com `(sempre ligada)`.
- `skills-bot`: nas configurações do bot, em `Instruções`, dois grupos que abrem e até 3 fixas.
- `skills-marketplace`: todas, em `Vendas e atendimento` e `Trabalho do dia a dia`.

## Como chegar

- Peça algo óbvio, como `Monta um orçamento de duas portas para o João`.
- Menu da conta → `Marketplace` → `Habilidades`.

## Como verificar

`drive.cjs skills` faz o pedido à ZaiZai, fixa uma habilidade num bot, confere no banco e conta as do Marketplace.
Depois monta um agente com `Cliente achou caro`, recarrega, confere que ela abre marcada e manda duas mensagens de cliente (achou caro e boleto atrasado).

## Armadilhas

- A IA simulada não segue o passo a passo nem abre habilidade sozinha. A escolha do modelo e as frases que
  trazem cada uma ficam em `backend/tests/test_skill_library.py`.
- "Enviei" ou "marquei" sem nenhuma ação rodar também volta. `backend/tests/test_done.py` cobre os casos.
- Preço inventado que volta para o bot reescrever não aparece com a IA simulada: está nos testes e em `backend/evals`.
- Um bot com habilidade fixa abre o painel já com o grupo dela aberto.
