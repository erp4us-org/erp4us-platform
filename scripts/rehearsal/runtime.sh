#!/usr/bin/env bash
set -euo pipefail

erpctl=
check_config=false
case "$#:${1:-}" in
    0:) compose=(docker compose) ;;
    2:--erpctl)
        compose=(docker compose)
        erpctl=$(realpath -e -- "$2")
        test -f "$erpctl" && test -x "$erpctl" || exit 2
        ;;
    1:--check-config)
        check_config=true
        if command -v docker >/dev/null; then
            compose=(docker compose)
        else
            compose=(docker-compose)
        fi
        ;;
    *) printf 'Usage: %s [--check-config | --erpctl PATH]\n' "$0" >&2; exit 2 ;;
esac

platform=$(cd -- "$(dirname -- "$0")/../.." && pwd)
backend_revision=8a4e0c15dfb205e547fd6530769a40a1453aed0b
ui_revision=6cf37585e9379ed1472c4e923084235a9bc130ed
work=$(mktemp -d)
backend="$work/backend"
# The UI's live purchase test resolves the backend identity fixture from cwd: '..'.
ui="$backend/ui-candidate"
model="$work/model"
images=()
stack_started=false

delivery=(-f compose.yaml -f compose.delivery.yaml)
manufacturing=("${delivery[@]}" -f compose.manufacturing.yaml)
diagnostics=("${manufacturing[@]}" -f compose.diagnostics.yaml)
sales=(-f compose.yaml -f compose.manufacturing.yaml -f compose.sales.yaml)
confirmation=("${manufacturing[@]}" -f compose.sales.yaml -f compose.sales-events.yaml)
inventory=("${confirmation[@]}" -f compose.inventory.yaml)
procurement=("${inventory[@]}" -f compose.procurement.yaml -f compose.procurement-approvals.yaml)

cleanup() {
    local result=$?
    trap - EXIT
    if "$stack_started"; then
        "${compose[@]}" --profile '*' "${procurement[@]}" -f compose.diagnostics.yaml \
            down --volumes --remove-orphans || result=1
    fi
    if ((${#images[@]})); then
        docker image rm "${images[@]}" >/dev/null || result=1
    fi
    rm -rf -- "$work" || result=1
    exit "$result"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

# These probes are for the local disposable stack only. Do not use a caller's
# Docker context, Compose overrides, or registry credential configuration.
unset COMPOSE_FILE COMPOSE_ENV_FILES COMPOSE_DISABLE_ENV_FILE COMPOSE_PROFILES \
    COMPOSE_BIN DOCKER_CONTEXT BUILDX_BUILDER
export DOCKER_HOST=unix:///var/run/docker.sock
export DOCKER_CONFIG="$work/docker"
mkdir -p "$DOCKER_CONFIG" "$backend" "$model"
if ! "$check_config"; then
    docker compose version
    docker buildx version
fi

# Fetch public source without prompting or loading user Git configuration.
export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_SYSTEM=/dev/null GIT_TERMINAL_PROMPT=0
checkout_public_source() {
    local dest=$1 repo=$2 revision=$3
    local -a fetch=(git -C "$dest" fetch --quiet --depth=1
        "https://github.com/erp4us-org/$repo.git" "$revision")
    git init --quiet "$dest"
    # A runner can receive a transient HTTP error before any objects arrive.
    if ! "${fetch[@]}"; then
        printf 'Retrying public %s fetch at %s in 5 seconds\n' "$repo" "$revision" >&2
        sleep 5
        "${fetch[@]}"
    fi
    git -C "$dest" checkout --quiet --detach FETCH_HEAD
    test "$(git -C "$dest" rev-parse HEAD)" = "$revision"
}

checkout_public_source "$backend" erp4us "$backend_revision"
printf 'Public backend: %s\n' "$backend_revision"
cmp "$platform/tests/integration/sales_drafts.py" "$backend/tests/integration/sales_drafts.py"

# Browser proof uses the immutable, reviewed standalone UI main revision.
checkout_public_source "$ui" erp4us-ui "$ui_revision"
printf 'Public UI: %s\n' "$ui_revision"

scenario_report=$(python3 "$platform/scripts/rehearsal/validate_scenario.py" \
    "$platform/scripts/rehearsal/scenario-v1.json" \
    "$backend" "$backend_revision" "$ui" "$ui_revision")
printf 'Validated synthetic scenario inventory: scenario-v1.json\n'

# Use the Backend's existing gate to resolve both SDK packages from the
# manifest and lock, then compare the envelope against that committed bundle.
(
    cd "$backend"
    unset SDK_GIT
    sh scripts/quality/check-nats-envelope.sh
)

cd "$model"
cp -- "$platform"/infrastructure/compose/legacy/compose{,.delivery,.manufacturing,.diagnostics,.sales,.sales-events,.inventory,.procurement,.procurement-approvals,.diagnostics-observer,.runtime-observer}.yaml .
ln -s -- "$platform/infrastructure" infrastructure
COMPOSE_PROJECT_NAME="erp4us-rehearsal-$(openssl rand -hex 8)"
export COMPOSE_PROJECT_NAME
export ERP4US_MASTER_DATA_IMAGE="$COMPOSE_PROJECT_NAME-master-data"
export ERP4US_HEARTBEAT_SECONDS=2
# Synthetic policy from the same immutable backend revision as the tests.
export ERP4US_PROCUREMENT_BUDGET_POLICY_FILE="$backend/contracts/examples/procurement/budget-policy-v1.json"
test -f "$ERP4US_PROCUREMENT_BUDGET_POLICY_FILE"
export ERP4US_ENV_FILE="$model/.env"
export ERP4US_TEST_ENV_FILE="$ERP4US_ENV_FILE"
export ERP4US_IDENTITY_DIR="$model/.dev-auth"
export ERP4US_TEST_IDENTITY_DIR="$ERP4US_IDENTITY_DIR"
sh "$backend/scripts/init-dev.sh"
# Export the generated values so any inherited DEV_* setting cannot win.
set -a
# shellcheck source=/dev/null
source "$ERP4US_ENV_FILE"
set +a

# Hold the loopback sockets until allocation is complete so the browser server
# and the separate Master Data restore get distinct ports from the source stack.
ports=$(python3 - <<'PY'
from contextlib import ExitStack
import socket

with ExitStack() as stack:
    listeners = [stack.enter_context(socket.socket()) for _ in range(8)]
    for listener in listeners:
        listener.bind(("127.0.0.1", 0))
    print(*(listener.getsockname()[1] for listener in listeners))
PY
)
read -r ERP4US_PORT ERP4US_RESTORE_PORT ERP4US_MANUFACTURING_PORT \
    ERP4US_DIAGNOSTICS_PORT ERP4US_SALES_PORT ERP4US_INVENTORY_PORT ERP4US_PROCUREMENT_PORT ui_port <<< "$ports"
export ERP4US_PORT ERP4US_RESTORE_PORT ERP4US_MANUFACTURING_PORT \
    ERP4US_DIAGNOSTICS_PORT ERP4US_SALES_PORT ERP4US_INVENTORY_PORT ERP4US_PROCUREMENT_PORT

for stage in base delivery manufacturing diagnostics sales confirmation inventory procurement; do
    printf 'Validate Compose model: %s\n' "$stage"
    case "$stage" in
        base)          "${compose[@]}" config --quiet ;;
        delivery)      "${compose[@]}" "${delivery[@]}" --profile operator config --quiet ;;
        manufacturing) "${compose[@]}" "${manufacturing[@]}" --profile seed config --quiet ;;
        diagnostics)   "${compose[@]}" "${diagnostics[@]}" config --quiet ;;
        sales)         "${compose[@]}" "${sales[@]}" config --quiet ;;
        confirmation)  "${compose[@]}" "${confirmation[@]}" config --quiet ;;
        inventory)     "${compose[@]}" "${inventory[@]}" --profile seed config --quiet ;;
        procurement)   "${compose[@]}" "${procurement[@]}" config --quiet ;;
    esac
done
if "$check_config"; then
    exit 0
fi

(cd "$ui" && npm ci && npx playwright install --with-deps chromium)
export ERP4US_DIAGNOSTICS_UI_DIR="$ui"

for owner in master-data article-delivery manufacturing diagnostics sales inventory procurement; do
    image="$COMPOSE_PROJECT_NAME-$owner"
    printf 'Build owner image: %s\n' "$owner"
    docker buildx build --load --tag "$image" \
        --file "$backend/services/$owner/Dockerfile" "$backend"
    images+=("$image")
done

integration="$backend/tests/integration"
export ERP4US_DIAGNOSTICS_FIXTURE_DIR="$integration"
python3 "$integration/identity_fixture.py"
ERP4US_RUNTIME_DIAGNOSTICS_E2E=1 PYTHONPATH="$integration" \
    python3 "$platform/tests/integration/prepare_runtime_diagnostics.py"
stack_started=true
docker compose up --no-build --wait --wait-timeout 90
python3 "$integration/smoke.py" --restart --outbox --units --restore
python3 "$integration/partners.py"
docker compose "${delivery[@]}" up --no-build -d
python3 "$integration/delivery.py"
python3 "$integration/config.py"

docker compose "${manufacturing[@]}" up --no-build -d manufacturing
docker compose "${manufacturing[@]}" run --rm -T manufacturing-seed
docker compose "${manufacturing[@]}" run --rm -T manufacturing-seed
docker compose "${manufacturing[@]}" run --rm -T master-data-seed
docker compose "${manufacturing[@]}" run --rm -T master-data-seed
python3 "$integration/manufacturing.py"
python3 "$integration/preview_partners.py"
docker compose "${diagnostics[@]}" up --no-build -d diagnostics
python3 "$integration/diagnostics.py"
ERP4US_RUNTIME_DIAGNOSTICS_E2E=1 PYTHONPATH="$integration" \
    python3 "$platform/tests/integration/runtime_diagnostics.py"

docker compose "${sales[@]}" up --no-build -d sales
python3 "$integration/sales_drafts.py"
docker compose "${confirmation[@]}" up --no-build -d sales-relay
python3 "$integration/sales_confirmation.py"
docker compose "${inventory[@]}" up --no-build -d inventory
docker compose "${inventory[@]}" run --rm -T inventory-seed
docker compose "${inventory[@]}" up --no-build -d inventory-worker
python3 "$integration/sales_inventory.py"

# The terms flag also runs the manual draft and preview suites. With budget
# approval and issuance enabled, procurement_terms.py runs procurement_issuance.py,
# which verifies the v2 read and preview against immutable approved terms,
# including a 503 for inconsistent issuance evidence, and exercises the
# compatible v1 preview, explicit confirmation, restart and replay.
docker compose "${procurement[@]}" up --no-build -d inventory-plan-relay procurement procurement-worker
ERP4US_PROCUREMENT_E2E=1 ERP4US_PURCHASE_TERMS_E2E=1 ERP4US_PIPELINE_DIAGNOSTICS_E2E=1 \
    ERP4US_BUDGET_APPROVAL_E2E=1 ERP4US_PURCHASE_ISSUANCE_E2E=1 \
    python3 "$integration/material_plan.py"

# Use the existing owner ports and the same disposable issuer as the HTTP proofs.
CI=1 ERP4US_REAL_OIDC_E2E=0 ERP4US_MANUAL_DRAFT_E2E=1 ERP4US_PLAYWRIGHT_FIXTURE_PORT="$ui_port" \
    npm --prefix "$ui" run test:e2e -- --workers=1 --trace=off tests/manual-purchase-live.spec.ts

# Reuse the exact pinned Master Data build for the separate signed install proof.
# Stop the earlier disposable stack before starting the CLI-owned projects.
"${compose[@]}" --profile '*' "${procurement[@]}" -f compose.diagnostics.yaml down --volumes --remove-orphans
stack_started=false
if [[ -z "$erpctl" ]]; then
    (cd "$platform" && cargo build --locked -p erpctl)
    erpctl="$platform/target/debug/erpctl"
fi
python3 "$platform/tests/integration/erpctl_install.py" \
    --erpctl "$erpctl" \
    --master-data-image "$ERP4US_MASTER_DATA_IMAGE" \
    --identity-fixture "$integration/identity_fixture.py"

printf 'Synthetic business stages verified by the live checks:\n%s\n' "$scenario_report"
