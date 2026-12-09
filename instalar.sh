#!/usr/bin/env bash
# Instalador do Dot para Linux e macOS.
#
#   ./instalar.sh
#
# Pergunta como você quer rodar (só nesta máquina ou publicado com domínio e HTTPS),
# se quer ligar um Ollama que já está rodando, gera o .env com senhas aleatórias e sobe tudo com Docker.
# Pode rodar de novo quando quiser: ele mantém o .env existente se você pedir.
set -euo pipefail

cd "$(dirname "$0")"

bold() { printf '\033[1m%s\033[0m\n' "$*"; }
info() { printf '  %s\n' "$*"; }
warn() { printf '\033[33m! %s\033[0m\n' "$*"; }
fail() { printf '\033[31mx %s\033[0m\n' "$*" >&2; exit 1; }

ask() { # ask "Pergunta" "padrão" -> resposta
  local answer
  read -r -p "  $1${2:+ [$2]}: " answer </dev/tty || true
  printf '%s' "${answer:-$2}"
}

ask_secret() { # ask_secret "Pergunta" -> resposta (sem mostrar na tela)
  local answer
  read -r -s -p "  $1: " answer </dev/tty || true
  echo >&2
  printf '%s' "$answer"
}

yes_no() { # yes_no "Pergunta" s|n
  local hint answer
  [ "$2" = s ] && hint="S/n" || hint="s/N"
  read -r -p "  $1 ($hint): " answer </dev/tty || true
  answer="${answer:-$2}"
  [[ "$answer" =~ ^[sSyY] ]]
}

random_secret() {
  LC_ALL=C tr -dc 'A-Za-z0-9' </dev/urandom | head -c "${1:-32}"
}

set_env() { # set_env CHAVE valor  (substitui ou acrescenta no .env)
  local key="$1" value="$2" tmp
  tmp="$(mktemp)"
  K="$key" V="$value" awk '
    BEGIN { done = 0; k = ENVIRON["K"]; v = ENVIRON["V"] }
    $0 ~ "^" k "=" { print k "=" v; done = 1; next }
    { print }
    END { if (!done) print k "=" v }
  ' .env >"$tmp"
  cat "$tmp" >.env
  rm -f "$tmp"
}

get_env() {
  grep -E "^$1=" .env 2>/dev/null | tail -n1 | cut -d= -f2- || true
}

open_url() {
  if command -v xdg-open >/dev/null 2>&1; then xdg-open "$1" >/dev/null 2>&1 || true
  elif command -v open >/dev/null 2>&1; then open "$1" || true
  fi
}

bold "Instalador do Dot"
echo

# --- Docker -------------------------------------------------------------------
bold "1. Docker"
if ! command -v docker >/dev/null 2>&1; then
  if [ "$(uname -s)" = "Linux" ]; then
    warn "Docker não encontrado."
    if yes_no "Instalar o Docker agora pelo script oficial (get.docker.com)? Precisa de sudo" s; then
      curl -fsSL https://get.docker.com | sudo sh
    else
      fail "Instale o Docker e rode este instalador de novo: https://docs.docker.com/engine/install/"
    fi
  else
    fail "Instale o Docker Desktop, abra o app e rode este instalador de novo: https://www.docker.com/products/docker-desktop/"
  fi
fi

DOCKER=(docker)
if ! docker info >/dev/null 2>&1; then
  if [ "$(uname -s)" = "Linux" ]; then
    if sudo docker info >/dev/null 2>&1; then
      DOCKER=(sudo docker)
      info "Usando sudo para falar com o Docker."
    elif command -v systemctl >/dev/null 2>&1; then
      info "Iniciando o serviço do Docker..."
      sudo systemctl enable --now docker >/dev/null 2>&1 || true
      sudo docker info >/dev/null 2>&1 && DOCKER=(sudo docker)
    fi
  fi
fi
"${DOCKER[@]}" info >/dev/null 2>&1 || fail "O Docker não está respondendo. Abra o Docker Desktop (ou inicie o serviço) e tente de novo."
"${DOCKER[@]}" compose version >/dev/null 2>&1 || fail "Falta o plugin Docker Compose v2: https://docs.docker.com/compose/install/"
COMPOSE=("${DOCKER[@]}" compose)
info "Docker OK."
echo

# --- Configuração -------------------------------------------------------------
bold "2. Configuração"
configure=1
if [ -f .env ]; then
  if yes_no "Já existe um .env. Manter a configuração atual?" s; then
    configure=0
  else
    cp .env ".env.backup.$(date +%Y%m%d%H%M%S)"
    info "Cópia de segurança salva. As senhas do banco e do navegador serão mantidas."
  fi
else
  cp .env.example .env
  set_env POSTGRES_PASSWORD "$(random_secret 32)"
  set_env BROWSER_TOKEN "$(random_secret 40)"
  set_env DEMO_PASSWORD "$(random_secret 12)"
fi

admin_company=""
admin_email=""
public_url="http://127.0.0.1:8077"

if [ "$configure" = 1 ]; then
  echo
  info "Como você vai usar o Dot?"
  info "  1) Só nesta máquina (local)"
  info "  2) Publicado na internet, com domínio e HTTPS (servidor/VPS com portas 80 e 443)"
  info "  3) Servidor em casa, publicado pelo Cloudflare Tunnel (sem abrir portas)"
  mode="$(ask "Escolha" 1)"
  profiles=()
  set_env DOT_LOCAL_SIGNUP 0

  if [ "$mode" = 3 ]; then
    domain="$(ask "Domínio público configurado no túnel (ex.: zaizai.suaempresa.com.br)" "")"
    domain="${domain#http://}"; domain="${domain#https://}"; domain="${domain%%/*}"
    [ -n "$domain" ] || fail "Informe um domínio."
    info "No painel da Cloudflare (Zero Trust > Networks > Tunnels), o hostname $domain deve apontar para http://web:80."
    info "Copie o token do túnel na tela de instalação do conector (o texto longo depois de --token)."
    token="$(ask_secret "Token do túnel")"
    [ -n "$token" ] || fail "Informe o token do túnel."
    set_env CLOUDFLARE_TUNNEL_TOKEN "'$token'"
    set_env DOT_DOMAIN ""
    set_env DOT_PUBLIC_URL "https://$domain"
    set_env COOKIE_SECURE 1
    set_env DOT_DEMO_MODE 0
    profiles+=(tunnel)
    public_url="https://$domain"
    admin_company="$(ask "Nome da empresa do primeiro administrador" "")"
    admin_email="$(ask "E-mail do primeiro administrador" "")"
  elif [ "$mode" = 2 ]; then
    set_env CLOUDFLARE_TUNNEL_TOKEN ""
    domain="$(ask "Domínio (ex.: dot.suaempresa.com.br)" "")"
    domain="${domain#http://}"; domain="${domain#https://}"; domain="${domain%%/*}"
    [ -n "$domain" ] || fail "Informe um domínio."
    warn "O DNS de $domain precisa apontar para este servidor e as portas 80 e 443 precisam estar liberadas."
    set_env DOT_DOMAIN "$domain"
    set_env DOT_PUBLIC_URL "https://$domain"
    set_env COOKIE_SECURE 1
    set_env DOT_DEMO_MODE 0
    profiles+=(public)
    public_url="https://$domain"
    admin_company="$(ask "Nome da empresa do primeiro administrador" "")"
    admin_email="$(ask "E-mail do primeiro administrador" "")"
  else
    set_env CLOUDFLARE_TUNNEL_TOKEN ""
    set_env COOKIE_SECURE 0
    set_env DOT_DOMAIN ""
    set_env DOT_PUBLIC_URL ""
    set_env DOT_LOCAL_SIGNUP 1
    if yes_no "Criar contas de demonstração (ana@demo.local e bruno@demo.local)?" s; then
      set_env DOT_DEMO_MODE 1
    else
      set_env DOT_DEMO_MODE 0
    fi
  fi

  echo
  info "Banco de dados:"
  info "  1) PostgreSQL nesta máquina (padrão)"
  info "  2) Supabase ou outro PostgreSQL externo (backup fora desta máquina)"
  if [ "$(ask "Escolha" 1)" = 2 ]; then
    info "No Supabase: Connect > Session pooler (porta 5432). Use a URI com a senha do banco."
    info "O modo Transaction pooler (porta 6543) não serve: o app usa LISTEN/NOTIFY."
    db_url="$(ask_secret "URL do banco (postgresql://...)")"
    [[ "$db_url" =~ ^postgres(ql)?:// ]] || fail "A URL precisa começar com postgresql://"
    [[ "$db_url" == *":6543/"* ]] && fail "Essa é a porta do Transaction pooler. Use o Session pooler (porta 5432)."
    [[ "$db_url" == *"sslmode="* ]] || db_url="$db_url$([[ "$db_url" == *"?"* ]] && echo "&" || echo "?")sslmode=require"
    set_env DATABASE_URL "'$db_url'"
    set_env DB_SCHEMA zaizai
    set_env DB_REPLICAS 0
    set_env DATA_INTERNAL false
    info "As tabelas ficam no schema zaizai, fora da API pública do Supabase."
  else
    set_env DATABASE_URL ""
    set_env DB_SCHEMA ""
    set_env DB_REPLICAS 1
    set_env DATA_INTERNAL true
  fi

  echo
  info "IA local: o ZaiZai se conecta a um Ollama que já está rodando, nesta máquina ou em outro"
  info "computador (na rede ou pela internet). Instale o Ollama em https://ollama.com/download."
  if yes_no "Conectar a um Ollama e usar como padrão de todos os bots?" n; then
    info "Nesta máquina: deixe o padrão. Em outro computador: use o endereço dele, por exemplo"
    info "http://192.168.1.50:11434/v1. Lá, rode o Ollama com OLLAMA_HOST=0.0.0.0."
    set_env OLLAMA_URL "$(ask "Endereço da API do Ollama" "http://host.docker.internal:11434/v1")"
    set_env LOCAL_LLM_TIMEOUT 300
    info "Modelos sugeridos: qwen2.5:7b (melhor qualidade) ou qwen2.5:3b (máquinas mais fracas)."
    info "Baixe o modelo no computador do Ollama com: ollama pull <modelo>"
    set_env LLM_PROVIDER ollama
    set_env LLM_MODEL "$(ask "Modelo" "qwen2.5:7b")"
  else
    set_env OLLAMA_URL "http://host.docker.internal:11434/v1"
    if [ "$(get_env LLM_PROVIDER)" = ollama ]; then
      set_env LLM_PROVIDER mock
      set_env LLM_MODEL ""
    fi
  fi
  set_env DOT_OLLAMA_MODEL ""

  set_env COMPOSE_PROFILES "$(IFS=,; echo "${profiles[*]-}")"
else
  domain="$(get_env DOT_DOMAIN)"
  [ -n "$domain" ] && public_url="https://$domain"
fi
echo

# O container do Ollama saiu do ZaiZai: instalações antigas passam a usar o Ollama da máquina.
if [ "$(get_env OLLAMA_URL)" = "http://ollama:11434/v1" ]; then
  set_env OLLAMA_URL "http://host.docker.internal:11434/v1"
  warn "O Ollama não roda mais dentro do ZaiZai. Instale em https://ollama.com/download"
  warn "e baixe o modelo com: ollama pull $(get_env LLM_MODEL)"
fi
if [[ ",$(get_env COMPOSE_PROFILES)," == *",ollama,"* ]]; then
  set_env COMPOSE_PROFILES "$(get_env COMPOSE_PROFILES | tr ',' '\n' | grep -vx ollama | paste -sd, -)"
fi

# --- Subir --------------------------------------------------------------------
bold "3. Subindo o Dot (a primeira vez demora alguns minutos)"
# Recria as redes caso o modo do banco tenha mudado. Os dados (volumes) são mantidos.
[ "$configure" = 1 ] && "${COMPOSE[@]}" down --remove-orphans >/dev/null 2>&1 || true
"${COMPOSE[@]}" up --build -d || fail "O Docker Compose falhou. Veja a mensagem acima (se for '429 Too Many Requests', espere alguns minutos e rode de novo)."

info "Aguardando a API responder..."
ready=0
for _ in $(seq 1 90); do
  if curl -fsS --max-time 2 http://127.0.0.1:8077/api/health 2>/dev/null | grep -q '"ok"'; then
    ready=1; break
  fi
  sleep 2
done
if [ "$ready" != 1 ]; then
  "${COMPOSE[@]}" ps -a
  "${COMPOSE[@]}" logs --tail=40 bootstrap api worker web
  fail "O Dot não respondeu a tempo. Veja os logs acima."
fi
info "API pronta."

invite=""
if [ -n "$admin_company" ] && [ -n "$admin_email" ]; then
  invite="$("${COMPOSE[@]}" exec -T api python -m app.provision "$admin_company" "$admin_email" --url "$public_url" 2>&1)" \
    || { warn "Não consegui criar o workspace: $invite"; invite=""; }
fi
echo

# --- Resumo -------------------------------------------------------------------
bold "Pronto!"
info "Endereço: $public_url"
if [ -n "$invite" ]; then
  info "Abra este link para criar a conta do administrador (vale 72 horas):"
  info "  $invite"
elif [ "$(get_env DOT_DEMO_MODE)" = 1 ]; then
  info "Entre com ana@demo.local ou bruno@demo.local, senha: $(get_env DEMO_PASSWORD)"
fi
if [ "$(get_env DOT_LOCAL_SIGNUP)" = 1 ]; then
  info "Abra Cadastrar no login para criar o primeiro workspace, se ainda não houver um."
fi
if [ "$(get_env LLM_PROVIDER)" = ollama ]; then
  info "IA local ligada para todos os bots: Ollama em $(get_env OLLAMA_URL) com o modelo $(get_env LLM_MODEL)."
fi
echo
info "Comandos úteis:"
info "  Parar:      ${COMPOSE[*]} down"
info "  Iniciar:    ${COMPOSE[*]} up -d"
info "  Logs:       ${COMPOSE[*]} logs -f api worker"
info "  Atualizar:  git pull && ./instalar.sh"

[ -z "$(get_env DOT_DOMAIN)" ] && [ -z "$(get_env CLOUDFLARE_TUNNEL_TOKEN)" ] && open_url "${invite:-$public_url}"
exit 0
