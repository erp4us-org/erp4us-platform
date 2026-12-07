#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
: "${COMPOSE_PROJECT_NAME:?Set an isolated project name}"
: "${TMPDIR:?Set the temporary directory}"
case "$#:${1:-}" in
    0:) source_build=false ;;
    1:--source) source_build=true ;;
    *) echo "Usage: $0 [--source]" >&2; exit 2 ;;
esac
work=$(mktemp -d "$TMPDIR/alpha-model.XXXXXX")
compose=(docker compose --env-file /dev/null -f compose.alpha-model.yaml)
started=false
built=false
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
    if "$built"; then
        docker image rm "$ALPHA_FIXTURE_REGISTRY_IMAGE" >/dev/null || result=1
    fi
    rm -r -- "$work"
    exit "$result"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

registry_fixture=21b1b57d5a4d6fa2bff66930161309b688ffc884
unset ERP4US_WORKSPACE_INTENT_CONFIG ALPHA_FIXTURE_REGISTRY_IMAGE COMPOSE_PROFILES \
    COMPOSE_ENV_FILES COMPOSE_FILE DOCKER_CONTEXT BUILDX_BUILDER
export DOCKER_CONFIG="$work/docker"
mkdir "$DOCKER_CONFIG"
if ! empty_project; then
    echo "Could not verify that the assigned fixture project is empty" >&2
    exit 1
fi

if "$source_build"; then
    # Backend #315's merge includes the merged #311 scenario. This build has
    # no owner publication receipt and is used only in the networkless fixture.
    registry_fixture=9f5b2d998fab0195d781b595b658fe0c8d885f8e
    export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_SYSTEM=/dev/null GIT_TERMINAL_PROMPT=0
    git init --quiet "$work/backend"
    git -C "$work/backend" fetch --quiet --depth=1 \
        https://github.com/erp4us-org/erp4us.git "$registry_fixture"
    git -C "$work/backend" checkout --quiet --detach FETCH_HEAD
    test "$(git -C "$work/backend" rev-parse HEAD)" = "$registry_fixture"
    cp "$work/backend/tests/integration/"{registry_image,identity_fixture}.py "$work/"
    export ALPHA_FIXTURE_REGISTRY_IMAGE="$COMPOSE_PROJECT_NAME-registry:source-$registry_fixture"
    if docker image inspect "$ALPHA_FIXTURE_REGISTRY_IMAGE" >/dev/null 2>&1; then
        echo "Source fixture image already exists" >&2
        exit 1
    fi
    docker buildx build --platform linux/amd64 --load -t "$ALPHA_FIXTURE_REGISTRY_IMAGE" \
        -f "$work/backend/services/registry/Dockerfile" "$work/backend"
    built=true
    docker image inspect --format 'Registry source-build config ID: {{.Id}}' "$ALPHA_FIXTURE_REGISTRY_IMAGE"
else
    for file in registry_image.py identity_fixture.py; do
        curl -q --fail --silent --show-error --location --max-time 30 \
            "https://raw.githubusercontent.com/erp4us-org/erp4us/$registry_fixture/tests/integration/$file" \
            --output "$work/$file"
    done
fi
(
    cd "$work"
    sha256sum --check <<'HASHES'
213ad7a18a234b3ae0b1d96d54cd9858fb614d5280c1b20e63ce9d7362187275  registry_image.py
47097794d0d9ab218e46b6153ab01323d77b46341bc4e126b4138e51874f6f4b  identity_fixture.py
HASHES
)
cp alpha_model_fixture.py "$work/"
python3 -B "$work/alpha_model_fixture.py" prepare "$work" \
    "$PWD/../../scripts/alpha-model-profile.py" "$source_build"
cp "$work/"{alpha_model_fixture,registry_image,identity_fixture}.py "$work/driver/"

"${compose[@]}" config --quiet
if "$source_build"; then
    "${compose[@]}" --profile seed pull --quiet seed fixture
else
    "${compose[@]}" --profile seed pull --quiet
fi
started=true
tar -C "$work" -cf - driver registry |
    "${compose[@]}" run --rm -T --no-deps --pull never seed tar -xf - --no-same-owner -C /seed
"${compose[@]}" up -d --wait --wait-timeout 20 --pull never --no-build
fixture=$("${compose[@]}" ps -q fixture)
registry=$("${compose[@]}" ps -q registry)
[[ $(docker inspect --format '{{.HostConfig.NetworkMode}}' "$fixture") == none ]]
[[ $(docker inspect --format '{{.HostConfig.NetworkMode}}' "$registry") == "container:$fixture" ]]
"${compose[@]}" exec -T fixture python -B /test/registry_image.py absent
if "$source_build"; then
    for mode in off https-wrong-name https off; do
        export ERP4US_WORKSPACE_INTENT_CONFIG="/fixture/platform-$mode.json"
        "${compose[@]}" up -d --no-deps --force-recreate --wait --wait-timeout 20 --pull never --no-build registry
        registry=$("${compose[@]}" ps -q registry)
        [[ $(docker inspect --format '{{.HostConfig.NetworkMode}}' "$registry") == "container:$fixture" ]]
        "${compose[@]}" exec -T fixture python -B /test/alpha_model_fixture.py "$mode"
        "${compose[@]}" logs --no-color registry >"$work/registry.log"
        if grep -Fq -e 'synthetic-loopback-only' -e '/fixture/model-token' \
                -e 'fixture-model.invalid' -e 'wrong-model.invalid' -e 'synthetic-intent' \
                -e 'Could you pull up SKU NM-1000 for me?' "$work/registry.log"; then
            echo "Registry emitted fixture-only model data" >&2
            exit 1
        fi
    done
    exit 0
fi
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
