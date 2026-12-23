# Empresa, equipe e espaços de trabalho

## Primeiro acesso

Quem entra sem nenhum bot passa por cinco etapas, e pode pular a qualquer momento:

1. **Empresa**: cola o site ou descreve o negócio. A IA preenche só o que está escrito.
2. **Ficha**: confere e corrige.
3. **Equipe**: três bots escolhidos pelo ramo, criados todos de uma vez ou nenhum. Clique duplo ou conexão que cai no meio não cria a equipe duas vezes.
4. **Primeira resposta**: cola a mensagem de um cliente e vê o rascunho. Nada é enviado.
5. **Conectar**: WhatsApp e, se quiser, um resumo diário às 8h.

Quem não administra a empresa começa na etapa 3. Depois disso, o `+` da lista de bots cria um bot ou outra equipe.

| Ramo | Equipe sugerida |
|---|---|
| Loja | Lia (atendimento), Téo (vendas), Bia (pedidos e pós-venda) |
| Atende com hora marcada | Lia (atendimento), Bia (agenda), Nina (financeiro) |
| Outros | Lia (atendimento), Téo (vendas), Nina (financeiro) |

Na loja, cada bot tem instruções próprias, e só a Lia começa no WhatsApp. Os detalhes estão em
[Equipe para lojas](plano-equipe-lojas.md).

Em saúde, Lia e Bia recebem a regra de não dar diagnóstico. A escolha é fixa por palavras do
ramo, em `backend/app/company.py`, sem gastar créditos.

## Criar uma equipe pelo +

O `+` da lista de bots pergunta: **Um bot** ou **Uma equipe**. A equipe segue três passos:

1. **Espaço**: um novo, com nome e participantes, ou um de que a pessoa já participa.
2. **Trabalho**: o que a equipe vai fazer, em texto livre.
3. **Equipe**: de 1 a 4 bots para aquele trabalho. Dá para tirar os que não servem.

A IA usa os papéis prontos quando eles fazem o trabalho, com as regras do ramo e os textos da loja. Quando nenhum
serve, escreve um bot novo. Essa sugestão gasta os créditos de uma resposta. Sem IA externa, os papéis saem por
palavras do pedido.

O espaço e os bots nascem juntos no último passo, ou nada nasce. Depois, o espaço abre na conversa do primeiro bot.
O código está em `backend/app/team_plan.py` (sugestão) e `backend/app/team_api.py` (criação).

## Ficha da empresa

Ramo, descrição, horários, contato, serviços e preços, entrega e pagamento, dúvidas, jeito de falar
e quem resolve o que o bot não sabe. A tela mostra quantos campos já têm resposta. Fica em **Workspace → Ficha da empresa**. Todos leem, só administradores mudam.

A ficha entra no contexto na hora da resposta, e não nas instruções de cada bot. Por isso uma
mudança vale para todos os bots na mensagem seguinte. Campo vazio não entra, e o bot é instruído
a perguntar em vez de inventar.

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
| Quem criou o espaço ou administra a empresa | também escolher membros, mover um bot para fora, excluir bots, mudar a autonomia e apagar o espaço vazio |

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
