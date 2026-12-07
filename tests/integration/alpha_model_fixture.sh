#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
: "${COMPOSE_PROJECT_NAME:?Set an isolated project name}"
: "${TMPDIR:?Set the temporary directory}"
work=$(mktemp -d "$TMPDIR/alpha-model.XXXXXX")
compose=(docker compose --env-file /dev/null -f compose.alpha-model.yaml)
started=false
empty_project() {
    local label="label=com.docker.compose.project=$COMPOSE_PROJECT_NAME"
    local containers volumes networks
    containers=$(docker ps --all --filter "$label" -q) &&
        volumes=$(docker volume ls --filter "$label" -q) &&
        networks=$(docker network ls --filter "$label" -q) &&
        [[ -z $containers && -z $volumes && -z $networks ]]
}
cleanup() {
    local result=$?
    if [[ $started == true ]]; then
        if ! "${compose[@]}" down --volumes || ! empty_project; then
            echo "Could not verify removal of the assigned fixture project" >&2
            result=1
        fi
    fi
    rm -r -- "$work"
    exit "$result"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

registry_fixture=21b1b57d5a4d6fa2bff66930161309b688ffc884
for file in registry_image.py identity_fixture.py; do
    curl -q --fail --silent --show-error --location --max-time 30 \
        "https://raw.githubusercontent.com/erp4us-org/erp4us/$registry_fixture/tests/integration/$file" \
        --output "$work/$file"
done
(
    cd "$work"
    sha256sum --check <<'HASHES'
213ad7a18a234b3ae0b1d96d54cd9858fb614d5280c1b20e63ce9d7362187275  registry_image.py
47097794d0d9ab218e46b6153ab01323d77b46341bc4e126b4138e51874f6f4b  identity_fixture.py
HASHES
)
cp alpha_model_fixture.py "$work/"
python3 -B "$work/alpha_model_fixture.py" prepare "$work" "$PWD/../../scripts/alpha-model-profile.py"
cp "$work/"{alpha_model_fixture,registry_image,identity_fixture}.py "$work/driver/"

unset ERP4US_WORKSPACE_INTENT_CONFIG COMPOSE_PROFILES
export DOCKER_CONFIG="$work/docker"
mkdir "$DOCKER_CONFIG"
"${compose[@]}" config --quiet
if ! empty_project; then
    echo "Could not verify that the assigned fixture project is empty" >&2
    exit 1
fi

"${compose[@]}" --profile seed pull --quiet
started=true
tar -C "$work" -cf - driver registry |
    "${compose[@]}" run --rm -T --no-deps --pull never seed tar -xf - --no-same-owner -C /seed
"${compose[@]}" up -d --wait --wait-timeout 20 --pull never --no-build
fixture=$("${compose[@]}" ps -q fixture)
registry=$("${compose[@]}" ps -q registry)
[[ $(docker inspect --format '{{.HostConfig.NetworkMode}}' "$fixture") == none ]]
[[ $(docker inspect --format '{{.HostConfig.NetworkMode}}' "$registry") == "container:$fixture" ]]
"${compose[@]}" exec -T fixture python -B /test/registry_image.py absent
for mode in off on; do
    export ERP4US_WORKSPACE_INTENT_CONFIG="/fixture/platform-$mode.json"
    "${compose[@]}" up -d --no-deps --force-recreate --wait --wait-timeout 20 --pull never --no-build registry
    test_mode=deterministic
    if [[ $mode == on ]]; then
        test_mode=model
    fi
    "${compose[@]}" exec -T fixture python -B /test/registry_image.py "$test_mode"
done
for check in boundary timeout; do
    "${compose[@]}" up -d --no-deps --force-recreate --wait --wait-timeout 20 --pull never --no-build registry
    "${compose[@]}" exec -T fixture python -B /test/alpha_model_fixture.py "$check"
done
