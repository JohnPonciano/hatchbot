# Memória

O que os bots lembram da pessoa e como um fato novo corrige um antigo.

## Partes

- `memory-card`: cartão no chat. `Guardar na memória` para fato novo, `Corrigir a memória` com `Antes` e `Agora` para troca.
- `memory-list`: `Perfil → O que os bots lembram`, com apagar um ou tudo.
- `memory-import`: `Trazer de outra IA`, na mesma tela. Copiar o pedido, colar a resposta, marcar o que entra. `drive.cjs goals` percorre.

## Como verificar

`drive.cjs memory` guarda um fato, recusa uma troca, aceita outra e confere no banco que só o novo ficou.

## Armadilhas

- "Lembra que…" e "anota aí" valem na hora, sem cartão. O resto pede OK.
- A IA simulada só troca com a frase `troca o item 1 da memória por …`. O item 1 é o mais novo.
