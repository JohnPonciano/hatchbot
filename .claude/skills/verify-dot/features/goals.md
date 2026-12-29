# Metas e avisos

Aonde a pessoa quer chegar, o número de hoje e quando a equipe pode chamá-la.

## Partes

- `goal-proposal`: cartão no chat com `Criar meta`, `Ajustar` e `Agora não`. Nada existe antes do toque.
- `goals-page`: menu da conta → `Metas`. Ritmo, fonte, próximo passo, `Atualizar número`, `Editar`, `Apagar`.
- `notice-card`: aviso no chat, com o motivo e `Agora não`.
- `notice-settings`: `Perfil → Avisos`. Cada mudança já fica salva.

## Como verificar

`drive.cjs goals` cria uma meta pelo cartão e outra pela tela, atualiza o número, adia um aviso, muda um
ajuste e traz memória de outra IA. O horário, o limite de um por dia e a conferência semanal são de
`backend/tests/test_notices.py` e `test_goals.py`.

## Armadilhas

- A IA simulada propõe com `usa meta propor title=… target=… due=AAAA-MM-DD`, sem espaço nos valores.
- As ferramentas só aparecem quando a mensagem fala de meta, objetivo ou aviso.
- O worker olha os avisos a cada 5 minutos, das 9h às 18h, de segunda a sábado. Na empresa de demonstração, só com o modo demo.
