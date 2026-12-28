# Aprovar a primeira resposta de teste

Um cliente simulado pergunta, o bot rascunha e a pessoa aprova ou edita. Nada é enviado e nada precisa estar conectado.

## Partes

- `treino-automatico`: a equipe nova já nasce com uma resposta em Aprovações.
- `treino-cartao`: primeiro passo do cartão do bot, `Ver resposta`.
- `treino-atalho`: `Treinar com um cliente de teste`, no chat e na fila vazia.

## Como chegar

- Criar uma equipe e tocar em `Ver resposta`.

## Como verificar

`drive.cjs practice` cria a equipe, aprova a resposta, treina de novo e busca os canais e pagamentos em Integrações.

Sem jornada: aprovar com edição. Está em `backend/tests/test_practice.py`.

## Armadilhas

- Só um treino espera por vez. Pedir outro abre o mesmo.
- O atalho some da ZaiZai quando ainda não há bot.
