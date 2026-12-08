#!/usr/bin/env bash
# Only for reviewed code on a dedicated, disposable Linux amd64 VM.
set -euo pipefail
umask 077
unset DOCKER_CONTEXT COMPOSE_FILE COMPOSE_ENV_FILES
root=$(cd -- "$(dirname -- "$0")/.." && pwd -P)
driver="$root/scripts/restricted-alpha-host.sh"

start_daemon() {
  env -i "PATH=$PATH" "HOME=$RUN_DIR" "TMPDIR=$RUN_DIR" dockerd \
    --config-file "$RUN_DIR/daemon.json" --data-root "$RUN_DIR/docker-data" \
    --exec-root "$RUN_DIR/exec" --pidfile "$RUN_DIR/daemon.pid" \
    --host "$DOCKER_HOST" --group root "$@" > "$RUN_DIR/dockerd.log" 2>&1 &
  local child=$!
  for _ in {1..60}; do
    kill -0 "$child" 2>/dev/null || return 1
    if docker info --format '{{.DockerRootDir}}' 2>/dev/null | grep -Fxq "$RUN_DIR/docker-data"; then
      return
    fi
    sleep 1
  done
  return 1
}

check_probe_namespace() {
  ip -n "$PROBE_NS" -j link | jq -e 'map(.ifname) == ["lo"]' > /dev/null
  for family in -4 -6; do
    ip -n "$PROBE_NS" -j "$family" route show table all |
      jq -e 'all(.[]; .dst != "default" and .dev == "lo")' > /dev/null
  done
}

isolate() {
  test "$(ip netns identify "$$")" = "$RUNTIME_NS"
  check_probe_namespace
  test "$(cat "$RUN_DIR/daemon.pid")" = "$PULL_DAEMON_PID"
  test "$(docker info --format '{{.DockerRootDir}}')" = "$RUN_DIR/docker-data"
  test -z "$(docker container ls -aq)"
  kill -TERM "$PULL_DAEMON_PID"
  for _ in {1..20}; do
    if ! kill -0 "$PULL_DAEMON_PID" 2>/dev/null; then
      test ! -e "$RUN_DIR/daemon.pid"
      rm -f -- "${DOCKER_HOST#unix://}"
      start_daemon
      return
    fi
    sleep 1
  done
  return 1
}

forward_probe() {
  check_probe_namespace
  test "$(ip netns identify "$$")" = "$RUNTIME_NS"
  local -a ports=(4200 9443)
  if test "$#" -gt 0; then ports=("$@"); fi
  for port in "${ports[@]}"; do
    socat "UNIX-LISTEN:$RUN_DIR/forward-$port,fork,mode=0600" \
      "TCP4:127.0.0.1:$port" > "$RUN_DIR/runtime-forward-$port.log" 2>&1 &
    ip netns exec "$PROBE_NS" socat "TCP4-LISTEN:$port,bind=127.0.0.1,reuseaddr,fork" \
      "UNIX-CONNECT:$RUN_DIR/forward-$port" > "$RUN_DIR/probe-forward-$port.log" 2>&1 &
  done
  if test "$#" -gt 0; then return; fi
  for _ in {1..20}; do
    if ip netns exec "$PROBE_NS" curl -fsS --noproxy '*' --max-time 2 \
        http://127.0.0.1:4200/healthz > /dev/null; then
      return
    fi
    sleep 1
  done
  return 1
}

domain_probe() {
  local work=$1 revision=$2 workspace=$3 identity=$4 mode=$5
  local checkout="$PROBE_ROOT/product" inputs="$PROBE_ROOT/.erp4us-preview"
  local cert="$work/.erp4us-preview/provider/localhost.crt"
  test "$(git -c safe.directory="$checkout" -C "$checkout" rev-parse HEAD)" = "$revision"
  git -c safe.directory="$checkout" -C "$checkout" diff --quiet HEAD --
  check_probe_namespace
  local -a browser=(ip netns exec "$PROBE_NS" setpriv --reuid "$PROBE_USER"
    --regid "$(id -g "$PROBE_USER")" --clear-groups --no-new-privs env -i
    "PATH=$PATH" "HOME=$inputs" "PLAYWRIGHT_BROWSERS_PATH=$PROBE_ROOT/browsers" CI=1)
  if test "$mode" = write; then
    forward_probe 443
    mkdir -m 0700 -- "$inputs"
    touch "$RUN_DIR/domain-probe-created"
    chown "$PROBE_USER" "$inputs"
    install -m 0600 -o "$PROBE_USER" "$work/.erp4us-preview/credentials.json" "$inputs/credentials.json"
    install -m 0600 -o "$PROBE_USER" "$cert" "$inputs/localhost.crt"
    "${browser[@]}" mkdir -p "$inputs/.pki/nssdb"
    "${browser[@]}" certutil -N --empty-password -d "sql:$inputs/.pki/nssdb"
    "${browser[@]}" certutil -A -d "sql:$inputs/.pki/nssdb" -n "ERP4US disposable rehearsal" \
      -t "C,," -i "$inputs/localhost.crt"
  fi
  local origin
  for origin in "$workspace" "$identity"; do
    ip netns exec "$PROBE_NS" curl -sS --noproxy '*' --retry 5 --retry-connrefused --max-time 3 \
      --resolve "${origin#https://}:443:127.0.0.1" --cacert "$cert" "$origin/" > /dev/null
  done
  "${browser[@]}" node "$root/scripts/domain-alpha-browser.cjs" "$checkout/node_modules/@playwright/test" \
    "$workspace" "$identity" "$inputs/credentials.json" "$inputs/domain-record.json" "$mode" \
    > "$RUN_DIR/domain-$mode.log" 2>&1
}

probe() {
  local mode=$1 work=$2 revision=$3 manifest=${4:-} digest=${5:-}
  local checkout="$PROBE_ROOT/restricted"
  if test "$mode" = product-probe; then checkout="$PROBE_ROOT/product"; fi
  local identity="$work/.erp4us-preview"
  test "$(git -c safe.directory="$checkout" -C "$checkout" rev-parse HEAD)" = "$revision"
  git -c safe.directory="$checkout" -C "$checkout" diff --quiet HEAD --
  check_probe_namespace
  if test "$mode" = product-probe; then
    forward_probe
  fi
  local inputs="$PROBE_ROOT/.erp4us-preview"
  local cert="$identity/provider/localhost.crt"
  install -d -m 0700 -o "$PROBE_USER" "$inputs"
  install -m 0600 -o "$PROBE_USER" "$identity/credentials.json" "$inputs/credentials.json"
  install -m 0600 -o "$PROBE_USER" "$cert" "$inputs/localhost.crt"
  ip netns exec "$PROBE_NS" curl -fsS --noproxy '*' --max-time 5 --cacert "$cert" \
    https://127.0.0.1:9443/realms/erp4us-preview/.well-known/openid-configuration > /dev/null
  local -a browser=(ip netns exec "$PROBE_NS" setpriv --reuid "$PROBE_USER"
    --regid "$(id -g "$PROBE_USER")" --clear-groups --no-new-privs env -i
    "PATH=$PATH" "HOME=$PROBE_ROOT" "PLAYWRIGHT_BROWSERS_PATH=$PROBE_ROOT/browsers" CI=1)
  cd -- "$checkout"
  if test "$mode" = product-probe; then
    "${browser[@]}" ERP4US_REAL_OIDC_E2E=1 ERP4US_E2E_STATIC_RUNTIME=1 \
      node node_modules/playwright/cli.js test --workers=1 --retries=0 --trace=off \
      --reporter=json tests/preview-signin.spec.ts > "$RUN_DIR/product.json" 2> "$RUN_DIR/product.log"
    jq -e '.stats.expected == 5 and .stats.unexpected == 0 and .stats.flaky == 0 and .stats.skipped == 0' \
      "$RUN_DIR/product.json" > /dev/null
  else
    install -m 0600 -o "$PROBE_USER" "$manifest" "$inputs/manifest.json"
    "${browser[@]}" ERP4US_RESTRICTED_TARGET=synthetic-disposable-ai-off \
      ERP4US_RESTRICTED_UI_ORIGIN=http://127.0.0.1:4200 \
      ERP4US_RESTRICTED_IDENTITY_ORIGIN=https://127.0.0.1:9443 \
      "ERP4US_RESTRICTED_MANIFEST=$inputs/manifest.json" "ERP4US_RESTRICTED_MANIFEST_SHA256=$digest" \
      "ERP4US_RESTRICTED_CERT=$inputs/localhost.crt" "ERP4US_RESTRICTED_CREDENTIALS=$inputs/credentials.json" \
      node node_modules/playwright/cli.js test --config playwright.restricted-acceptance.config.ts \
      > "$RUN_DIR/restricted.log" 2>&1
    grep -Fxq 'Restricted browser acceptance: passed' "$RUN_DIR/restricted.log"
  fi
}

cleanup() {
  if test -f "$RUN_DIR/runtime/verified.compose.json"; then
    docker compose --env-file /dev/null --project-directory "$RUN_DIR/runtime" \
      -f "$RUN_DIR/runtime/verified.compose.json" -p "$COMPOSE_PROJECT_NAME" down --volumes \
      > "$RUN_DIR/cleanup.log" 2>&1 || true
  fi
  if test -f "$RUN_DIR/daemon.pid"; then
    kill -TERM "$(cat "$RUN_DIR/daemon.pid")" 2>/dev/null || true
  fi
  for ns in "${owned_namespaces[@]}"; do
    ip netns pids "$ns" | xargs -r kill -TERM || true
    ip netns delete "$ns" || true
  done
  if test "$profile" = domain-alpha-rehearsal; then
    if test -f "$RUN_DIR/domain-probe-created"; then
      setpriv --reuid "$PROBE_USER" --regid "$(id -g "$PROBE_USER")" --clear-groups --no-new-privs \
        rm -rf -- "$PROBE_ROOT/.erp4us-preview"
    fi
  elif test -d "$PROBE_ROOT/.erp4us-preview"; then
    rm -f -- "$PROBE_ROOT/.erp4us-preview/"{localhost.crt,credentials.json,manifest.json}
    rmdir -- "$PROBE_ROOT/.erp4us-preview"
  fi
}

profile=restricted-development-alpha
case ${1:-} in
  isolate) isolate; exit ;;
  product-probe|restricted-probe) probe "$@"; exit ;;
  domain-probe) shift; domain_probe "$@"; exit ;;
  --domain-reviewed) profile=domain-alpha-rehearsal; shift ;;
  --live-reviewed) shift ;;
  *) echo 'Usage: restricted-alpha-host.sh --live-reviewed REVIEWED_SHA RISK_SHA EVIDENCE_INDEX_SHA ERPCTL EVIDENCE PROBE_ROOT PROBE_USER RESULT' >&2
     echo 'For --domain-reviewed append the absolute PATH_TO_DOMAIN_RISK_REVIEW.' >&2; exit 2 ;;
esac
if test "$profile" = domain-alpha-rehearsal; then
  test "$#" = 9
  risk_review=$9
  [[ $risk_review == /* ]]
  command -v certutil > /dev/null
else
  test "$#" = 8
  risk_review="$root/infrastructure/alpha/restricted-development-alpha.json"
fi
reviewed_sha=$1 risk_sha=$2 index_sha=$3 cli=$4 evidence=$5 PROBE_ROOT=$6 PROBE_USER=$7 result=$8
test "$(id -u)" = 0 && test "$(uname -sm)" = 'Linux x86_64'
test "$(id -u "$PROBE_USER")" != 0
[[ $reviewed_sha =~ ^[0-9a-f]{40}$ && $risk_sha =~ ^[0-9a-f]{64}$ && $index_sha =~ ^[0-9a-f]{64}$ ]]
[[ $cli == /* && $evidence == /* && $PROBE_ROOT == /* && $result == /* ]]
[[ ${COMPOSE_PROJECT_NAME:?assign a private project} =~ ^[a-z0-9][a-z0-9_-]{0,62}$ ]]
test "$(git -c safe.directory="$root" -C "$root" rev-parse HEAD)" = "$reviewed_sha"
test -z "$(git -c safe.directory="$root" -C "$root" status --porcelain --untracked-files=normal)"
test ! -e "$result"
for tool in docker dockerd ip jq socat setpriv curl openssl node python3; do command -v "$tool" > /dev/null; done
setpriv --reuid "$PROBE_USER" --regid "$(id -g "$PROBE_USER")" --clear-groups --no-new-privs \
  test ! -w /var/run/docker.sock
test -r "$PROBE_ROOT/product/node_modules/playwright/cli.js"
if test "$profile" = restricted-development-alpha; then
  test -r "$PROBE_ROOT/restricted/node_modules/playwright/cli.js"
fi
test ! -e "$PROBE_ROOT/.erp4us-preview"
printf '%s  %s\n' "$index_sha" "$evidence/evidence-index.json" | sha256sum --check --status
index_risk_sha=$risk_sha
if test "$profile" = domain-alpha-rehearsal; then
  # The public evidence index describes the alpha.1 source intake, not a
  # domain approval. The domain review has its own independent pin.
  index_risk_sha=$(jq -er .risk_review_sha256 "$evidence/evidence-index.json")
fi
metadata_sha=$(jq -er --arg sha "$reviewed_sha" --arg risk "$index_risk_sha" \
  'select(.platform_sha == $sha and .risk_review_sha256 == $risk) | .release_metadata_sha256' \
  "$evidence/evidence-index.json")
[[ $metadata_sha =~ ^[0-9a-f]{64}$ ]]
printf '%s  %s\n' "$metadata_sha" "$evidence/release-metadata.json" | sha256sum --check --status

workspace=${TMPDIR:?use a private temporary directory}
RUN_DIR=$(mktemp -d "$workspace/alpha99.XXXXXXXX")
RUNTIME_NS="erp-${RUN_DIR##*.}-runtime"
PROBE_NS="erp-${RUN_DIR##*.}-probe"
export RUN_DIR RUNTIME_NS PROBE_NS PROBE_ROOT PROBE_USER COMPOSE_PROJECT_NAME
export DOCKER_HOST="unix://$RUN_DIR/docker.sock" DOCKER_CONFIG="$RUN_DIR/anonymous" HOME="$RUN_DIR"
mkdir "$DOCKER_CONFIG"
printf '{}\n' > "$RUN_DIR/daemon.json"
owned_namespaces=()
trap 'cleanup' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
ip netns add "$RUNTIME_NS"
owned_namespaces+=("$RUNTIME_NS")
ip netns add "$PROBE_NS"
owned_namespaces+=("$PROBE_NS")
ip -n "$RUNTIME_NS" link set lo up
ip -n "$PROBE_NS" link set lo up

test "$(jq -r .git_commit "$evidence/release-metadata.json")" = "$reviewed_sha"
python3 -B "$root/scripts/plan-alpha-candidate.py" "--$profile" \
  --review "$risk_review" --review-sha256 "$risk_sha" \
  --release "$evidence/release-metadata.json" --evidence-dir "$evidence" --erpctl "$cli" --verifier "$cli" \
  --minimum-free-bytes 4294967296 --output-dir "$RUN_DIR/bundle"
cp -- "$cli" "$RUN_DIR/bundle/erpctl"
PYTHONPATH="$root/tests/integration" python3 -B - "$RUN_DIR" <<'PY'
import sys
from pathlib import Path
from erpctl_signing import new_key, sign_statement, write_trust_policy

work = Path(sys.argv[1])
key, pin = new_key(work, "disposable.pem")
write_trust_policy(work / "policy.json", pin)
sign_statement(work, work / "bundle/manifest.json", work / "statement.json", key)
key.unlink()
PY
trust=$(sha256sum "$RUN_DIR/policy.json" | cut -d' ' -f1)
# The pull-only daemon opens no bridge or firewall rules on the VM. It runs
# no containers and is stopped before the offline daemon opens the same data.
start_daemon --bridge=none --iptables=false --ip6tables=false --ip-forward=false --ip-masq=false
PULL_DAEMON_PID=$(cat "$RUN_DIR/daemon.pid")
export PULL_DAEMON_PID
status=0
ip netns exec "$RUNTIME_NS" env -i "PATH=$PATH" "HOME=$HOME" "TMPDIR=$RUN_DIR" \
  "COMPOSE_PROJECT_NAME=$COMPOSE_PROJECT_NAME" "DOCKER_HOST=$DOCKER_HOST" "DOCKER_CONFIG=$DOCKER_CONFIG" \
  "RUN_DIR=$RUN_DIR" "RUNTIME_NS=$RUNTIME_NS" "PROBE_NS=$PROBE_NS" "PULL_DAEMON_PID=$PULL_DAEMON_PID" \
  "PROBE_ROOT=$PROBE_ROOT" "PROBE_USER=$PROBE_USER" \
  python3 -B "$root/scripts/rehearse-alpha-product.py" "--$profile" \
  --host-driver "$driver" --erpctl "$cli" --bundle "$RUN_DIR/bundle" \
  --manifest "$RUN_DIR/bundle/manifest.json" --signature "$RUN_DIR/statement.json" \
  --trust-policy "$RUN_DIR/policy.json" --trust-sha256 "$trust" --inputs "$evidence/static" \
  --work "$RUN_DIR/runtime" || status=$?
if test -f "$RUN_DIR/runtime/evidence.json"; then
  jq --arg sha "$reviewed_sha" --arg risk "$risk_sha" \
    '. + {platform_sha: $sha, risk_review_sha256: $risk}' "$RUN_DIR/runtime/evidence.json" > "$result"
fi
trap - EXIT
cleanup
exit "$status"
