#!/usr/bin/env bash
# Atualiza uma instalação existente do Hatchbot no Linux ou macOS.
set -euo pipefail
umask 077

usage() {
    cat <<'HELP'
Uso: ./update.sh [--dir PASTA] [--project NOME] [--no-git] [--external-backup ARQUIVO]

Por padrão, atualiza a branch atual e o projeto Docker Compose da instalação.
Use --dir para executar o script de fora da pasta instalada.
Use --no-git após copiar os arquivos novos de um ZIP.
Para banco externo, exporte o banco no provedor e passe o arquivo com --external-backup.
Requer Bash, Python 3 e Docker Compose v2.
HELP
}

fail() {
    printf 'Erro: %s\n' "$*" >&2
    exit 1
}

install_dir="$(cd -- "$(dirname -- "$0")" && pwd)"
backup_logins="$install_dir/deploy/backup-logins.sh"
project_option=
external_backup=
use_git=true
while (($#)); do
    case "$1" in
        --dir|--project|--external-backup)
            (($# >= 2)) && [[ -n "$2" && "$2" != --* ]] || fail "Informe um valor para $1."
            case "$1" in
                --dir) install_dir="$2" ;;
                --project) project_option="$2" ;;
                --external-backup) external_backup="$2" ;;
            esac
            shift 2
            ;;
        --no-git) use_git=false; shift ;;
        -h|--help) usage; exit 0 ;;
        *) fail "Opção desconhecida: $1. Consulte --help." ;;
    esac
done

cd -- "$install_dir" || fail "Não foi possível abrir a pasta da instalação."
[[ -f compose.yaml ]] || fail 'Informe a pasta da instalação existente com --dir.'
command -v python3 >/dev/null || fail 'Instale o Python 3 para ler a configuração do Compose.'
command -v docker >/dev/null || fail 'Instale ou inicie o Docker.'
docker info --format '{{.ServerVersion}}' >/dev/null || fail 'O Docker não está respondendo.'

compose=(docker compose)
if [[ -n "$project_option" ]]; then
    compose+=(--project-name "$project_option")
fi

# Retorna o projeto, o tipo de banco, uma assinatura da configuração persistente e os volumes.
# Senhas e URLs do banco não saem do processo que lê a configuração.
read_config() {
    "$@" config --format json | python3 -c '
import hashlib
import json
import sys

config = json.load(sys.stdin)
services = config["services"]
environment = services["api"].get("environment") or {}
database = services.get("db") or {}
replicas = (database.get("deploy") or {}).get("replicas")
external = bool(environment.get("DATABASE_URL")) or replicas == 0
names = ("postgres", "integration-secrets", "browser-profiles")
volumes = {key: config.get("volumes", {}).get(key, {}).get("name") for key in names}
required = names[1:] if external else names
for key in required:
    if not volumes[key]:
        sys.exit("Volume ausente na configuração: " + key)
state = [volumes, environment.get("DATABASE_URL"), environment.get("DB_SCHEMA"), replicas]
print(config["name"])
print("externo" if external else "local")
print(hashlib.sha256(json.dumps(state, sort_keys=True).encode()).hexdigest())
for key in required:
    print(volumes[key])
'
}

config="$(read_config "${compose[@]}")" || fail 'Confira o compose.yaml e o .env da instalação.'
{
    IFS= read -r project
    IFS= read -r database
    IFS= read -r config_signature
    compose=(docker compose --project-name "$project")
    web_id="$("${compose[@]}" ps -a -q web)" || fail 'Não foi possível localizar o serviço web.'
    [[ -n "$web_id" ]] || fail "Instalação existente não encontrada no projeto '$project'."
    while IFS= read -r volume; do
        docker volume inspect --format '{{.Name}}' "$volume" >/dev/null ||
            fail "Volume existente não encontrado: $volume."
    done
} <<< "$config"

if [[ "$database" == externo ]]; then
    [[ -n "$external_backup" && -f "$external_backup" && -s "$external_backup" ]] ||
        fail 'O banco está fora do Docker local. Exporte o banco no provedor e use --external-backup.'
fi

backup_root="${XDG_STATE_HOME:-$HOME/.local/state}/hatchbot/backups/$project"
mkdir -p -- "$backup_root" || fail 'Não foi possível criar a pasta privada de backups.'
lock="$backup_root/update.lock"
mkdir -- "$lock" || fail "Já existe uma atualização em andamento ou interrompida. Confira $lock."
backup_dir=
temporary_dump=
restart_browser=false
backup_container=
cleanup() {
    local status=$?
    if [[ -n "$temporary_dump" ]]; then
        "${compose[@]}" exec -T db rm -f "$temporary_dump" >/dev/null 2>&1 || true
    fi
    if [[ -n "$backup_container" ]]; then
        docker rm -f "$backup_container" >/dev/null 2>&1 || true
    fi
    if "$restart_browser"; then
        "${compose[@]}" start browser || printf 'Não foi possível reiniciar o navegador.\n' >&2
    fi
    rmdir -- "$lock" 2>/dev/null || true
    if ((status != 0)) && [[ -n "$backup_dir" ]]; then
        printf 'Arquivos da tentativa de backup: %s\n' "$backup_dir" >&2
    fi
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

revision=
if "$use_git" && [[ -e .git ]]; then
    command -v git >/dev/null || fail 'Instale o Git ou use --no-git após copiar os arquivos novos.'
    # O iniciador antigo do Windows pode aparecer como modificado apenas por CRLF.
    dirty="$(git diff --name-only --no-ext-diff --ignore-cr-at-eol -- .)" ||
        fail 'Não foi possível verificar o Git.'
    staged="$(git diff --cached --name-only --no-ext-diff -- .)" ||
        fail 'Não foi possível verificar o índice do Git.'
    [[ -z "$dirty" && -z "$staged" ]] || fail 'Há alterações locais no Git. Guarde-as antes de atualizar.'
    git rev-parse --verify '@{upstream}' >/dev/null 2>&1 || fail 'Configure a branch remota antes de atualizar.'
    git fetch || fail 'Não foi possível buscar a versão remota.'
    revision="$(git rev-parse --verify '@{upstream}')" || fail 'Não foi possível localizar a revisão remota.'
    git merge-base --is-ancestor HEAD "$revision" || fail 'A branch remota não pode ser aplicada em avanço rápido.'
    tracked_env="$(git ls-tree --name-only "$revision" -- .env)" || fail 'Não foi possível verificar o .env remoto.'
    [[ -z "$tracked_env" ]] || fail 'A versão remota inclui um .env. Preserve a configuração antes de atualizar.'
fi

backup_dir="$(mktemp -d "$backup_root/$(date +%Y%m%d-%H%M%S)-XXXXXXXX")" || fail 'Não foi possível reservar a pasta de backup.'
printf 'Salvando backup em %s\n' "$backup_dir"
if [[ -f .env ]]; then
    cp -- .env "$backup_dir/.env" || fail 'O backup do .env falhou.'
fi
"${compose[@]}" cp 'api:/var/lib/dot-secrets/integrations.key' "$backup_dir/integrations.key" ||
    fail 'O backup da chave das integrações falhou.'
chmod 600 "$backup_dir/integrations.key"

if [[ "$database" == local ]]; then
    temporary_dump="/tmp/dot-update-${backup_dir##*/}.dump"
    "${compose[@]}" exec -T db pg_dump -U dot -d dot -Fc -f "$temporary_dump" ||
        fail 'O backup do banco falhou. Confira se o serviço db está rodando.'
    "${compose[@]}" exec -T db pg_restore --list "$temporary_dump" >/dev/null ||
        fail 'O arquivo de backup não pôde ser verificado.'
    "${compose[@]}" cp "db:$temporary_dump" "$backup_dir/postgres.dump" ||
        fail 'Não foi possível copiar o banco para o computador.'
    [[ -s "$backup_dir/postgres.dump" ]] || fail 'A cópia do banco ficou vazia.'
    chmod 600 "$backup_dir/postgres.dump"
    "${compose[@]}" exec -T db rm -f "$temporary_dump"
    temporary_dump=
else
    cp -- "$external_backup" "$backup_dir/banco-externo-${external_backup##*/}" ||
        fail 'Não foi possível copiar o backup externo.'
fi

browser_container="$("${compose[@]}" ps --all --quiet browser)" ||
    fail 'Não foi possível verificar o navegador.'
if [[ -n "$browser_container" ]]; then
    running_browser="$("${compose[@]}" ps --status running --quiet browser)" ||
        fail 'Não foi possível verificar o estado do navegador.'
    if [[ -n "$running_browser" ]]; then
        restart_browser=true
        "${compose[@]}" stop browser || fail 'Não foi possível pausar o navegador para o backup.'
    fi
    backup_container="$project-browser-backup-${backup_dir##*/}"
    "${compose[@]}" run -T --no-deps --name "$backup_container" --user 0 \
        --entrypoint tar browser -C /profiles -cf /tmp/browser-profiles.tar . ||
        fail 'O backup dos perfis de navegador falhou.'
    docker cp "$backup_container:/tmp/browser-profiles.tar" "$backup_dir/browser-profiles.tar" ||
        fail 'Não foi possível copiar o backup do navegador.'
    docker rm "$backup_container" >/dev/null || fail 'Não foi possível remover o contêiner temporário.'
    backup_container=
    [[ -s "$backup_dir/browser-profiles.tar" ]] || fail 'O backup do navegador ficou vazio.'
    chmod 600 "$backup_dir/browser-profiles.tar"
    if "$restart_browser"; then
        "${compose[@]}" start browser || fail 'Não foi possível reiniciar o navegador.'
        restart_browser=false
    fi
fi

# Os logins de cada bot ficam em volumes próprios, criados pelo supervisor fora do compose.yaml.
bash "$backup_logins" --project "$project" "$backup_dir/logins-dos-bots.tar" ||
    fail 'O backup dos logins dos bots falhou.'

if [[ -n "$revision" ]]; then
    git merge --ff-only --no-overwrite-ignore "$revision" || fail 'O Git não conseguiu aplicar a atualização.'
    new_config="$(read_config "${compose[@]}")" || fail 'Confira a configuração da versão nova.'
    {
        IFS= read -r new_project
        IFS= read -r new_database
        IFS= read -r new_signature
    } <<< "$new_config"
    [[ "$new_project" == "$project" && "$new_database" == "$database" && "$new_signature" == "$config_signature" ]] ||
        fail 'A nova versão mudou a configuração persistente. Os contêineres ainda não foram atualizados.'
fi

printf 'Construindo a nova versão e aplicando as migrações...\n'
"${compose[@]}" up -d --build || fail 'O Docker Compose não conseguiu atualizar o Hatchbot.'
for ((attempt = 0; attempt < 60; attempt++)); do
    if response="$("${compose[@]}" exec -T web wget -Y off -T 3 -q -O - http://127.0.0.1/api/health 2>/dev/null)" &&
        [[ "$response" =~ \"status\"[[:space:]]*:[[:space:]]*\"ok\" ]]; then
        printf 'Hatchbot atualizado. Backup: %s\n' "$backup_dir"
        exit 0
    fi
    sleep 2
done
"${compose[@]}" ps -a
fail 'O app não respondeu após a atualização. Confira os logs de bootstrap, api e web.'
