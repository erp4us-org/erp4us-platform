# Configurable pull-only domain alpha

Platform [#105](https://github.com/erp4us-org/erp4us-platform/issues/105) adds two separately signed, synthetic-data profiles:

| Profile | Scope | Review needed before signing |
|---|---|---|
| `domain-alpha-rehearsal` | Dedicated disposable Linux amd64 VM; disconnected runtime and probe namespaces; teardown with `down --volumes` | A current review of the exact domain topology, store findings and isolation controls. The loopback alpha.1 review does not cover this model. |
| `domain-alpha-private` | Persistent development installation on a dedicated Linux amd64 host, reachable only through operator-authenticated private access | A separate review of the exact access path, images, findings and controls, plus an explicit installation decision. Neither isolated review is valid here. |

Both use one `127.0.0.1:443` TLS edge and two distinct operator-selected canonical HTTPS DNS origins, with no explicit port, path, wildcard or query. Private clients must resolve both names to the approved access path; preserve SNI/Host and end-to-end TLS (for example, forward TCP through authenticated host access). Do not advertise either origin on public ingress. An untrusted client must not be able to reach the edge outside the access control. The TLS edge routes Workspace API requests through the pinned UI's same-origin owner routing, permits only the existing read-only `/v1/admin` diagnostics routes (owners still authorize them), and exposes only the selected realm's login/OIDC paths and assets on the Keycloak origin. Keycloak administration/management, Database, NATS, and direct owner ports have no host binding. No Registry or AI is enabled.

The identity origin derives the exact issuer `/realms/erp4us-preview`. The pinned synthetic grants, `erp4us-master-data` audience and public client `erp4us-workspace` are retained. The realm uses S256, the exact Workspace `/auth/callback` and `/local-access` logout return URI, and one Workspace web origin. The production URL, issuer and grants cannot be chosen by the browser or a client request. Origins are selected when preparing a reviewed bundle; changing either needs a new review and clean installation. The existing alpha.1 tag and explicit loopback mode retain their own scopes.

## Exact image intake and decisions

Use the immutable [nine publication pins](../../infrastructure/alpha/product-intake-94.json) and [two store pins](../../infrastructure/alpha/restricted-development-alpha.json) from alpha.1. The seven backend roles (`article-delivery`, `diagnostics`, `inventory`, `manufacturing`, `master-data`, `procurement`, `sales`) and `preview-identity` need no known binary change for these origins; owner verification reads the local issuer policy and JWKS. The reviewed MongoDB and NATS amd64 digests are reuse candidates pending the applicable review below.

**Required replacement:** alpha.1 `workspace-ui` hardcodes loopback and is rejected by the domain planner. The [alpha.2 intake and operator handoff](alpha2-operator.md) records the verified replacement manifest/config digest, source revision and exact-image owner evidence for the pinned Backend. The same replacement image serves Workspace and runs the edge with a separate read-only configuration, retaining same-origin owner paths, `nginx`, UID 101 and `/healthz`. The full exact-set domain installation still needs scoped qualification.

The public, same-origin `/demo-oidc.json` follows the [UI HTTPS contract](https://github.com/erp4us-org/erp4us-ui/blob/0339ccacffa0a9a950a70506b896f0dde55d62b9/docs/workspace-https-runtime.md) and contains exactly these three keys, without credentials:

```json
{
  "workspaceOrigin": "https://workspace.example.test",
  "issuer": "https://auth.example.test/realms/erp4us-preview",
  "clientId": "erp4us-workspace"
}
```

`workspaceOrigin` must equal the browser's exact HTTPS origin. The alpha.1 loopback profile still serves only `issuer` and `clientId`.

### Store and access review

The [alpha.1 assessment](restricted-development-alpha.md#store-risk-review) inventories material third-party findings: 36 fixable HIGH and one CRITICAL for the pinned MongoDB image and 23 fixable HIGH for NATS. Those counts describe that scan only. Review current exact image findings and whether the same call paths and controls apply. The private synthetic profile still starts Keycloak in Preview mode, imports a fixed realm into local storage, uses a locally staged JWKS and allows traffic from authenticated private users. The MongoDB and NATS application sockets are reachable from co-resident services; review pre-authentication exposure and the consequences of a compromised browser-facing component. Keep MongoDB bootstrap/user boundaries, NATS subject permissions, no external listener or monitoring exposure, no backup-tool execution and no injected data/imports. The restricted alpha.1 expiry and its offline call-path assumptions are not a persistent access decision.

For private scope, `access-review.md` records reviewer and decision, exact model/edge and image/config digests, intended authenticated user and machine population, observed bind and access-control evidence (including outside denial), egress expectations, applicable scan/expiry/remediation and an owner to stop the stack or replace the affected digest. It must address what changes when the runtime remains connected and runs continuously. Unresolved materially exploitable findings block access. If either store cannot be approved for this scope under the existing development policy, supply a separately reviewed replacement for that role. The installer requires the hash-bound record and an independently trusted **private-scope** signature. Use separate trust policies for isolated and private candidates. Both use the existing seven-day maximum store review window; stop before expiry unless a refreshed review and signed bundle for the same installation are verified. No claim is made of approval for private use, public exposure, or production.

## Prepare and sign

On the review workstation, build `erpctl` from the exact reviewed Platform revision and use the [public evidence collector](restricted-development-alpha.md#plan-sign-and-rehearse) with `--candidate 2`. Provide the content-addressed published/replacement amd64 manifests and configs, static owner inputs, exact store reports and owner-derived `release-metadata.json`. If scans or store digests change, obtain and review fresh evidence for those exact subjects. The alpha.1 collector only collects the old image set and scan pins; add separately obtained domain replacement evidence to the evidence directory. Keep the owner revisions and the planned platform revision in the evidence record.

The review JSON uses the [existing per-store fields](../../infrastructure/alpha/restricted-development-alpha.json) with current dates/findings. Set `profile`, `origins` (`workspace`, `identity`), and `workspace` with `manifest`, `config`, `revision`, `backend_revision`, `service_version`, `provenance_sha256`, `sbom_sha256`, `scan_sha256`. Place the owner evidence under those bare SHA-256 filenames. In private scope also specify `access_review_sha256` for `evidence/access-review.md`. The review must pin the publication index, resulting Compose model and edge config. To generate the exact model and edge for review, start with empty `compose_sha256` and `edge_sha256` and invoke the planner below with `--propose-domain-review` and the input file's SHA-256; it emits `review.json`, `compose.json` and `edge.conf` without a manifest. Obtain the completed review's digest independently after approval.

```bash
# PROFILE is domain-alpha-rehearsal or domain-alpha-private.
python3 -B scripts/plan-alpha-candidate.py "--$PROFILE" \
  --review reviewed-domain.json --review-sha256 "$RISK_REVIEW_SHA256" \
  --release evidence/release-metadata.json --evidence-dir evidence \
  --erpctl "$ERPCTL" --verifier "$ERPCTL" --minimum-free-bytes 4294967296 \
  --output-dir bundle
cp "$ERPCTL" bundle/erpctl
```

Sign the exact manifest with the [existing Ed25519 statement format](../rfc/platform-release-trust.md#signed-release-statement) using the separately approved development signer for that scope. Distribute the statement, bundle and `evidence/static` inputs, and the reviewed `scripts/rehearse-alpha-product.py`, `scripts/alpha_domain.py`, and `scripts/alpha_product.py` together. The target needs Docker Engine, Compose, Linux amd64, Python 3, OpenSSL and curl; no owner source tree, compiler or image builds. Obtain the trusted verifier and trust-policy digest independently. `--prepare-only` on the Python command below authenticates and renders without Docker or TLS files; use a different fresh work directory for the actual installation. `erpctl release verify-bundle` needs the explicit matching scope flag; ordinary verification and other alpha lifecycle flows cannot consume either profile.

## Private install, status, stop and start

These are steps for a separately authorized private installation. Prepare the host access boundary first. Use a fresh private work directory and project, and a trusted local Unix-socket daemon. Provide operator-owned PEM full chain, key and trust bundle valid for both chosen names. Do not mount credentials or certificate files from an existing environment into a rehearsal.

```bash
python3 -B rehearse-alpha-product.py --domain-alpha-private \
  --erpctl "$ERPCTL" --manifest bundle/manifest.json --signature statement.json \
  --bundle bundle --inputs evidence/static --trust-policy policy.json --trust-sha256 "$TRUST_SHA256" \
  --project "$COMPOSE_PROJECT_NAME" --work "$WORK" \
  --tls "$CERT_CHAIN" "$PRIVATE_KEY" "$CA_BUNDLE"
```

Install pulls only signed digest references, verifies the local config identity, creates containers without running seeds yet, stages the reviewed configuration and operator inputs, checks TLS discovery/JWKS, and starts the stack with no build or implicit pull. If Docker's local ID is the direct manifest digest (containerd store), the runner hashes both original OCI metadata blobs from the local image export and checks their link and platform before starting. The classic store compares the image ID to the reviewed config hash directly. The verification works without retrieving fresh registry metadata at startup. Exports need temporary space (`$TMPDIR`). The initial known volume owners are MongoDB (`mongo-data`), NATS JetStream (`jetstream-data`) and Keycloak (`preview-identity-data`). Keep `$WORK`, the project name and the daemon stable; the private work directory holds operator configuration, TLS material and generated synthetic credentials. Verify the signed statement, reachability and application login from the approved client path before granting users access. An unsuccessful install may leave project resources for diagnosis; stop that project using its snapshot before deciding how to retry.

The installer writes `$WORK/.env` with just the Compose file and project name. Use it with the verified Compose snapshot for day-to-day operations. From a shell with `DOCKER_HOST` pointing to the same local Unix socket as installation (or unset for its default), run:

```bash
unset DOCKER_CONTEXT COMPOSE_FILE COMPOSE_PROJECT_NAME COMPOSE_ENV_FILES COMPOSE_DISABLE_ENV_FILE
(cd "$WORK" && docker compose ps --all)
(cd "$WORK" && docker compose stop)
```

Before starting retained containers, confirm with `ps --all` that every installed container is present; a missing container is outside this stop/start procedure. Re-verify the private bundle and compare its newly rendered snapshot with the installed one. This rejects an expired review before resuming the service. Use `up --no-deps --no-recreate` for the long-running services: `docker compose start` also starts their completed seed dependencies. Wait for the stores first, then resume the application. Run status and TLS-verified Workspace/Keycloak checks again. Run from the directory containing the staged `bundle/`, `statement.json` and `policy.json`; run the status/stop environment setup above first.

```bash
CHECK=$(mktemp -d "$TMPDIR/domain-resume.XXXXXXXX")
"$ERPCTL" release verify-bundle --domain-alpha-private \
  --manifest bundle/manifest.json --signature statement.json \
  --bundle bundle --trust-policy policy.json --trust-sha256 "$TRUST_SHA256" \
  --operator-config "$WORK/operator.json" --compose-output "$CHECK/compose.json" &&
cmp -s "$CHECK/compose.json" "$WORK/verified.compose.json" &&
(
  cd "$WORK" &&
  docker compose config --services > "$CHECK/expected-services" &&
  docker compose ps --all --services > "$CHECK/installed-services" &&
  diff -u <(sort "$CHECK/expected-services") <(sort "$CHECK/installed-services") &&
  resume=(docker compose up -d --no-deps --no-recreate --no-build --pull never --wait --wait-timeout 180) &&
  "${resume[@]}" mongo nats &&
  "${resume[@]}" preview-identity master-data manufacturing inventory procurement sales \
  diagnostics article-relay article-receipts inventory-worker inventory-plan-relay \
  procurement-worker sales-relay workspace-ui domain-edge
)
```

`stop` preserves data and configuration volumes. Do not use `down --volumes` on a retained installation. Upgrade, backup/restore, component replacement, reset, certificates/JWKS rotation and recovery guarantees are outside this first-install profile.

## Isolated domain qualification

Reuse the [reviewed disposable-host driver and its isolation checks](restricted-development-alpha.md#standalone-live-lane--only-after-risk-and-isolation-review). Install `certutil` on that VM before isolation. In the non-root probe user's `product/` checkout, prepare the replacement Workspace's exact source revision, locked Playwright dependencies and pinned Chromium as in the loopback rehearsal. Use synthetic `.test` names for both origins. The driver prepares and signs a new local development bundle, and launches the probe with the temporary CA trusted in its private Chromium NSS store.

```bash
sudo env -i "PATH=$PATH" "TMPDIR=$ROOT_TMPDIR" "COMPOSE_PROJECT_NAME=$COMPOSE_PROJECT_NAME" \
  /bin/bash scripts/restricted-alpha-host.sh --domain-reviewed "$REVIEWED_SHA" \
  "$RISK_REVIEW_SHA256" "$REVIEWED_EVIDENCE_INDEX_SHA256" "$ERPCTL" \
  "$CI_EVIDENCE" "$PROBE_ROOT" "$PROBE_USER" "$SANITIZED_RESULT" "$DOMAIN_RISK_REVIEW"
```

The domain probe checks certificate validation, exact PKCE callback/logout, real OIDC and user switching, Keycloak admin denial, a synthetic Article write, classic search and owner readback, a Manufacturing read, auditor role/tenant denials, and repeat readback after stop/start with the same project volumes. The driver checks isolation before creating containers, uses the single loopback TLS forward and cleans up the disposable project with `down --volumes`. Run each reviewed origin pair on a fresh isolated fixture. Record exact head, manifest and scope, platform and verified image/config digests, summarized probe results, retention and teardown. Keep generated configuration, passwords, certificate keys and raw browser results outside evidence artifacts.
