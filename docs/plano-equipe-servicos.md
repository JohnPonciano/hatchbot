# Equipe para empresas de serviços

Para quem responde **Serviços** na ficha ou tem um ramo de serviços. As instruções completas ficam em
`backend/app/service_team.py`. Bots criados antes disso não mudam, mas passam a saber o que a empresa vende.

## Quem faz o quê

| Bot | Trabalho | Limite |
|---|---|---|
| Lia, atendimento | Mostra quem espera há mais tempo, rascunha as respostas e junta o que falta para o orçamento | Não chuta valor nem oferece horário sem confirmação |
| Téo, orçamentos | Separa os que falta enviar dos que esperam o cliente há mais de 2 dias, e prepara os retornos | Até 2 retornos por cliente, com 3 dias entre eles |
| Bia, agenda | Confirma na véspera, remarca e sugere quem encaixar no horário vago | Não marca, muda nem cancela sem o OK |
| Davi, serviços em andamento | Mostra o que está para começar, andando, atrasado ou esperando o cliente, e cuida do pós-serviço | Pedido fora do combinado vai para a pessoa decidir |

Quem atende com hora marcada começa com Lia, Bia e Nina (financeiro). Os outros, com Lia, Téo e Davi.

## Como cada um deve responder

Exemplos escritos à mão para mostrar o alvo. Não são respostas geradas pela IA. Ficha imaginada: limpeza de split a
R$ 180, instalação sob orçamento, atende até 20 km do centro.

| Situação | Resposta esperada |
|---|---|
| **Lia.** "Quanto é a limpeza?" | "Oi! A limpeza de split sai R$ 180. Em qual bairro você está?" |
| **Lia.** "Quanto fica pra instalar um?" | "Depende do local da instalação. Você me manda uma foto da parede onde ele vai ficar?" |
| **Lia.** "Consegue vir amanhã?" | "Vou confirmar o horário e já te respondo!" E para você: "Tem horário amanhã para a limpeza da Carla?" |
| **Téo.** Cliente recebeu o orçamento e sumiu há 3 dias | "Oi, Carla! Sobre a instalação no quarto: ficou alguma dúvida do que está incluído?" |
| **Davi.** "Aproveita e troca a tomada também?" | "Anotei! Vou ver com a equipe se dá para incluir e já te digo." E passa o pedido para você. |

## Rotinas sugeridas

Quando o WhatsApp do bot conecta pela primeira vez, a sugestão aparece na conversa e em **Aprovações**. Nenhuma começa
sem o OK, e cada execução gasta créditos.

| Bot | Quando | O que faz |
|---|---|---|
| Lia | todo dia, 8h | Quem ficou sem resposta desde ontem, com os rascunhos |
| Téo | todo dia, 10h | Orçamentos a enviar e os retornos do dia |
| Bia | todo dia, 15h | Confirmação de quem tem horário no próximo dia |
| Davi | todo dia, 16h | Serviços atrasados ou esperando o cliente |
