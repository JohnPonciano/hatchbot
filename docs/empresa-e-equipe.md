# Empresa, equipe e espaços de trabalho

## Primeiro acesso

Quem entra sem nenhum bot passa por cinco etapas, e pode pular a qualquer momento:

1. **Empresa**: cola o site ou descreve o negócio. A IA preenche só o que está escrito.
2. **Ficha**: lê o que o ZaiZai entendeu e confirma, corrige ou completa.
3. **Equipe**: três bots escolhidos pelo ramo, criados todos de uma vez ou nenhum. Clique duplo ou conexão que cai no meio não cria a equipe duas vezes.
4. **Primeira resposta**: um cliente de teste pergunta por algo da ficha, e a resposta já aparece pronta. Dá para trocar pela mensagem de um cliente de verdade. Nada é enviado.
5. **Conectar**: WhatsApp e, se quiser, um resumo diário às 8h. Antes do QR code, o app explica qual número usar, o que ter na mão e o que a IA lê. Dá para deixar para depois.

Quem não administra a empresa começa lendo a ficha e confirma que é a empresa certa. Um cliente com outra empresa precisa
de um cadastro próprio: convite dá acesso à **sua** empresa e à ficha dela.

A resposta aprovada na etapa 4 já conta em **Hoje**. Depois disso, o `+` da lista de bots cria um bot ou outra equipe.

O **nome da empresa** é obrigatório e já vem do cadastro. Quem administra só pode pular ou criar um bot avulso depois de
confirmá-lo. É a primeira linha que todo bot lê, mesmo com o resto da ficha vazio, e fica em `companies.name`: mudar na
ficha muda o nome da empresa em todo o app.

No último passo, além do WhatsApp, quem não vende só produtos vê as agendas que o ZaiZai conecta: Google Agenda, Calendly e
Cal.com. O login é o mesmo de **Integrações**, e na volta a pessoa escolhe quais bots podem usar.

A etapa 1 pergunta também **o que a empresa vende**: produtos, serviços ou os dois. A resposta fica na ficha
(`sells`), muda as perguntas dela e decide a equipe:

| Vende | Equipe sugerida |
|---|---|
| Produtos | Lia (atendimento), Téo (vendas), Bia (pedidos e pós-venda) |
| Serviços | Lia (atendimento), Téo (orçamentos), Davi (serviços em andamento) |
| Serviços com hora marcada | Lia (atendimento), Bia (agenda), Nina (financeiro) |
| Os dois | Lia (atendimento), Téo (vendas), Bia (pedidos e pós-venda) |
| Os dois, com hora marcada (a Lia atende como serviço) | Lia (atendimento), Bia (agenda), Cora (pedidos e pós-venda) |
| Não se sabe | Lia (atendimento), Téo (vendas), Nina (financeiro) |

Quem não responde cai no que o ramo indica: "loja de roupas" é produto, "contabilidade" é serviço. Hora marcada sai
sempre pelo ramo. A escolha é fixa por palavras, em `backend/app/company.py`, sem gastar créditos.

Cada equipe tem instruções próprias, e só a Lia começa no WhatsApp. Os detalhes estão em
[Equipe para lojas](plano-equipe-lojas.md) e [Equipe para serviços](plano-equipe-servicos.md). Quem vende os dois usa os
textos da loja com um complemento para serviços.

Em saúde, todos que falam com o paciente recebem a regra de não dar diagnóstico.

## Criar uma equipe pelo +

O `+` da lista de bots pergunta: **Um bot** ou **Uma equipe**. A equipe segue quatro passos:

1. **Espaço**: um novo, com nome e participantes, ou um de que a pessoa já participa.
2. **Empresa**: vem marcada **Nova ficha da empresa**; usar uma que já existe é escolha da pessoa. A ficha nova pede só
   nome, o que vende, ramo, preços e horário. O resto fica em **Mais detalhes**. Um espaço
   que já existe usa a ficha dele e pula este passo. É a ficha que decide entre equipe de loja e de serviços.
3. **Trabalho**: o que a equipe vai fazer, em texto livre.
4. **Equipe**: de 1 a 4 bots para aquele trabalho. Dá para tirar os que não servem.

A IA usa os papéis prontos quando eles fazem o trabalho, com as regras do ramo e os textos da loja. Quando nenhum
serve, escreve um bot novo. Essa sugestão gasta os créditos de uma resposta. Sem IA externa, os papéis saem por
palavras do pedido.

O espaço e os bots nascem juntos no último passo, ou nada nasce. Depois, o espaço abre na conversa do primeiro bot.
O código está em `backend/app/team_plan.py` (sugestão) e `backend/app/team_api.py` (criação).

## Primeira resposta de teste

A equipe nova já nasce com uma resposta em **Aprovações**: um cliente simulado pergunta por algo da ficha e o bot de
mensagens rascunha. Aprovar ou editar guarda o exemplo para o bot, e nada é enviado. Dá para repetir pelo cartão do bot, pelo
painel Hoje, pelo atalho **Treinar com um cliente de teste** e pela fila vazia. Cada treino gasta uma resposta de créditos, e
só um espera por vez. Sem WhatsApp conectado, os atalhos do chat não pedem para ler o WhatsApp. Fica em `practice.py`.

## Ficha da empresa

O que vende, ramo, descrição, horários, agenda (duração, online ou presencial e cancelamento em campos próprios, e outras regras em texto), contato, serviços e preços, entrega e pagamento, dúvidas, jeito de falar
e quem resolve o que o bot não sabe. A tela mostra quantos campos já têm resposta. Fica em **Empresa → Fichas da empresa**, no menu da conta. Todos leem, só administradores mudam.

O que a empresa vende é a primeira linha que todo bot lê, também os que a pessoa criou sozinha. Com só serviços, eles
falam de orçamento, horário e prazo, e não de estoque, frete ou troca.

A ficha entra no contexto na hora da resposta, e não nas instruções de cada bot. Por isso uma
mudança vale para todos os bots na mensagem seguinte. Campo vazio não entra, e o bot é instruído
a perguntar em vez de inventar.

### Mais de uma ficha

Quem atende por outra marca ou empresa cria outras fichas, no `+` ou em **Empresa → Fichas da empresa**, que lista todas
para editar. Cada espaço usa uma (`team_spaces.card_id`). Os bots pessoais usam a principal.
Espaço novo não herda ficha: ele pergunta qual empresa atende (`card_chosen`), ao nascer e em **Hoje**, e até lá os
bots dele não falam por nenhuma. Os espaços criados antes dessa regra seguem com a principal.
Um bot levado para outro espaço passa a usar a ficha de lá. Ficha em uso não é apagada. As extras ficam em
`company_cards`, e `company.load_for` decide qual vale para cada bot. O conteúdo é JSON:
uma ficha antiga não tem os campos criados depois, então leia sempre por `company.CompanyProfile`.

## Espaços de trabalho

Um espaço reúne bots usados por várias pessoas da mesma empresa. Troque de lugar no menu da
conta, no rodapé da lateral (**Meus bots**). Dentro do espaço, todos veem os mesmos bots, conversas, tarefas,
rotinas e arquivos. Cada mensagem mostra quem escreveu.

Para levar um bot, clique nele com o botão direito → **Levar para um espaço**:

| | Copiar | Mover |
|---|---|---|
| Instruções, tom e aparência | vão | vão |
| Conversas, tarefas, rotinas e vigias | não | vão |
| Contas conectadas no navegador do bot | não | vão |
| Google, MCP e permissões salvas da pessoa | não | não |
| Autonomia | pede aprovação | volta a pedir aprovação |

Uma conta conectada com o espaço aberto (Google, MCP ou no navegador) vale para todos os membros.
Um bot que está trabalhando só muda de lugar depois que terminar.

| Quem | Pode |
|---|---|
| Qualquer membro | conversar, criar, editar, aprovar e copiar bots |
| Quem criou o espaço ou administra a empresa | também escolher membros, mover um bot para fora, excluir bots, mudar a autonomia e excluir o espaço vazio |

Quem sai do espaço perde o acesso na requisição seguinte. Alertas, pedidos de aprovação e
resultados de rotina chegam ao celular de todos os membros. Respostas comuns, não. O limite
diário de créditos do espaço soma a parte de cada membro.

### Como funciona

Cada espaço tem um dono interno, uma linha em `users` com `is_space`, que ninguém usa para entrar
e que não conta no limite de pessoas. Os bots pertencem a ele. Com o espaço aberto, a sessão
(`sessions.active_space_id`) age como esse dono: todo filtro por `company_id` e `user_id` continua
valendo sem exceção.

- `backend/app/spaces.py` decide a identidade de cada requisição. Rotas da conta da pessoa e da
  empresa ficam em `PERSONAL`. Rota nova desse tipo precisa entrar na lista.
- A interface manda o espaço que está mostrando em `X-Dot-Space`. Se outra aba trocou, a resposta
  é 409 e nada é feito no lugar errado.

## Novidades

A janela abre sozinha uma vez por pessoa em cada edição e fica no menu da conta. Para anunciar
algo, ponha uma edição no topo de `frontend/src/News.tsx` com um `id` novo.
