---
name: verify-dot
description: Sobe o Dot/ZaiZai (API, workers, interface e navegador dos bots) sem Docker e usa o app como uma pessoa, com capturas e conferência no banco. Use para provar que uma mudança funciona, reproduzir um bug relatado, tirar print de uma tela ou rodar a suíte do backend rápido.
---

# Verificar o Dot

Testes passando não provam que o app funciona. Use esta skill antes de dizer que algo está
pronto e para reproduzir um bug antes de corrigir. Rode os comandos na raiz do repositório.

## Subir

```bash
python3 .claude/skills/verify-dot/scripts/dot.py up
```

Cria um PostgreSQL novo, aplica migrações e seed e inicia API, `worker`, `agent-worker` e
Vite, com o provedor `mock`. Está pronto quando imprime `Pronto: http://127.0.0.1:18100`.
Leva uns 6 segundos, e mais na primeira vez, porque instala dependências.

- `up --browser` inclui o navegador dos bots, necessário para o modo agente. O Playwright do
  Python precisa casar com o Chromium instalado. Na nuvem do Claude Code, use
  `DOT_VERIFY_PLAYWRIGHT=1.63.0`.
- `DOT_SLOT=1` (até 9) sobe outra instância ao lado. Use o mesmo valor em todos os comandos.
- O backend não recarrega sozinho. Depois de mudar Python, rode `down` e `up`.
- Precisa de Linux, PostgreSQL 16, Python 3.12 (ou `uv`), Node 22 e do pacote `playwright` do Node.

## Conferir

```bash
python3 .claude/skills/verify-dot/scripts/dot.py doctor
```

Só leitura. Rode primeiro quando algo parecer estranho. Um `aviso` de `Traceback` ou de
`transação implícita aberta` é um bug a investigar, mesmo com a tela funcionando.

## Usar

```bash
node .claude/skills/verify-dot/scripts/drive.cjs all
```

Jornadas: `login`, `chat`, `approvals`, `today`, `trial`, `tasks`, `bot`, `subagents`, `access`, `agent` e `vault` (as duas últimas exigem `--browser`). Escolha pelo
[mapa de funcionalidades](features/README.md).

Para o que as jornadas não cobrem, escreva um roteiro e rode com
`drive.cjs run caminho/passos.cjs`:

```js
module.exports = async dot => {
  await dot.login()                       // ana@demo.local
  await dot.menu('Integrações')
  await dot.page.getByRole('heading', { name: 'Integrações' }).first().waitFor()
  await dot.shot('integracoes')
  dot.check(dot.sql('SELECT count(*) FROM bots') === '0', 'há bots no banco')
}
```

`dot` tem `page` (Playwright), `button(nome)`, `log`, `login`, `send`, `menu`, `hatch`, `shot`,
`sql` e `check`. Prefira papel e nome acessível a classes CSS.

## Evidências

Ficam em `.verify/<jornada>/`, fora do git: um PNG e uma árvore ARIA por captura. Uma nova
execução da mesma jornada substitui as anteriores.

- Use o caminho da pessoa, pela interface. Não chame a API para pular etapas.
- Capture a ação e o resultado. Recarregue a página para provar que foi salvo.
- Confira o efeito no banco com `dot.sql` quando houver escrita.
- Erro de JavaScript ou HTTP 5xx reprova a jornada.
- `mock` prova o caminho do código, não a qualidade das respostas. Para isso, veja `backend/evals`.
- Diga o que não conseguiu verificar e por quê.

## Testes do backend

```bash
python3 .claude/skills/verify-dot/scripts/dot.py test
```

A suíte inteira em partes paralelas, cada uma com o próprio banco. Leva cerca de um minuto.
Não divida um banco entre partes: `NOTIFY` e advisory locks valem para o banco inteiro.

## Derrubar

```bash
python3 .claude/skills/verify-dot/scripts/dot.py down
```

Encerra só os processos que o `up` criou e apaga o banco. As evidências ficam. Rode também
depois de um `up` que falhou.
