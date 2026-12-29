# Clientes e acompanhamento

Quem os bots acompanham pelo WhatsApp, o que sabem de cada cliente e como parar ou apagar.

## Partes

- `followup-proposal`: cartão no chat com `Começar`, `Ajustar` e `Agora não`. Nada existe antes do toque.
- `customers-page`: menu da conta → `Clientes`. Acompanhamentos, motivo da parada, anotações e `Apagar memória`.
- `customer-limits`: no fim da tela, limite por dia e prazo da memória. Só quem administra muda, fora de um espaço.

## Como chegar

Menu da conta → `Clientes`, ou peça no chat para lembrar um cliente de algo.

## Como verificar

`drive.cjs customers` propõe pelo chat, começa, ajusta limites, para com "Pediu para parar", libera e apaga a memória.
Limites, horário, condições de parada e envio único são de `backend/tests/test_followups.py`. A leitura da conversa é de
`browser/tests/test_whatsapp.py`.

## Armadilhas

- A IA simulada propõe com `usa acompanhamento_propor customer=… kind=payment message=…`, sem espaço nos valores.
- Sem data de início, o worker abre o navegador em segundos, de segunda a sábado, das 9h às 18h. No roteiro, a data é futura.
- Para anotar, a mensagem precisa pedir: `Lembra: usa cliente_anotar do cliente: customer=… fact=…`.
