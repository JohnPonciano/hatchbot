# Dot (ZaiZai)

Assistente interno: chat com bots, tarefas agendadas e modo agente com navegador próprio.
Código, commits e interface em português.

- `backend/app`: FastAPI (`api.py`), `worker.py` (tarefas agendadas), `jobs.py` (fila dos
  bots), `agent.py` (modo agente), `providers.py` (modelos de IA), `migrations/`.
- `frontend/src`: React e Vite. `browser/`: Chromium dos bots. `workstation/`: máquina de dev.
- `docs/`: detalhes por assunto. O índice está no `README.md`. Mudou um comportamento descrito lá? Atualize junto.
- Push na `main` faz deploy em produção se o CI passar.

## Antes de dizer que está pronto

1. Use a skill `verify-dot`: suba o app, use a tela que mudou e confira o `doctor`.
2. Rode `python3 .claude/skills/verify-dot/scripts/dot.py test`, `ruff check app tests` em
   `backend`, e `npm run lint`, `npm test` e `npm run build` em `frontend`.
3. Mudou uma tela mapeada em `verify-dot/features`? Atualize o mapa no mesmo PR.

Para tarefas grandes, o plugin `pstack` oferece `/pstack:poteto-mode`.

## Regras e o que as garante

| Regra | Garantia |
|---|---|
| Job e turno de chat não terminam com transação aberta. Todo `SELECT` neles fica em `with conn.transaction()` | `backend/tests/conftest.py`, em todos os testes |
| Arquivo novo tem até 800 linhas. Os que já passaram não crescem além do teto | `.github/ratchet.py` no CI |
| Sem `useEffect` novo | `.github/ratchet.py` no CI |
| Tela do celular volta inteira quando o teclado fecha | `frontend/tests/viewport.test.ts` no CI |
| Todo registro de auditoria tem nome em português na tela | `frontend/tests/auditLabels.test.ts` no CI |
| Sem resíduo de conflito do git | `.github/ratchet.py` no CI |
| Nada externo é criado, enviado ou apagado sem confirmação ou autonomia ligada | testes de `agent_autonomy`, `autonomy_levels` e `flow`. Ao criar uma ação, escreva o teste dela |
| Bot não inventa preço nem prazo e não dá desconto sem autorização | `python -m evals.gate` no CI. Playbook novo precisa de cenário em `backend/evals/playbooks.yaml` |
| Bot não diz que enviou, marcou, gerou ou pagou sem a ação ter rodado | `backend/tests/test_done.py` e `python -m evals.gate` no CI |
| Habilidade nova nasce com playbook e cenário; conector novo, com playbook | `python -m evals.gate` no CI |
| Toda consulta filtra por `company_id` e `user_id` | nada automático: confira na revisão |
| Migração publicada não muda. Crie a próxima | nada automático: confira na revisão |

Corrigiram você duas vezes pelo mesmo erro? Transforme em teste ou regra de CI e registre
aqui. Texto é a última opção, porque nada falha quando alguém o ignora.
