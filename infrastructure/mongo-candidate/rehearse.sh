#!/usr/bin/env bash
set -euo pipefail
umask 077

: "${TMPDIR:?use a disposable temporary directory}"
: "${COMPOSE_PROJECT_NAME:?use the assigned disposable Compose project}"
: "${MONGO_CANDIDATE_IMAGE:?set the scanned local candidate image tag}"
scan=${1:?pass the raw advisory JSON for the exact local image}
image_id=$(docker image inspect --format '{{.Id}}' "$MONGO_CANDIDATE_IMAGE")
if ! jq -e --arg id "$image_id" '
    .Metadata.ImageID == $id
    and any(.Results[]?; .Class == "os-pkgs")
    and ([.Results[].Vulnerabilities[]? | select((.FixedVersion // "") != "")] | length == 0)
' "$scan" >/dev/null; then
    echo 'Missing exact-image advisory evidence or fixable HIGH/CRITICAL findings' >&2
    exit 1
fi

dir=$(cd -- "$(dirname -- "$0")" && pwd)
compose() {
    docker compose --env-file /dev/null -f "$dir/compose.yaml" "$@"
}
label="label=com.docker.compose.project=$COMPOSE_PROJECT_NAME"
containers=$(docker ps -aq --filter "$label")
volumes=$(docker volume ls -q --filter "$label")
networks=$(docker network ls -q --filter "$label")
if [[ -n $containers || -n $volumes || -n $networks ]]; then
    echo 'The assigned Compose project is not empty' >&2
    exit 1
fi

work=$(mktemp -d "$TMPDIR/mongo-rehearsal.XXXXXX")
step=setup
cleanup() {
    local result=$?
    trap - EXIT
    if (( result != 0 )); then
        printf 'MongoDB fixture failed during %s\n' "$step" >&2
    fi
    compose down --volumes || result=1
    rm -f -- "$work/fixture.archive"
    rmdir -- "$work"
    exit "$result"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

shell_step() {
    local service=$1 action=$2
    timeout 15s docker compose --env-file /dev/null -f "$dir/compose.yaml" exec \
        -T -e "MONGO_FIXTURE_STEP=$action" "$service" \
        mongosh 'mongodb://127.0.0.1:27017/?directConnection=true&serverSelectionTimeoutMS=1000' \
        --norc --quiet --file /opt/mongo-candidate/fixture.js >/dev/null 2>&1
}

await_step() {
    local attempt
    for ((attempt = 0; attempt < 20; attempt++)); do
        if shell_step "$@"; then return 0; fi
        sleep 1
    done
    return 1
}

bootstrap() {
    local service=$1 container
    step="$service creation"
    compose create --no-build "$service"
    container=$(compose ps -aq "$service")
    [[ $(docker inspect --format '{{.Image}}' "$container") == "$image_id" ]]
    compose start "$service"
    step="$service replica initialization"
    await_step "$service" ready
    shell_step "$service" initiate
    await_step "$service" primary
    step="$service localhost admin and authenticated application user"
    shell_step "$service" admin
    shell_step "$service" application
    shell_step "$service" anonymous
}

bootstrap source
step='source transaction commit, abort and authorization'
shell_step source write
source_key=$(compose exec -T source sha256sum /data/db/.replica-key)

step='authenticated dump and source stop'
compose exec -T source mongodump --config /data/db/.fixture-app.json \
    --db fixture --archive > "$work/fixture.archive" 2>/dev/null
test -s "$work/fixture.archive"
compose stop source

bootstrap target
step='authenticated restore to separate replica'
target_key=$(compose exec -T target sha256sum /data/db/.replica-key)
[[ $source_key != "$target_key" ]]
compose exec -T target mongorestore --config /data/db/.fixture-admin.json \
    --stopOnError --nsInclude 'fixture.*' --archive < "$work/fixture.archive" >/dev/null 2>&1
shell_step target mutate
compose stop target

step='deny a target keyfile with incorrect permissions'
compose run -T --rm --no-deps --entrypoint /bin/bash target -seu <<'CHECK_KEY'
    chmod 600 /data/db/.replica-key
    status=0
    output=$(timeout 5s /bin/bash /opt/mongo-candidate/start.sh 2>&1) || status=$?
    [[ $status == 1 && $output == "Invalid replica key ownership, mode or size" ]]
CHECK_KEY

step='rollback to original source volume'
compose start source
await_step source primary
[[ $(compose exec -T source sha256sum /data/db/.replica-key) == "$source_key" ]]
shell_step source anonymous
shell_step source verify
echo 'Authenticated replica, transaction, dump, restore and source rollback passed'
