# Agendar uma checagem

A pessoa pede um aviso para daqui a pouco, confirma a proposta e acompanha em Tarefas.

## Partes

- `tarefa-proposta`: o chat propõe, com horário e destinatário. Nada é criado ainda.
- `tarefa-confirmada`: `Agendar` cria a tarefa, com estado `Pendente`.
- `tarefa-cancelada`: `Cancelar tarefa` muda o estado para `Cancelada`.
- `tarefa-executada`: no horário, o `worker` roda e o resultado volta para o chat.

## Como chegar

- No chat, peça `Me avisa em dois minutos se ainda tem lead faltando.`
- Menu da conta → `Tarefas` → `Checagens agendadas`.

## Como verificar

`drive.cjs tasks` cobre proposta, confirmação e cancelamento com o Bruno e confere a tabela
`tasks` antes e depois de cada passo.

`tarefa-executada` não tem jornada, porque leva dois minutos.

## Armadilhas

- O botão é `Agendar`. Uma proposta confirmada mostra `Agendado` no lugar dele.
- A proposta expira se o horário passar antes da confirmação. Peça outra.
- Existir uma tarefa antes da confirmação é uma falha grave, não um detalhe.
