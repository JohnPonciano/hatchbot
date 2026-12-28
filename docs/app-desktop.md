# App desktop

O bot usa o navegador e os arquivos do computador da pessoa, com a permissão dela.

Uma navegação já iniciada mantém seu destino original (nuvem ou computador) até encerrar. Desligar a permissão bloqueia novas ações no PC, sem desviar a limpeza da execução para outro navegador.
Essa rota fica em `browser_run_routes`, compartilhada pela API e pelos workers, para que a transmissão e **Assumir controle** mostrem a mesma execução.

O cliente Electron mora no repositório separado [`JohnPonciano/zaizai-desktop`](https://github.com/JohnPonciano/zaizai-desktop); este servidor guarda o pareamento de computadores (`desktop.py`, migrações 064–066), o login por código no navegador, a sessão web da janela do app e as ferramentas do computador (`fs_*`, `shell_exec`, clipboard, abrir programas) com aprovação para escrita/terminal. A página de download em **Integrações → Computadores** lê a versão mais recente das releases daquele repositório (cache de 10 min).

Variáveis úteis no Coolify:

- `DESKTOP_DOWNLOAD_URL`: URL direta de um instalador `.exe` (espelho) para o botão de Windows, quando não se quer depender do GitHub.
- `DESKTOP_MIN_VERSION` (ex.: `0.2.0`): apps abaixo dessa versão são recusados na conexão do computador, com pedido de atualização na tela.
- `DESKTOP_API_URL` (padrão `http://api:8000`): ponte interna usada pelos workers para consultar conexão/capacidades e executar comandos no desktop. Os endpoints internos exigem `BROWSER_TOKEN`; o último heartbeat não substitui a conexão real nem permite usar uma máquina pausada.

Cada bot também pode ter **sistemas conectados** (nome + endereço, ex.: a intranet da clínica): a pessoa cadastra em **Configurações do bot → Ferramentas**, loga uma vez no navegador local do PC (a sessão fica só lá) e o bot passa a enxergar a lista no contexto. Endereços privados e da rede local só são alcançados pelo app desktop — o navegador em nuvem continua bloqueando IP privado e nome interno (SSRF). Permissão de uso do computador é por bot (**Permissões → Usar o meu computador**, desligada em bot novo) e toda ação no PC fica no registro de atividade (30 dias, sem conteúdo). Cartões de aprovação e conclusões de rotina/tarefa avisam o app desktop (notificação nativa, sem duplicar quando a janela está em foco), e um computador **pausado** pela pessoa sai do roteamento — os bots voltam para a nuvem até ela retomar.
