#!/usr/bin/env bash
set -euo pipefail

variant=${1:?image variant required}
test "$(id -u)" -ne 0
test "$(pwd)" = /workspace
test -w "$HOME"
git --version
python3 --version

case "$variant" in
    base) ;;
    backend)
        test "$(rustc --version | cut -d ' ' -f 2)" = "$(sed -n 's/^channel = "\(.*\)"/\1/p' rust-toolchain.toml)"
        sh scripts/quality/check.sh --rust
        ;;
    sdk|platform)
        test "$(rustc --version | cut -d ' ' -f 2)" = "$(sed -n 's/^channel = "\(.*\)"/\1/p' rust-toolchain.toml)"
        cargo metadata --locked --format-version 1 >/dev/null
        cargo fmt --all -- --check
        cargo clippy --workspace --all-targets --locked -- -D warnings
        cargo test --workspace --locked
        if [[ "$variant" == sdk ]]; then
            # Same ignored broker tests as messaging.sh; CI owns the network and fixtures.
            : "${NATS_TEST_URL:?isolated SDK smoke broker required}"
            docker --version
            cargo test --locked --workspace --test broker -- --ignored
            uv venv --python /usr/bin/python3 "$HOME/contracts"
            uv pip install --python "$HOME/contracts/bin/python" -r tests/contracts/requirements.txt
            "$HOME/contracts/bin/python" tests/contracts/check.py
            "$HOME/contracts/bin/python" -B tests/contracts/test_article_reader.py -v
        else
            cargo build --locked -p erpctl
            python3 -B tests/integration/self_host.py --erpctl target/debug/erpctl --check-config
            docker --version
            docker compose version
            docker buildx version
            legacy=infrastructure/compose/legacy
            docker compose --project-directory . --env-file tests/quality/compose.env -f "$legacy/compose.yaml" -f "$legacy/compose.delivery.yaml" config --quiet
            COMPOSE_PROJECT_NAME=erp4us-diagnostics-syntax \
            ERP4US_DIAGNOSTICS_ARTIFACT_DIR=/tmp/erp4us-diagnostics-syntax \
            DEV_MANUFACTURING_MONGO_PASSWORD=syntax-fixture \
                docker compose --project-directory . --env-file tests/quality/compose.env -f "$legacy/compose.yaml" \
                    -f "$legacy/compose.delivery.yaml" -f "$legacy/compose.manufacturing.yaml" \
                    -f "$legacy/compose.diagnostics.yaml" -f "$legacy/compose.diagnostics-observer.yaml" config --quiet
            python3 -m unittest discover -s tests/integration -p test_preview_observer.py
            python3 -m unittest discover -s tests/integration -p test_rehearsal_scenario.py
        fi
        git diff --exit-code -- Cargo.lock
        ;;
    ui|website)
        test "$(node --version)" = "v$(sed 's/^v//' .nvmrc)"
        npm --version
        npm ci
        npm audit --audit-level=high
        if [[ "$variant" == ui ]]; then
            test "$(node -p 'require("playwright-core/package.json").version')" \
                = "$(node -p 'require("/opt/playwright/playwright-core/package.json").version')"
            python3 scripts/quality/check-ui-format.py
            npm run lint
            npm run typecheck:tests
            npm run build
            npm run test:e2e -- --grep-invert 'real API:'
        else
            npm run verify
            GITHUB_SNAPSHOT=tests/fixtures/github.json npm run build
            npm run links
            node /smoke/website-playback.cjs
        fi
        git diff --exit-code -- package-lock.json
        ;;
    *) printf 'Unknown smoke variant: %s\n' "$variant" >&2; exit 2 ;;
esac
