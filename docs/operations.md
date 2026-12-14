# Operations

Installing, updating, backing up and stopping erp4us (synthetic data only; no
production release yet). Formats: [release-manifest.md](release-manifest.md).

## Ground rules

- Linux amd64, Docker Engine + Compose plugin, a local Unix-socket daemon. Use
  one daemon and one Compose project name for the life of an installation.
- Every release input is verified against a trust policy whose SHA-256
  (`TRUST_SHA256`) comes from trusted operator configuration, never from the
  download. There is no unsigned shortcut, including for the demo.
- Images are pulled by digest; hosts never build. Only loopback is published.
- Keep work directories, `operator.json`, generated credentials, TLS keys and
  resolved Compose snapshots private (mode `0700`/`0600`), out of Git and logs.
- Never run `docker compose down --volumes` on a retained installation.

## erpctl

Build: `cargo build --locked --release -p erpctl`. Global flags: `--root DIR`
(default `/var/lib/erp4us`, private, operator-owned) and `--output text|json`.
Errors go to stderr as `{code, message}`; check the exit code first.

| Command | Purpose |
|---|---|
| `version`, `doctor` | CLI version; check config, Compose plugin and `/var/run/docker.sock`. |
| `init --profile development\|demo\|production [--channel nightly\|preview\|stable] [--dry-run]` | Create `deployment.json` (ID, profile, channel; no secrets). `production` → `stable` only; others default to `nightly`. |
| `config validate`, `config show` | Inspect local metadata. |
| `release validate <manifest> [--sha256] [--signature --public-key] [--channel] [--from]` | Format/digest check only; authorizes nothing. |
| `release verify --manifest --signature --trust-policy --trust-sha256 --channel` | Verify a signed release offline. |
| `release verify-bundle --manifest --signature --trust-policy --trust-sha256 --bundle DIR <scope flag> [--compose-output FILE [--operator-config FILE]]` | Verify an alpha bundle and write the resolved Compose snapshot. Scope flags: `--restricted-development-alpha`, `--domain-alpha-rehearsal`, `--domain-alpha-private`, `--alpha3-restricted-private`. |
| `install --manifest --signature --trust-policy --trust-sha256 [--port 8080] [--dry-run]` | Install the loopback Master Data development stack (`mongo` + `master-data`). `development` profile only. |
| `status [--require-ready]`, `start`, `stop`, `restart` | State (`not_installed`, `install_incomplete`, `installed`, `recovery_required`) and lifecycle of that stack. No pulls, no container creation. |
| `update plan --from VERSION …`, `update download [--dry-run] …`, `update status [--recovery]` | Plan, prefetch and inspect a signed update. |
| `update install --source-manifest --source-signature … (--dry-run\|--yes)`, `update recover --yes` | Apply a migration-free update of Master Data; reconcile an interrupted one. |
| `update plan-component …`, `alpha prepare\|attest\|plan-component\|apply-component\|recover-component …` | Selective image override planning for an alpha fixture (see `--help`). |
| `backup create\|list`, `backup verify BUNDLE`, `backup restore BUNDLE --yes` | Master Data backup/restore. |
| `reset plan\|preflight --deployment-id …` | Read-only demo reset scope; never executes a reset. |
| `runtime-versions --project NAME [candidate …]` | Recorded and candidate platform version for observers. |
| `restart-agent serve --socket PATH`, `restart-agent recover --operation-id UUID` | Local Diagnostics restart adapter (Linux). |

Exit codes: `2` usage, `3` I/O, `4` digest/trust denial, `5` incompatible,
`6` invalid input, `7` not initialized, `8` conflict/lock/recovery required,
`9` Docker or readiness failure.

### Install the development stack

```sh
erpctl --root "$ROOT" init --profile development
erpctl --root "$ROOT" doctor --output json
erpctl release verify --channel nightly --manifest release.json --signature release.statement.json \
  --trust-policy "$TRUST_POLICY" --trust-sha256 "$TRUST_SHA256" --output json
erpctl --root "$ROOT" install --manifest release.json --signature release.statement.json \
  --trust-policy "$TRUST_POLICY" --trust-sha256 "$TRUST_SHA256" --port 8080 --dry-run --output json
```

First place the OIDC policy and JWKS at `$ROOT/.dev-auth/identity-policy.json`
and `$ROOT/.dev-auth/issuer-jwks.json`. Without `--dry-run` it generates DB
credentials and succeeds once loopback readiness responds; retry a failure with
the same manifest and port. `start` never recreates a removed container.

### Update

```sh
erpctl --root "$ROOT" update plan --from "$INSTALLED_VERSION" \
  --manifest candidate.json --signature candidate.statement.json \
  --trust-policy "$TRUST_POLICY" --trust-sha256 "$TRUST_SHA256" --output json
erpctl --root "$ROOT" update download --manifest candidate.json --signature candidate.statement.json \
  --trust-policy "$TRUST_POLICY" --trust-sha256 "$TRUST_SHA256"
erpctl --root "$ROOT" backup create --output json
erpctl --root "$ROOT" update install \
  --source-manifest installed.json --source-signature installed.statement.json \
  --manifest candidate.json --signature candidate.statement.json \
  --trust-policy "$TRUST_POLICY" --trust-sha256 "$TRUST_SHA256" --yes
```

The candidate needs a direct `migration: none` path, the same MongoDB image and
unchanged schema/protocol/dataset versions; only Master Data is replaced. Keep
the old manifest pair and image. On `recovery_required`, stop clients and run
`update recover --yes` (`update status --recovery` shows the target); never
delete the marker by hand.

### Back up and restore

```sh
erpctl --root "$SOURCE_ROOT" backup create --output json   # reports the bundle path
erpctl backup verify "$BUNDLE"
erpctl --root "$TARGET_ROOT" backup restore "$BUNDLE" --yes
```

Only the `master_data` database is covered; `create` stops Master Data while
it runs. Bundles are unencrypted. Restore into a separate empty deployment of
the same signed release; after a partial restore (`recovery_required`) keep it
stopped and restore into a fresh one.

## Alpha and demo profiles

The demo (`demo.erp4us.cloud` / `auth.erp4us.cloud`) and private alphas run a
signed, pull-only bundle: `manifest.json`, `compose.json`, `inventory.json`,
`erpctl`, plus a detached statement. There is no `compose.yaml` on the host;
the installer writes the verified model to `$WORK/verified.compose.json`.

| Profile flag | Use |
|---|---|
| `--domain-alpha-rehearsal` | Disposable VM, synthetic `.test` origins, torn down afterwards. |
| `--domain-alpha-private` | Persistent install reachable only through authenticated private access. |
| `--alpha3-restricted-private` | Alpha.3 multi-company Demo candidate, private access. |

**Prepare.** `scripts/plan-alpha-candidate.py <profile> --propose-domain-review`
renders a proposal; after approval, rerun with `--review APPROVAL --verifier
"$ERPCTL" --output-dir "$BUNDLE"`, add `erpctl` and have the approved signer
sign `manifest.json`. The review binds both origins, edge port, a named stop
owner, the access decision and an expiry of at most seven days.

**Install (host).** Needs Docker, Compose, Python 3, OpenSSL and curl; no
source tree. Provide a PEM chain, key and CA bundle valid for both names.

```bash
installer=(python3 -B rehearse-alpha-product.py --domain-alpha-private --erpctl "$ERPCTL"
  --manifest "$BUNDLE/manifest.json" --signature "$STATEMENT" --bundle "$BUNDLE"
  --inputs "$INPUTS" --trust-policy "$POLICY" --trust-sha256 "$TRUST_SHA256" --project "$PROJECT")
"${installer[@]}" --work "$PREPARE_WORK" --prepare-only   # verify and render, no Docker
"${installer[@]}" --work "$WORK" --tls "$CERT_CHAIN" "$PRIVATE_KEY" "$CA_BUNDLE"
```

The runner (`scripts/rehearse-alpha-product.py`) pulls by digest, checks image
identity, writes secrets to `$WORK/operator.json`, stages config volumes, checks
OIDC and starts without build or pull. **Status, stop, resume:**

```bash
unset DOCKER_CONTEXT COMPOSE_FILE COMPOSE_PROJECT_NAME COMPOSE_ENV_FILES COMPOSE_DISABLE_ENV_FILE
(cd "$WORK" && docker compose ps --all)
(cd "$WORK" && docker compose stop)
"$ERPCTL" release verify-bundle --domain-alpha-private --manifest "$BUNDLE/manifest.json" \
  --signature "$STATEMENT" --bundle "$BUNDLE" --trust-policy "$POLICY" --trust-sha256 "$TRUST_SHA256" \
  --operator-config "$WORK/operator.json" --compose-output "$CHECK/compose.json"
cmp "$CHECK/compose.json" "$WORK/verified.compose.json"
resume=(docker compose up -d --no-deps --no-recreate --no-build --pull never --wait --wait-timeout 180)
(cd "$WORK" && "${resume[@]}" mongo nats && "${resume[@]}" preview-identity master-data \
  manufacturing inventory procurement sales diagnostics article-relay article-receipts \
  inventory-worker inventory-plan-relay procurement-worker sales-relay workspace-ui domain-edge)
```

Re-verifying rejects an expired review. Resume stores first; never use
`docker compose start` (it reruns seeds). Upgrade, backup and certificate
rotation are unsupported here: install a new bundle into a new project.

## TLS and public ingress

The bundle's `domain-edge` (the Workspace nginx image with a read-only config)
is the only published port, `127.0.0.1:443` (or the reviewed `EDGE_PORT`).
It serves both origins by SNI/Host: the Workspace shell, `/demo-oidc.json`
(`workspaceOrigin`, `issuer`, `clientId`) and an allowlist of owner API routes;
on the identity origin only realm discovery, OIDC, login and assets. Keycloak
admin/master realm, management, stores and owner ports are never published.

For the public demo, Traefik terminates client TLS on the external interface
address (not wildcard `:443`) with one exact router per hostname, then
re-encrypts to `https://127.0.0.1:443` with a `serversTransport` per host
(`serverName` = hostname, `rootCAs` = private edge CA, verification on,
`passHostHeader: true`, no path rewrite). Add per-client rate limiting (e.g.
5 req/s, burst 20), finite timeouts and a 16 KiB body limit; do not trust
forwarded headers or attach retries. The edge additionally limits each host to
10 req/s (burst 30, 16 in flight) and Article registration to 2/min globally.
Render the public edge config for review with
`python3 -B scripts/render-public-demo-edge.py`; its behaviour is tested by
`bash tests/integration/public_demo_fixture.sh`.

Put Docker data (including containerd snapshots and logs) on a hard-capped
filesystem, use `local` logging with `max-size=10m`, `max-file=3`, and close
both routers at 75 % of the cap or on any store/health failure. To stop the
public demo: disable both Traefik routers, verify they are closed, then
`docker compose stop` as above. Reopen only after resume checks pass.

## Container topology

Development Compose (`compose.yaml` plus overlays, images built from the
Backend) and the signed alpha model share these services. One MongoDB holds a
logical database per owner (single-member replica set, no failover); one NATS
with JetStream carries events.

| Service | Role | Dev overlay / loopback port | Volume |
|---|---|---|---|
| `mongo` (+ `mongo-init`, `*-db-init`) | Database, replica set and per-owner users | `compose.yaml` | `mongo-data` |
| `nats` (+ `delivery-init`) | Broker, streams and durables | `compose.delivery.yaml` | `jetstream-data` |
| `master-data` (+ seed) | Articles, partners | `compose.yaml` :8080 | — |
| `manufacturing` (+ seed) | Products, BOMs | `compose.manufacturing.yaml` :8090 | — |
| `diagnostics` | Health/runtime reads | `compose.diagnostics.yaml` :8091 | — |
| `sales`, `sales-relay` | Orders; publishes confirmed orders | `compose.sales.yaml`, `compose.sales-events.yaml` :8092 | — |
| `inventory`, `inventory-worker`, `inventory-plan-relay` | Stock, reservations, material plans | `compose.inventory.yaml` :8093 | — |
| `procurement`, `procurement-worker` | Purchase proposals and orders | `compose.procurement.yaml` (+ `compose.procurement-approvals.yaml`) :8094 | — |
| `article-relay`, `article-receipts` | Article outbox → NATS → receipts | `compose.delivery.yaml` | — |
| `preview-identity` | Keycloak (synthetic realm) | `compose.preview-identity.yaml` :9443 | `preview-identity-data` |
| `workspace-ui`, `domain-edge` | Workspace UI and TLS edge | alpha bundle only, `127.0.0.1:443` | — |

Other overlays: `compose.diagnostics-observer.yaml`/`compose.runtime-observer.yaml`
(read-only artifact from `scripts/observe-preview-runtime.py`) and
`compose.private-identity-directory.yaml`. Validate without starting:
`docker compose --env-file tests/quality/compose.env -f compose.yaml -f compose.delivery.yaml config --quiet`.
