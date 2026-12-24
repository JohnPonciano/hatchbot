# Perguntar no chat

A pessoa pergunta à ZaiZai sobre leads e recebe uma tabela com o que falta no CRM.

## Partes

- `chat-leads`: compara formulários e CRM e mostra os que faltam.
- `chat-persistencia`: a conversa continua lá depois de recarregar.
- `chat-teclado`: no celular, a tela encolhe com o teclado e volta inteira quando ele fecha.
- `chat-isolamento`: só aparecem leads da empresa da pessoa.

## Como chegar

- Depois de entrar, escreva em `Mensagem` e clique em `Enviar mensagem` ou tecle Enter.

## Como verificar

`drive.cjs chat` pergunta `Tem lead de formulário que não chegou no CRM?` como Ana.

- A tabela `Leads fora do CRM` traz `FORM-102` e `FORM-103`.
- Não traz `FORM-101`, que já está no CRM, nem `FORM-2xx`, do Horizonte.

`drive.cjs keyboard` simula o teclado de um iPhone que fecha sem avisar. O Chromium não tem o teclado do iOS: confira num
aparelho quando mexer em `frontend/src/viewport.ts`.

Sem jornada: anexos, voz, `Pensar`, `Buscar na web`, `Pesquisa profunda`, `Compactar`,
`Limpar chat` e edição de mensagem.

## Armadilhas

- Resultado de ferramenta e resposta só com dados aparecem em lista, tabela ou ficha, nunca em JSON.
- O `mock` reconhece poucas frases. Uma pergunta diferente recebe uma resposta genérica, e
  isso não é bug.
- `Enviar mensagem` fica desativado com o campo vazio ou enquanto o bot responde.
- A resposta chega por SSE. Espere pelo conteúdo, não por um tempo fixo.
