#!/usr/bin/env bash
set -euo pipefail
umask 077

: "${TMPDIR:?use a disposable temporary directory}"
: "${COMPOSE_PROJECT_NAME:?use the assigned disposable Compose project}"
mkdir -p -- "${1:?pass a directory for the raw evidence}"
out=$(cd -- "$1" && pwd)
src=$(cd -- "$(dirname -- "$0")" && pwd)
work=$(mktemp -d "$TMPDIR/$COMPOSE_PROJECT_NAME-mongo.XXXXXX")
builder=${work##*/}
builder=${builder,,}
builder_created=false
cleanup() {
    local result=$?
    if [[ $builder_created == true ]]; then
        docker buildx rm "$builder" || result=1
    fi
    rm -rf -- "$work"
    exit "$result"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
mkdir "$work/inputs" "$work/context" "$work/docker"
export DOCKER_CONFIG="$work/docker"
image="$COMPOSE_PROJECT_NAME-mongo:fixture"

# Use the archive exporter without loading or unpacking into the daemon.
mkdir "$out/oci"
buildkit=docker.io/moby/buildkit@sha256:3eea2ed5d1766c44eb4740853abf56ba85ad40b2c8d4a22e047cbacf15f463c8
docker version > "$out/docker.txt"
docker buildx version > "$out/buildx.txt"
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

docker buildx create --name "$builder" --driver docker-container --driver-opt "image=$buildkit"
builder_created=true
docker buildx inspect --bootstrap "$builder" > "$out/builder.txt"
docker buildx build --builder "$builder" --platform linux/amd64 --network=none --progress plain --provenance=false \
    --build-arg SOURCE_DATE_EPOCH=1796660000 --output "type=oci,tar=false,rewrite-timestamp=true,dest=$out/oci" \
    --metadata-file "$out/build.json" --tag "$image" "$work/context" 2>&1 | tee "$out/build.log"
python3 "$src/verify-oci.py" "$out"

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
digest=$(jq -er '."containerimage.digest"' "$out/build.json")
id=$(jq -er '."containerimage.config.digest"' "$out/build.json")
subject="$out/oci@$digest"
"${trivy[@]}" image --input "$subject" --platform linux/amd64 --scanners vuln --severity HIGH,CRITICAL \
    --format json --output "$out/advisories.json"
"${trivy[@]}" image --input "$subject" --platform linux/amd64 --format spdx-json --output "$out/image.spdx.json"
"${trivy[@]}" --version > "$out/trivy.txt"

jq -e --arg id "$id" '.Metadata.ImageID == $id and any(.Results[]?; .Class == "os-pkgs")' \
    "$out/advisories.json" > /dev/null
jq '[.Results[].Vulnerabilities[]? | select((.FixedVersion // "") != "") |
    {VulnerabilityID, PkgName, InstalledVersion, FixedVersion, Severity}]' \
    "$out/advisories.json" > "$out/fixable.json"
printf 'Evidence for %s (config %s): %s fixable HIGH/CRITICAL findings. Full qualification requires inventory review.\n' \
    "$digest" "$id" "$(jq length "$out/fixable.json")"
