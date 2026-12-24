# Perguntar no chat

A pessoa pergunta à ZaiZai sobre leads e recebe uma tabela com o que falta no CRM.

## Partes

- `chat-leads`: compara formulários e CRM e mostra os que faltam.
- `chat-persistencia`: a conversa continua lá depois de recarregar.
- `chat-isolamento`: só aparecem leads da empresa da pessoa.
- `chat-celular`: a conversa ocupa a tela toda e encolhe só com o teclado aberto.

## Como chegar

- Depois de entrar, escreva em `Mensagem` e clique em `Enviar mensagem` ou tecle Enter.

## Como verificar

`drive.cjs chat` pergunta `Tem lead de formulário que não chegou no CRM?` como Ana.

- A tabela `Leads fora do CRM` traz `FORM-102` e `FORM-103`.
- Não traz `FORM-101`, que já está no CRM, nem `FORM-2xx`, do Horizonte.

`drive.cjs mobile` usa a conversa e as telas da lateral em 320 e 414px de largura.

- Com o teclado aberto, o app fica com a altura visível. Fechado, volta à tela toda.
- Nenhuma tela passa da largura.

Sem jornada: anexos, voz, `Pensar`, `Buscar na web`, `Pesquisa profunda`, `Compactar`,
`Limpar chat` e edição de mensagem.

## Armadilhas

- `Contexto`, `Compactar` e `Limpar chat` só aparecem depois da primeira mensagem.
- No celular, `Fixar no topo` fica em `Opções de` um bot. O teclado da jornada `mobile` é simulado:
  o comportamento do iOS só se prova em um iPhone.
- Resultado de ferramenta e resposta só com dados aparecem em lista, tabela ou ficha, nunca em JSON.
- O `mock` reconhece poucas frases. Uma pergunta diferente recebe uma resposta genérica, e
  isso não é bug.
- `Enviar mensagem` fica desativado com o campo vazio ou enquanto o bot responde.
- A resposta chega por SSE. Espere pelo conteúdo, não por um tempo fixo.
