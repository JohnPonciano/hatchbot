# ZaiZai Desktop (Windows/Linux)

App Electron do ZaiZai. Além de abrir o ZaiZai em produção, ele **pareia o
computador da pessoa**: enquanto o app está aberto e conectado, o navegador dos
bots dela roda no **Chrome/Edge já instalado na máquina** (perfil próprio por
bot, separado do perfil pessoal), em vez do Chromium em nuvem. É o mesmo
protocolo do serviço de navegador — o bot vê a mesma tela, clica e digita igual;
só muda onde o navegador mora. Isso resolve sites que bloqueiam IP de servidor
(Google pedia login, Akamai/F5 devolviam 403 etc.).

## Como a pessoa usa

1. Baixa o instalador (Windows `.exe` / Linux `.AppImage` ou `.deb`) na página
   de Releases do repositório.
2. No ZaiZai (web), vai em **Integrações → App desktop** e gera um **código de
   pareamento** para o computador (o plano limita quantos PCs podem parear).
3. Abre o app, cola servidor + código e clica em **Salvar e conectar**.
4. Pronto: os bots dela passam a navegar neste computador. Fechar o app (ou
   revogar o pareamento) volta tudo para o navegador em nuvem automaticamente.

O código aparece uma vez só — guardamos apenas o hash dele. Revogar em
Integrações desconecta o computador na hora.

## Arquitetura

```
painel (web) ──WS──▶ API ──RPC/WS──▶ app desktop ──Playwright──▶ Chrome/Edge local
                        ▲                │
bots (worker) ──browser.py───────────────┘ (snapshot, act, screenshot, check…)
```

- `src/agent.ts` — porte do serviço Python (`browser/service.py`): perfis
  persistentes por bot em `%APPDATA%/ZaiZai/browser-profiles/<bot_id>` (Linux:
  `~/.config/ZaiZai/browser-profiles`), screencast CDP, snapshot de elementos
  (`data-zz`), autocura de locator, `act` (navigate/click/click_xy/type/key/
  scroll/wait/look), verificação de apps (WhatsApp/Gmail/…) com probes.
- `src/wsClient.ts` — conexão longa com reconexão automática e heartbeat;
  despacha RPC e encaminha eventos do painel (mouse/teclado/abas).
- `src/main.ts` — janela (carrega o ZaiZai em produção), tray (fechar esconde
  na bandeja), tela local de pareamento (`renderer/`), IPC mínimo.
- Backend: `desktop_machines` (migração 064), hub WS em
  `backend/app/desktop.py`, rotas `/api/desktop/machines`, roteamento em
  `backend/app/browser.py` (máquina online tem prioridade; sem ela, nuvem).

Limitações atuais: sem leitura de cookies com o navegador fechado (o status de
"app conectado" aparece enquanto o navegador do bot está aberto); instaladores
sem assinatura (SmartScreen avisa na primeira abertura); atualização automática
configurada para o GitHub Releases, mas ainda não ligada na UI.

## Desenvolvimento

Pré-requisito: Node 22+. No Windows, ativar **Modo de desenvolvedor**
(Configurações → Privacidade e segurança → Para desenvolvedores) para o
electron-builder extrair o `winCodeSign` (symlinks) — ou gerar com
`signAndEditExecutable: false` no `win`.

```bash
npm ci
npm run typecheck
npm run build
npm start          # abre o app em desenvolvimento

npm run dist:win   # instalador Windows em release/
npm run dist:linux # AppImage + .deb em release/
```

Pela CI: toda PR roda typecheck+build (job `desktop`); uma tag `desktop-v*`
dispara o [workflow de release](../.github/workflows/desktop-release.yml),
que gera os instaladores dos dois sistemas e publica na aba Releases.

Variável útil: `ZAZAI_BROWSER_PATH` força o caminho do executável do
Chrome/Edge (padrão: detecta Chrome e depois Edge).
