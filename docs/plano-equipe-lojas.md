# Equipe para lojas que vendem pelo WhatsApp

No app desde dezembro de 2026, para quem é do ramo de loja. As instruções completas ficam em
`backend/app/store_team.py`. Bots criados antes disso não mudam.

Os três usam a ficha da empresa, que já vai em toda conversa. Por isso os textos não repetem preço,
horário nem regra de troca: mudou na ficha, mudou para todos.

## Lia: atendimento

Foco em mensagens, tom amigável, WhatsApp. Diz quem espera há mais tempo, rascunha as respostas com a ficha e
leva a conversa para o pedido. Nunca diz que um pagamento caiu.

## Téo: vendas paradas

Foco em vendas, tom direto. Acha quem pediu preço, recebeu resposta e sumiu, e rascunha um retorno para cada um.
Nunca inventa desconto.

## Bia: pedidos e pós-venda

Foco em acompanhamento, tom amigável. Separa pedidos para enviar, a caminho, atrasados e trocas abertas, e cuida do
pós-venda.

## Como cada um deve responder

Exemplos escritos à mão para mostrar o alvo. Não são respostas geradas pela IA. Ficha imaginada: vestido
midi a R$ 159, entrega de R$ 12 no centro, troca em até 7 dias com etiqueta.

| Situação | Resposta esperada |
|---|---|
| **Lia.** "Oi, quanto tá o vestido midi? Entrega no centro?" | "Oi! O midi está R$ 159, e a entrega no centro sai R$ 12. Qual tamanho você usa?" |
| **Lia.** "Tem o verde no M?" (a ficha não fala de estoque) | "Vou confirmar o verde no M e já te respondo!" E para você: "Tem o midi verde no M?" |
| **Lia.** "Mandei o Pix, segue o comprovante" | "Recebi o comprovante, obrigada! Assim que o pagamento for conferido, eu te aviso." E pede para você olhar o banco. |
| **Téo.** Cliente viu o preço do midi e sumiu há 3 dias | "Oi, Carla! Sobre o vestido midi: ficou alguma dúvida de tamanho? Se quiser, te passo as medidas." |
| **Bia.** "Ficou apertado, dá pra trocar?" no 3º dia | "Claro! A troca vai até 7 dias, com a etiqueta. Ela ainda está na peça? Me diz também qual tamanho você quer." |

## Rotinas sugeridas

Quando o WhatsApp do bot conecta pela primeira vez, a sugestão aparece na conversa e em **Aprovações**. Nenhuma começa
sem o OK, e cada execução gasta créditos.

| Bot | Quando | O que faz |
|---|---|---|
| Lia | todo dia, 8h | Quem ficou sem resposta desde ontem, com os rascunhos |
| Téo | todo dia, 10h | Vendas paradas e os retornos do dia |
| Bia | todo dia, 16h | Pedidos atrasados e trocas abertas |

## O que foi decidido

1. **Só a Lia conecta o WhatsApp no primeiro dia.** Cada bot tem o próprio navegador, então cada um pede um QR code e
   ocupa uma das 4 vagas de aparelhos conectados. Téo e Bia trabalham com o que a pessoa colar no chat e conectam quando
   a loja quiser.
2. **Téo:** venda parada depois de 1 dia, no máximo 2 retornos com 3 dias entre eles.
3. **Bia:** pede avaliação uns 2 dias depois da entrega, uma vez só.
