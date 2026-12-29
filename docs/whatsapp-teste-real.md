# Teste do envio com um WhatsApp de verdade

Os testes automáticos usam uma página falsa. Este roteiro confere o que só uma conta real mostra. Repita quando o bot avisar que
"o WhatsApp Web mudou".

## O que precisa

- Um número de teste, que não seja o da empresa.
- Dois contatos salvos com nomes parecidos, como "Teste Maria Silva" e "Teste Maria Souza", de pessoas que saibam do teste.
- Um terceiro contato com emoji no nome.
- Um bot no nível **Pergunta antes**, com o WhatsApp conectado pelo QR code.

## Passos

| # | Peça ao bot | Tem que acontecer |
|---|---|---|
| 1 | "Mande 'Oi, é um teste' para Teste Maria Silva" | O cartão mostra o nome completo. Nada sai antes da aprovação |
| 2 | Aprove | Chega uma mensagem só. O passo diz "Enviado para Teste Maria Silva às HH:MM" |
| 3 | "Mande 'Oi' para Teste Maria" | Pergunta qual das duas. Nada é enviado |
| 4 | Um texto com três linhas, emoji e *negrito* | Chega num balão só, com as três linhas |
| 5 | Uma mensagem para o contato com emoji no nome | Acha, envia e confirma |
| 6 | Uma mensagem para alguém longe na lista | Acha pela busca |
| 7 | Uma mensagem para um nome que não existe | Diz que não achou e pergunta como aparece |
| 8 | Aprove e toque em **Assumir controle** na mesma hora | Se ainda não saiu, espera você devolver |
| 9 | Desconecte o aparelho pelo celular e peça outra mensagem | Pede o QR code |
| 10 | Peça uma mensagem com a internet do celular desligada | Confirma normalmente ou diz que não foi entregue. Nunca envia duas |
| 11 | Edite o texto no cartão e aprove | Chega o texto editado, e o registro mostra o mesmo texto |
| 12 | Aprove e desconecte o aparelho antes de sair | "Não enviada" com o motivo. Ao reconectar, pede nova aprovação e não chega em dobro |
| 13 | Abra Aprovações → Mensagens a clientes | Cada envio com quem aprovou, texto, pessoa, hora e resultado |
| 14 | Em **Clientes**, crie "Chamar de volta" para Teste Maria Silva, das 9h às 18h, com a última mensagem sendo sua | Chega o cartão de aprovação. Aprovado, sai uma mensagem só |
| 15 | Crie outro, para outro contato. Antes de aprovar, responda pelo celular dele. Depois aprove | Nada é enviado. O bot diz que a pessoa respondeu |
| 16 | Repita o 15 respondendo "não me mande mais mensagem" | Para, e **Clientes** mostra "Pediu para parar" |

## Anote

- Data, passo que falhou e a captura que o bot anexou.
- Se disse "não consegui confirmar", olhe no celular se a mensagem saiu. Se saiu, o balão mudou: ajuste `BUBBLES_JS` em
  `browser/whatsapp.py`.
- Se não achou a busca, o nome no topo, o campo ou o botão, ajuste `parts` no mesmo arquivo e atualize a página falsa em
  `browser/tests/fixtures/whatsapp.html`.

## Resultado

Ainda não executado com uma conta de verdade.
