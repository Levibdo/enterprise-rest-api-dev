#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
random_hex() { python3 -c 'import secrets; print(secrets.token_hex(32))'; }
token=$(random_hex)
project="enterprise-test-${token:0:16}"
DB_NAME="test_${token:0:16}"
POSTGRES_PASSWORD=$(random_hex)
API_DB_PASSWORD=$(random_hex)
JWT_SECRET=$(random_hex)
E2E_PASSWORD=$(random_hex)
export E2E_PASSWORD JWT_SECRET POSTGRES_PASSWORD API_DB_PASSWORD DB_NAME
compose=(docker compose -p "$project" --env-file /dev/null -f compose.yaml)
echo "Projeto isolado $project"

if [[ ${CHECK_API_PORT:-0} == 1 ]]; then
    python3 - <<'CHECK'
import socket
with socket.socket() as sock:
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        sock.bind(("127.0.0.1", 8001))
    except OSError:
        raise SystemExit("Porta 8001 indisponível. Preserve o serviço existente.")
CHECK
fi

verify_cleanup() {
    local label="label=com.docker.compose.project=$project" containers networks
    "${compose[@]}" --profile manual down || return 1
    containers=$(docker ps -aq --filter "$label") || return 1
    networks=$(docker network ls -q --filter "$label") || return 1
    [[ -z "$containers" && -z "$networks" ]] || return 1
    if [[ -n ${before:-} ]]; then
        docker volume inspect "${project}_data" >/dev/null || return 1
    fi
    echo "Projeto de teste sem redes ou contêineres residuais."
}

cleanup() {
    local status=$?
    trap - EXIT
    trap '' INT TERM HUP
    if ! verify_cleanup; then
        echo "Confira $project" >&2
        if [[ $status == 0 ]]; then status=1; fi
    fi
    exit "$status"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
trap 'exit 129' HUP

"${compose[@]}" --profile manual config -q
"${compose[@]}" --profile manual config --format json | python3 tests/check_compose.py
if [[ ${CHECK_CLEANUP_FAILURE:-0} == 1 ]]; then
    "${compose[@]}" up -d --wait db
    before=$("${compose[@]}" ps -q db)
    exit 42
fi
"${compose[@]}" build migrate tests api
"${compose[@]}" up -d --wait db
before=$("${compose[@]}" ps -q db)
[[ -n "$before" && -z "$(docker port "$before")" ]]
run() { "${compose[@]}" run --no-deps --rm -T "$@"; }
run migrate upgrade head
# Exclusivamente no banco vazio desta execução.
run migrate downgrade base
run migrate upgrade head
run migrate upgrade head
run -e E2E_PASSWORD tests python -m unittest tests.security -v
run tests
"${compose[@]}" up -d --force-recreate --wait db
after=$("${compose[@]}" ps -q db)
[[ "$before" != "$after" && -z "$(docker port "$after")" ]]
run tests python -m tests.persistence
echo "Persistência após recriação confirmada."


# Apenas em runner dedicado ou por solicitação explícita, com 8001 livre.
if [[ ${CHECK_API_PORT:-0} == 1 ]]; then
    check_api() {
        local id
        id=$("${compose[@]}" ps -q api)
        [[ -n "$id" && "$(docker port "$id")" == "8001/tcp -> 127.0.0.1:8001" ]]
        [[ "$(docker inspect -f '{{.State.Health.Status}}' "$id")" == healthy ]]
        [[ "$(docker exec "$id" id -u)" != 0 ]]
        [[ -z "$(docker port "$after")" ]]
        docker exec "$after" awk '/^Uid:/ {exit ($2 == 0)}' /proc/1/status
        python3 tests/check_http.py
    }
    "${compose[@]}" up -d --no-deps --wait api
    first=$("${compose[@]}" ps -q api)
    check_api
    python3 tests/e2e.py test_flow
    "${compose[@]}" logs --no-color api db | python3 tests/check_logs.py
    "${compose[@]}" stop api
    previous=$after
    "${compose[@]}" up -d --force-recreate --wait db
    after=$("${compose[@]}" ps -q db)
    [[ -n "$after" && "$after" != "$previous" ]]
    "${compose[@]}" up -d --no-deps --force-recreate --wait api
    [[ "$first" != "$("${compose[@]}" ps -q api)" ]]
    check_api
    python3 tests/e2e.py test_after_recreation
    "${compose[@]}" logs --no-color api db | python3 tests/check_logs.py
fi
