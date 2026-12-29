# Mapa de funcionalidades do Dot

O que existe na interface, como chegar e como provar que funciona. Leia o arquivo da
funcionalidade antes de usar o app. Mudou uma tela? Atualize o arquivo no mesmo PR.

## Estado inicial

- `dot.py up` com `doctor` respondendo `ok`.
- Duas empresas isoladas, ambas com a senha `dot-demo-local`:
  - `ana@demo.local`, Estúdio Aurora: administradora e superadministradora da plataforma.
  - `bruno@demo.local`, Estúdio Horizonte: administrador.
- Leads da Aurora: `FORM-101` já está no CRM. `FORM-102` e `FORM-103` faltam.
- Leads do Horizonte: `FORM-201` já está no CRM. `FORM-202` falta.
- Nenhum bot criado. ZaiZai é a assistente principal e sempre existe.

## Telas

| Tela | Como chegar | Mapa |
|---|---|---|
| Entrada | `/` sem sessão | [Entrar e sair](login.md) |
| Primeiro acesso | entrar sem ter bots | [Primeiro acesso](welcome.md) |
| Espaços e Novidades | menu da conta | [Espaços de trabalho](spaces.md) |
| Conversa com a ZaiZai | tela inicial depois de entrar | [Perguntar no chat](chat.md) |
| Hoje | menu da conta; tela inicial de quem montou a equipe pronta | [Painel Hoje](today.md) |
| Teste e pagamento | faixa no topo, ou sozinha quando o teste acaba | [Fim do teste](trial.md) |
| Planos | menu da conta | [Planos e créditos extras](plans.md) |
| Primeira resposta de teste | equipe nova → `Ver resposta` | [Primeira resposta](practice.md) |
| Aprovações | menu da conta | [Caixa de aprovações](approvals.md) |
| Metas e avisos | menu da conta → `Metas`; `Perfil` → `Avisos` | [Metas e avisos](goals.md) |
| Clientes | menu da conta → `Clientes` | [Clientes e acompanhamento](customers.md) |
| Tarefas | menu da conta | [Agendar uma checagem](tasks.md) |
| Criação de bot | `Chocar novo bot`, o `+` da lateral → `Um bot` | [Criar um bot](bot.md) |
| Criação de equipe | `+` da lateral → `Uma equipe` | [Criar uma equipe](team.md) |
| Configurações do bot | nome do bot, no topo da conversa | [Configurar um bot](settings.md) |
| Subagentes | conversa de um bot | [Dividir uma pesquisa](subagents.md) |
| Pedido de acesso | conversa de um bot | [Conectar e autorizar no chat](access.md) |
| Arquivos | arquivo da conversa ou da Biblioteca | [Painel lateral](files.md) |
| Integrações | menu da conta | [Conectar ferramentas](integrations.md) |
| Navegador do bot | conversa do bot → `Abrir navegador` | [Modo agente](agent.md) |
| Habilidades | Marketplace → `Habilidades`; configurações do bot → `Instruções` | [Habilidades](skills.md) |
| Memória | Chat, ao pedir para lembrar ou corrigir um fato; `Perfil` → `O que os bots lembram` | [Memória](memory.md) |
| Perfil, Marketplace, Biblioteca, Notificações, Vigias, Uso e limites | menu da conta | sem mapa |
| Empresa: ficha, convites e plano | menu da conta, só administrador | sem mapa |
| Plataforma | menu da conta, só superadministrador | sem mapa |

O menu da conta abre no botão com o nome da pessoa, no canto inferior esquerdo
(`button.rail-user`). Nos roteiros, use `dot.menu('Tarefas')`.

`drive.cjs visual` mede, no computador, no celular e com o teclado aberto, o que já quebrou no visual: `Sair` e
`Entendi` à vista, busca do mesmo tamanho ao digitar, título uma vez só, campos da Plataforma sem um cobrir o outro
e o fim da conversa sempre visível quando algo muda de altura.

## Formato de cada arquivo

Um parágrafo com o comportamento e quatro seções: `Partes`, `Como chegar`, `Como verificar`
e `Armadilhas`. Só entra o que a pessoa vê. Uma entrada que ninguém executou não entra como
verificada.
