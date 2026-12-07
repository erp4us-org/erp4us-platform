#!/usr/bin/env bash
set -euo pipefail
umask 077

: "${TMPDIR:?use a disposable temporary directory}"
: "${COMPOSE_PROJECT_NAME:?use the assigned disposable Compose project}"
mkdir -p -- "${1:?pass a directory for the raw evidence}"
out=$(cd -- "$1" && pwd)
src=$(cd -- "$(dirname -- "$0")" && pwd)
work=$(mktemp -d "$TMPDIR/mongo-candidate.XXXXXX")
mkdir "$work/inputs" "$work/context" "$work/docker"
export DOCKER_CONFIG="$work/docker"
image="$COMPOSE_PROJECT_NAME-mongo:fixture"

docker version > "$out/docker.txt"
docker buildx version > "$out/buildx.txt"
docker buildx inspect > "$out/builder.txt"
git -C "$src" rev-parse HEAD > "$out/revision.txt"

cp "$src"/{Dockerfile,publisher.sha256,payload.sha256,start.sh,fixture.js} "$work/context/"
repo=https://repo.mongodb.org/yum/redhat/9/mongodb-org/8.0/x86_64/RPMS
while read -r _ file; do
    case "$file" in
        *.rpm) url="$repo/$file" ;;
        server-8.0.asc) url="https://pgp.mongodb.com/$file" ;;
        *) exit 1 ;;
    esac
    curl --fail --silent --show-error --location --retry 2 "$url" -o "$work/inputs/$file"
done < "$src/publisher.sha256"
( cd "$work/inputs"; sha256sum --strict -c "$src/publisher.sha256" )
mv "$work/inputs" "$work/context/"

docker buildx build --platform linux/amd64 --network=none --progress plain --provenance=false \
    --build-arg SOURCE_DATE_EPOCH=1796660000 --output type=docker,rewrite-timestamp=true \
    --metadata-file "$out/build.json" --tag "$image" "$work/context" 2>&1 | tee "$out/build.log"
docker image inspect "$image" > "$out/image.json"
(
    container=$(docker create --network none "$image")
    trap 'docker rm "$container" >/dev/null' EXIT
    mkdir -p "$out/inventory"
    docker cp "$container:/usr/share/mongo-candidate/." "$out/inventory"
)
docker image save "$image" -o "$work/image.tar"

version=0.76.2
archive=trivy_${version}_Linux-64bit.tar.gz
curl --fail --silent --show-error --location --retry 2 \
    "https://github.com/aquasecurity/trivy/releases/download/v$version/$archive" -o "$work/$archive"
(
    cd "$work"
    printf '%s  %s\n' bc0fc726e017b8927a62b2d3531d7a84ee01769daf5c99ed866dced54089fdbf "$archive" | sha256sum --strict -c
    tar -xzf "$archive" trivy
)
trivy=("$work/trivy" --cache-dir "$work/cache" --timeout 15m)
"${trivy[@]}" image --input "$work/image.tar" --platform linux/amd64 --scanners vuln --severity HIGH,CRITICAL \
    --format json --output "$out/advisories.json"
"${trivy[@]}" image --input "$work/image.tar" --platform linux/amd64 --format spdx-json --output "$out/image.spdx.json"
"${trivy[@]}" --version > "$out/trivy.txt"

id=$(jq -er '.[0].Id' "$out/image.json")
jq -e --arg id "$id" '.Metadata.ImageID == $id and any(.Results[]?; .Class == "os-pkgs")' \
    "$out/advisories.json" > /dev/null
jq '[.Results[].Vulnerabilities[]? | select((.FixedVersion // "") != "") |
    {VulnerabilityID, PkgName, InstalledVersion, FixedVersion, Severity}]' \
    "$out/advisories.json" > "$out/fixable.json"
printf 'Evidence for %s: %s fixable HIGH/CRITICAL findings. Full qualification requires inventory review.\n' \
    "$id" "$(jq length "$out/fixable.json")"
