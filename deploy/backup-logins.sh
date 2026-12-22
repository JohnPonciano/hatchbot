#!/usr/bin/env bash
# Copia os logins do navegador de cada bot (volumes zaizai-profiles-*) para um arquivo .tar.
#
#   deploy/backup-logins.sh [--project NOME] ARQUIVO.tar
#
# Rode no servidor onde estão os contêineres, com Docker. Não precisa do compose.yaml, então serve
# também para instalações publicadas pelo Coolify. Os navegadores dos bots param durante a cópia,
# para o Chromium gravar tudo, e voltam quando o bot precisar. Uma navegação em andamento é
# interrompida. O arquivo guarda sessões abertas: trate como senha.
set -euo pipefail
umask 077

fail() {
    printf 'Erro: %s\n' "$*" >&2
    exit 1
}

project=
target=
while (($#)); do
    case "$1" in
        --project)
            (($# >= 2)) && [[ -n "$2" ]] || fail 'Informe um valor para --project.'
            project="$2"
            shift 2
            ;;
        -h|--help) sed -n '2,10s/^# \{0,1\}//p' "$0"; exit 0 ;;
        -*) fail "Opção desconhecida: $1. Consulte --help." ;;
        *) [[ -z "$target" ]] || fail 'Informe um arquivo só.'; target="$1"; shift ;;
    esac
done
[[ -n "$target" ]] || fail 'Informe onde salvar, por exemplo: deploy/backup-logins.sh logins.tar'
[[ ! -e "$target" ]] || fail "O arquivo já existe: $target"
command -v docker >/dev/null || fail 'Instale ou inicie o Docker.'

listed="$(docker volume ls --quiet --filter name=zaizai-profiles-)" || fail 'O Docker não está respondendo.'
mounts=()
while IFS= read -r volume; do
    # O filtro do Docker acha o texto em qualquer posição; aqui só vale no começo do nome.
    [[ "$volume" == zaizai-profiles-* ]] && mounts+=(--volume "$volume:/bots/$volume:ro")
done <<< "$listed"
if ((${#mounts[@]} == 0)); then
    printf 'Nenhum bot tem navegador próprio ainda. Nada a copiar.\n'
    exit 0
fi

find_service() {
    local filters=(--filter "label=com.docker.compose.service=$1")
    [[ -z "$project" ]] || filters+=(--filter "label=com.docker.compose.project=$project")
    docker ps --all --quiet "${filters[@]}"
}
supervisor="$(find_service browser-supervisor)" || fail 'Não foi possível localizar o supervisor.'
# Sem supervisor (desligado na instalação), o serviço browser tem a mesma imagem.
[[ -n "$supervisor" ]] || supervisor="$(find_service browser)" || fail 'Não foi possível localizar o navegador.'
[[ -n "$supervisor" ]] || fail 'Não encontrei os contêineres do navegador. Confira o nome em --project.'
[[ "$supervisor" != *$'\n'* ]] || fail 'Há mais de uma instalação neste servidor. Escolha uma com --project.'
image="$(docker inspect --format '{{.Image}}' "$supervisor")" || fail 'Não foi possível ler a imagem do navegador.'
running="$(docker inspect --format '{{.State.Running}}' "$supervisor")" || fail 'Não foi possível ler o supervisor.'

partial="$target.parcial"
restart=false
cleanup() {
    rm -f -- "$partial"
    if "$restart"; then
        docker start "$supervisor" >/dev/null || printf 'Não foi possível religar o serviço do navegador.\n' >&2
    fi
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

# O supervisor para primeiro: ligado, ele acordaria um navegador no meio da cópia.
if [[ "$running" == true ]]; then
    restart=true
    docker stop "$supervisor" >/dev/null || fail 'Não foi possível pausar o serviço do navegador.'
fi
machines="$(docker ps --quiet --filter label=zaizai.bot)" || fail 'Não foi possível listar os navegadores.'
if [[ -n "$machines" ]]; then
    # shellcheck disable=SC2086 # um id por palavra
    docker stop -t 30 $machines >/dev/null || fail 'Não foi possível pausar os navegadores.'
fi

docker run --rm --network none --user 0 --entrypoint tar "${mounts[@]}" "$image" -C /bots -cf - . > "$partial" ||
    fail 'A cópia dos logins falhou.'
copied="$(tar -tf "$partial" | grep -cE '^\./zaizai-profiles-[^/]+/$')" || fail 'A cópia não pôde ser verificada.'
((copied == ${#mounts[@]} / 2)) || fail "A cópia ficou incompleta: $copied de $((${#mounts[@]} / 2)) bots."
mv -- "$partial" "$target"
printf 'Logins de %s bot(s) salvos em %s\n' "$copied" "$target"
