#!/usr/bin/env bash
set -euo pipefail

root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)
: "${COMPOSE_PROJECT_NAME:?use the assigned disposable Compose project}"
: "${TMPDIR:?use a disposable temporary directory}"
[[ $COMPOSE_PROJECT_NAME =~ ^[a-z0-9][a-z0-9_-]+$ ]]
compose=(docker compose --env-file /dev/null -p "$COMPOSE_PROJECT_NAME"
    -f "$root/tests/integration/compose.public-demo.yaml")

project_resources() {
    local label="label=com.docker.compose.project=$COMPOSE_PROJECT_NAME"
    docker container ls -aq --filter "$label" &&
        docker network ls -q --filter "$label" &&
        docker volume ls -q --filter "$label"
}

# Refuse to touch an existing project and do not depend on host bind mounts.
resources=$(project_resources)
test -z "$resources"
work=$(mktemp -d "$TMPDIR/public-demo.XXXXXXXX")
cleanup() {
    local original=$?
    trap - EXIT
    "${compose[@]}" down --volumes
    resources=$(project_resources)
    test -z "$resources"
    rm -r -- "$work"
    exit "$original"
}
trap cleanup EXIT
export DOCKER_CONFIG="$work/docker"
mkdir "$DOCKER_CONFIG"

tls="$work/etc/erp4us/edge"
mkdir -p "$tls" "$work/fixture"
openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj '/CN=Public demo test fixture' \
    -addext 'subjectAltName=DNS:workspace.example.test,DNS:identity.example.test' \
    -keyout "$tls/localhost.key" -out "$tls/localhost.crt" 2>/dev/null
chmod 644 "$tls/localhost.key" # only inside this disposable 0700 work directory and volume
cp "$tls/localhost.crt" "$tls/issuer-ca.crt"
cp "$tls/localhost.crt" "$work/fixture/ca.crt"
cp "$root/tests/integration/public_demo_probe.py" "$work/fixture/"
python3 -B "$root/scripts/render-public-demo-edge.py" \
    --workspace https://workspace.example.test --identity https://identity.example.test > "$tls/nginx.conf"

"${compose[@]}" config --quiet
"${compose[@]}" pull --quiet
"${compose[@]}" --profile stage pull --quiet stage
tar -C "$work" -cf - fixture/ etc/erp4us/edge/ | "${compose[@]}" run --rm --no-deps -T stage
start=(up -d --no-deps --no-recreate --no-build --pull never --wait --wait-timeout 20)
services=(workspace-ui preview-identity domain-edge probe)
"${compose[@]}" "${start[@]}" "${services[@]}"
for service in "${services[@]}"; do
    id=$("${compose[@]}" ps -q "$service")
    bindings=$(docker inspect --format '{{len .HostConfig.PortBindings}}' "$id")
    test "$bindings" = 0
done
"${compose[@]}" exec -T probe python /fixture/public_demo_probe.py verify
"${compose[@]}" stop
test -z "$("${compose[@]}" ps --status running -q)"
"${compose[@]}" "${start[@]}" "${services[@]}"
"${compose[@]}" exec -T probe python /fixture/public_demo_probe.py retained
echo 'Public edge fixture: TLS/Host, route denials, rate/body limits, retained writes passed.'

python3 -B "$root/scripts/assemble-alpha2-candidate.py" \
    --demo-route-fixture --out "$work/demo-packet"
"${compose[@]}" stop domain-edge
cp "$work/demo-packet/edge.conf" "$tls/nginx.conf"
tar -C "$work" -cf - etc/erp4us/edge/nginx.conf | "${compose[@]}" run --rm --no-deps -T stage
"${compose[@]}" "${start[@]}" domain-edge
"${compose[@]}" exec -T probe python /fixture/public_demo_probe.py verify-demo-routes
echo 'Opt-in Alpha.3 route fixture: allowed reads, admin denials and retained fixture data passed.'

"${compose[@]}" stop domain-edge
PYTHONPATH="$root/scripts" python3 -B - <<'PY' > "$tls/nginx.conf"
import sys
from alpha_domain import edge_config

sys.stdout.buffer.write(edge_config({"workspace": "https://workspace.example.test",
                                    "identity": "https://identity.example.test"},
                                    restricted=True, multi_company=True))
PY
tar -C "$work" -cf - etc/erp4us/edge/nginx.conf | "${compose[@]}" run --rm --no-deps -T stage
"${compose[@]}" "${start[@]}" domain-edge
"${compose[@]}" exec -T probe python /fixture/public_demo_probe.py verify-restricted-alpha3
echo 'Restricted Alpha.3 RC.2 edge: scoped paths and methods, TLS and realm isolation passed.'
