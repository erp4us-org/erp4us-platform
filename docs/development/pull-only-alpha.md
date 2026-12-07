# Pull-only development alpha qualification

Status: platform intake and the restricted runtime model are available
([Platform #73](https://github.com/erp4us-org/erp4us-platform/pull/73)).
The [first qualification review (#80)](https://github.com/erp4us-org/erp4us-platform/issues/80)
found no complete, verified registry image set. No product manifest was
signed and no product install was qualified. For today's operator-only
workflow, use the [restricted source rehearsal](restricted-demonstrator.md).

## Producer intake

Start with the exact source combination in the [Platform scenario](../../scripts/rehearsal/scenario-v1.json): Backend `8a4e0c15dfb205e547fd6530769a40a1453aed0b`, UI `6cf37585e9379ed1472c4e923084235a9bc130ed` and Backend-locked SDK `4a70a6cd851de3d85a718b986c188ae4adea794f`. These pins establish source compatibility evidence. An owner may supply later reviewed revisions; qualify the resulting set together. The SDK is a build input, not a runtime image.

| Runtime input | Available evidence | Required owner handoff |
|---|---|---|
| Master Data, Article Delivery, Inventory, Procurement, Manufacturing, Sales and Diagnostics | [Backend main attempt `47722895378/1`](https://github.com/erp4us-org/erp4us/actions/runs/47722895378/attempts/1) at `c4885cc69580ee82af80343aeb8cb99f80ede924` passed the aggregate, OIDC and candidate jobs and uploaded [OCI bundle `16018529185`](https://github.com/erp4us-org/erp4us/actions/runs/47722895378/artifacts/16018529185). | [Backend #301](https://github.com/erp4us-org/erp4us/issues/301), under [#144](https://github.com/erp4us-org/erp4us/issues/144): seven approved GHCR references, successful promotion attempt and pull-back proving manifest/config equality, plus exact-image provenance, SBOM and passing scan. Seed, init, relay and worker containers must reuse their owner's image digest. |
| Configured Preview Keycloak | [Publisher run](https://github.com/erp4us-org/erp4us/actions/runs/47141478750) produced amd64 `ghcr.io/erp4us-org/preview-keycloak@sha256:6516ee25d7eb95cc6eaf222eace815333314d8f52ddae74fcbcaf7d6d1cd9520` at `014ce2eae7cfba52aae415027e45597f6591be14`. The [identity pin](https://github.com/erp4us-org/erp4us/blob/8a4e0c15dfb205e547fd6530769a40a1453aed0b/infrastructure/preview-identity-image.json) matches both publishing input blobs at the scenario revision; the [OIDC consumer job](https://github.com/erp4us-org/erp4us/actions/runs/47679636289/job/146178317500) passed. The #80 anonymous digest pull returned `unauthorized`. | Backend and the package owner confirm approved operator read access on the clean host, provenance, SBOM and a fresh exact-digest scan. Platform provides the restricted realm and client configuration using disposable local credentials. The Java builder and the source-only identity recipe are excluded from the runtime set. |
| Standalone browser workspace | [UI main attempt `47722905808/1`](https://github.com/erp4us-org/erp4us-ui/actions/runs/47722905808/attempts/1) at `29f8f1d5c02dbf3efb8b97cff8ee3645f5592459` uploaded [OCI candidate `16018793497`](https://github.com/erp4us-org/erp4us-ui/actions/runs/47722905808/artifacts/16018793497). The [runtime model](https://github.com/erp4us-org/erp4us-ui/tree/29f8f1d5c02dbf3efb8b97cff8ee3645f5592459/runtime) uses same-origin owner routing and a read-only public OIDC file. | [UI #81](https://github.com/erp4us-org/erp4us-ui/issues/81): approved GHCR reference for the direct amd64 runtime manifest, successful promotion attempt and pull-back matching the qualified manifest/config, plus exact-image provenance, SBOM and passing scan. |
| MongoDB and NATS | The [base](../../compose.yaml) and [delivery](../../compose.delivery.yaml) models pin upstream indexes. In #80, anonymous raw index and `linux/amd64` child manifest bytes matched the index and child digests below. The [dedicated advisory run](https://github.com/erp4us-org/erp4us/actions/runs/46506578332) at these pins failed. | Verify image configs, pull-back and upstream source/provenance, and require passing fresh advisory results for each exact runtime and initializer before acceptance. A manifest read alone does not prove a full image pull or pass the advisory gate. |

Use the existing Backend lifecycle, installation and data issues [#140](https://github.com/erp4us-org/erp4us/issues/140), [#145](https://github.com/erp4us-org/erp4us/issues/145), [#152](https://github.com/erp4us-org/erp4us/issues/152) and [#153](https://github.com/erp4us-org/erp4us/issues/153) for owner work. Coordinate links on Platform #68; Platform does not implement the missing producer workflows.

The [Backend #294 offline handoff](https://github.com/erp4us-org/erp4us/blob/3271c8bc6605b1f0c42e0773db856e5a83634d3f/docs/development/promotion-294/handoff.json)
records eight archive manifest/config pairs from the two attempts above.
Its `preflight-only` disposition and `.invalid` destinations are review
evidence; they cannot be used as registry input. The reviewed UI attempt
tested against Backend `8a4e0c15dfb205e547fd6530769a40a1453aed0b`, while the
archive set is from Backend `c4885cc69580ee82af80343aeb8cb99f80ede924`. The
exact pair still needs integrated qualification. Coordinate final assembly
and executable smoke with [Platform #81](https://github.com/erp4us-org/erp4us-platform/issues/81).
Registry/intent is outside the checked-in restricted profile.

The MongoDB index selected child
`sha256:d819ca7f8e564eb253ae6dc9cac330386c56e6919f3570a74c04f04679433117`
(config `sha256:e5d4f450ea262f258d06f8e1acc476916f21577065d5e57e5f291cdb14a365f6`).
The NATS index selected child
`sha256:e01e9f09c03f60a8ded4785444ec4c5b2fd18a773b8b874daeefeff559119316`
(config `sha256:138f6ccc9fd034c76ac3cee7faed6c5fdb874fd333f477b91f52b4052f6669ce`).
These are observations of the existing pins, not approved alpha inputs.

Open upstream runtime gates: MongoDB advisories [Backend #80](https://github.com/erp4us-org/erp4us/issues/80),
NATS advisories [#83](https://github.com/erp4us-org/erp4us/issues/83) and Keycloak advisories/access
[#121](https://github.com/erp4us-org/erp4us/issues/121). Visitor isolation and public-demo
readiness remain open in [#150](https://github.com/erp4us-org/erp4us/issues/150)
and [#157](https://github.com/erp4us-org/erp4us/issues/157). No published
product image is an input to Platform's #72 fixture tests.

### Prepare an unsigned candidate plan

On a review workstation, obtain each exact run attempt's GitHub REST response
(`gh api repos/OWNER/REPO/actions/runs/RUN/attempts/ATTEMPT`) and its component
evidence. Review the protected branch and workflow, all required CI jobs,
approved registry location, exact direct `linux/amd64` manifest and
pull-back identity. Use the attempt's paginated `/jobs` endpoint to confirm
the required jobs and evidence were produced in that attempt; overall
success after a partial rerun does not establish that. When build and
promotion are separate, retain both exact attempts in the review evidence
and compare the registry manifest and config digests to the producer's.
Verify provenance and SBOM subjects and the passing scan against that image;
also review the source pins, locked SDK, dataset, schemas and protocol
compatibility of the complete set. Store the downloaded run
responses, raw registry manifests and their raw image configs, provenance,
SBOM and scan documents under their lowercase SHA-256 filenames (no `sha256:`
prefix) in an evidence directory. Keep the reviewed producer outputs and
the independent SHA-256 pin of the review JSON as evidence.

The review JSON has `schema_version: 1` and a `runs` array. Each run has:

| Field | Reviewed value |
|---|---|
| `source_repository`, `source_revision`, `source_branch` | `github.com/OWNER/REPO`, exact 40-character Git SHA, and the reviewed protected branch |
| `workflow`, `run_id`, `run_attempt`, `run_sha256` | Workflow path under `.github/workflows/`, positive GitHub IDs and SHA-256 of the exact attempt response |
| `components` | List of `{role, service_version, image, platform, kind, provenance_sha256, sbom_sha256, scan_sha256}`. Set `kind` to `registry_manifest` and `platform` to `linux/amd64`; `image` must be a fully qualified `repository@sha256:…`. The role names are `image_role` in the checked-in profile. |

```sh
python3 scripts/plan-alpha-candidate.py --review review.json \
  --review-sha256 "$REVIEW_SHA256" --evidence-dir evidence \
  --erpctl bundle/erpctl --minimum-free-bytes "$MINIMUM_BYTES" --output-dir unsigned
```

The planner matches successful push/dispatch run receipts to the pinned
review and checks exact evidence bytes by hash, including the direct image
manifest and its linked Linux amd64 config. It cannot infer approval,
verify attestation subjects, or decide scan or compatibility results from
arbitrary producer formats; those checks belong to the reviewer who supplies
the pin. It refuses missing or repeated roles and archives or tags as runtime
inputs. Multiple components can come from the same run; another component
can retain an earlier run, source SHA and digest. Equal digests across roles
are preserved. The same pinned inputs produce identical output bytes.

Move `compose.json` and `inventory.json` from the completed plan alongside
the exact `erpctl` in the bundle. Merge `images` and `alpha_bundle` from
`release-inputs.json` into the schema-2 manifest with independently reviewed
release metadata. Keep the output unsigned until the existing release trust
process approves the exact manifest. The planner neither signs nor invokes
Docker, and the partial files from an interrupted write are not a completed
plan; rerun into a fresh output directory.

## Candidate contract

- Use `0.1.0-alpha.N`, with increasing positive decimal integers and no leading zero, in the existing `nightly` channel for development qualification. Keep each version bound to one exact manifest and image set. Requalify changed bytes as a new candidate. Advertise `amd64` only after a real `linux/amd64` clean-host run.
- Use the [`erpctl` release manifest](../specifications/platform-release-manifest.md) for the version, exact Platform commit, image versions and digest references, compatible architecture, owner database schemas, protocol versions, seed version and declared predecessor paths. Give the first clean-install candidate an empty `upgrade_paths`. Use only fully qualified `repository@sha256:…` references and match every rendered Compose service and one-shot job to its designated manifest image. No tag fallback, source override or artifact substitution.
- The [schema 2 alpha bundle](../specifications/platform-release-manifest.md#schema-2-authenticated-pull-only-alpha-bundle) binds the Compose model, image roles, `erpctl`, producer inventory and free-space declaration to the signed manifest. It selects direct amd64 platform manifests; static fixture inputs reside in the pinned images. Before product qualification, review the actual producer evidence and record the SDK lock and fixture revisions, owner migration identifiers, compatibility constraints and rollback decision under [#68](https://github.com/erp4us-org/erp4us-platform/issues/68).
- Reuse `erpctl release verify` with an independently pinned policy and signed release statement. The existing provider intentionally accepts only `mongo` and `master-data`. Its `update plan` verifies a direct declared path, `update download` prefetches supported deployment images, and `update install` only applies schema-preserving Master Data changes. See [the CLI guide](erpctl.md#deployment-and-update-strategy). None of these commands currently qualifies a full-stack rollout, backup, restore or demo reset.

## Authenticated fixture rehearsal

Use the [existing trust RFC](../rfc/platform-release-trust.md) and supply the
policy SHA-256 independently. From a private, operator-controlled directory
with a trusted verifier:

```sh
erpctl release verify-bundle --manifest manifest.json --signature statement.json \
  --trust-policy policy.json --trust-sha256 "$TRUST_SHA256" \
  --bundle bundle --compose-output verified.compose.json --output json
```

Only use `verified.compose.json` with Compose. Choose a fresh project name,
pass `--env-file /dev/null`, one explicit `-f` and `-p`, and use an isolated
daemon. Run `config --quiet` and check host architecture and free space
before pull. A denied verification does not create the snapshot. An
existing destination is preserved.

Platform CI runs the offline positive and negative checks with disposable
keys. The `alpha-bundle` job in [Pinned runtime rehearsal](../../.github/workflows/runtime-rehearsal.yml)
produces amd64 fixtures from the exact PR head in the same attempt, pushes them to a disposable
loopback registry and removes their local image references. It verifies the
signed bundle and runs Compose `pull`, validates platform, digest reference
and image IDs, starts with `up -d --no-build --pull never`, checks successful
seed exit and loopback HTTP readback from a project-owned volume, verifies
stop preserves the volume, and tears down with `down --volumes`. The job
reports loopback pull and startup separately. This fixture exercise does
not establish a clean product registry pull or real OIDC/UI/business behavior.

### Record the installed baseline of a disposable fixture

[Platform #76](https://github.com/erp4us-org/erp4us-platform/issues/76) adds
`erpctl alpha prepare` and `erpctl alpha attest` for signed, curated profile-2
bundles whose inventory contains only fixture evidence. Run them on a
disposable Linux amd64 daemon with a fresh project name and one operator. Keep
other Docker clients from operating on the project throughout preparation,
startup and attestation. The `erpctl` deployment lock serializes lifecycle
commands in the same root; it does not lock manual Docker operations.

```sh
erpctl --root "$ROOT" init --profile development --channel nightly
erpctl --root "$ROOT" alpha prepare --project "$COMPOSE_PROJECT_NAME" \
  --manifest manifest.json --signature statement.json --bundle bundle \
  --trust-policy policy.json --trust-sha256 "$TRUST_SHA256" --output json

# After checking the bundle's free-space requirement on the Docker host:
docker compose --env-file /dev/null --project-directory "$ROOT" \
  -f "$ROOT/alpha.compose.json" -p "$COMPOSE_PROJECT_NAME" pull
docker compose --env-file /dev/null --project-directory "$ROOT" \
  -f "$ROOT/alpha.compose.json" -p "$COMPOSE_PROJECT_NAME" \
  up -d --no-build --pull never

erpctl --root "$ROOT" alpha attest --project "$COMPOSE_PROJECT_NAME" \
  --manifest manifest.json --signature statement.json --bundle bundle \
  --trust-policy policy.json --trust-sha256 "$TRUST_SHA256" --output json
```

Use an absolute private root and the same local daemon and Compose version
throughout. For fixture secret slots, supply the same private
`--operator-config` to both commands. Keep the rendered snapshot private.
Prepare refuses existing project resources and records intent before
publishing the snapshot. Attest independently reauthenticates the bundle
and checks the exact snapshot, daemon and deployment identity, Compose
configuration hashes and ownership, container IDs, role references and
local image IDs, volume ownership and mount mode, and declared health/job
completion. Services without a healthcheck must be running. Only a
successful observation writes `alpha.installed.json` atomically. Its JSON
records the base release, exact role references, and an empty override map.
The installed record is historical; rerun `alpha attest` to verify it
against the current project.

If preparation was interrupted before the snapshot appeared, rerun it
with the same inputs while the project remains empty. If a fixture service
has not started or is unhealthy, the intent remains and no installed
record is written. Verify the project and snapshot, correct the startup
failure using those same signed inputs, and rerun attestation. A changed
snapshot, daemon, release or previously recorded runtime identity is a
conflict; keep the intent and record for diagnosis. Neither command
deletes volumes, pulls images, or changes containers. The disposable test
harness tears down its own project with `down --volumes`.

### Plan, apply and recover a fixture component

[Platform #78](https://github.com/erp4us-org/erp4us-platform/issues/78)
adds a state-bound path for the attested nightly development fixture. The
offline `update plan-component` remains a bundle comparison; its hash
cannot approve an `alpha apply-component` operation. Use the same signed
base and reviewed candidate bundles, independently pinned trust policy,
project and private operator configuration for all three commands:

```bash
fixture=(
  --project "$COMPOSE_PROJECT_NAME"
  --base-manifest base/manifest.json --base-signature base/statement.json --base-bundle base/bundle
  --expected-base-sha256 "$BASE_SHA256"
  --manifest candidate/manifest.json --signature candidate/statement.json --bundle candidate/bundle
  --trust-policy policy.json --trust-sha256 "$TRUST_SHA256"
  --image-role reader --digest "$CANDIDATE_DIGEST"
)
erpctl --root "$ROOT" alpha plan-component "${fixture[@]}" --output json
# Inspect the observed deployment, selected change and affected service. Approve its plan_sha256:
erpctl --root "$ROOT" alpha apply-component "${fixture[@]}" \
  --expected-plan-sha256 "$APPROVED_PLAN_SHA256" --output json
```

Add `--operator-config operator.json` to the array if the baseline uses
secret slots. The plan binds the root, deployment UUID, daemon, Compose
version and snapshots, project resources, recorded and observed container
and image identities, and authenticated release selection. Cache availability
is advisory at planning time and is checked again on apply. Under the
exclusive operation lock, apply rejects drift and journals the approved
operation before pulling or recreating a service. A same-digest plan is a
no-op. A changed role must select one healthy leaf service with no writable
mounts or image-declared volumes, using a digest from a disposable `127.0.0.1`
registry. The migration and data contracts must be unchanged. Only a
missing selected digest is pulled, and the previous exact image must
already be available locally. Compose recreates only the selected service,
without dependencies, builds or implicit pulls.

On success, `alpha.installed.json` atomically records the base release,
effective role references, override, candidate and approval hashes, and
verified runtime identities. The updated service uses the private
`alpha.override-<sha256>.json` snapshot; the original snapshot is kept for
the other services and recovery. A further override on a committed
override, dependency fan-out, and product-profile updates are unsupported.

Failed readiness triggers a verified rollback when the previous image and
project still match. The `alpha_component_rolled_back` result means the
operation failed and the prior digest is healthy again; replan before any
retry. On an interruption or an uncertain result, preserve the journal,
snapshots, candidate and base bundles, and the previous image. Keep other
Docker clients away from the project. Verify that the interrupted Compose
invocation and its daemon work have stopped before explicit recovery:

```bash
erpctl --root "$ROOT" alpha recover-component "${fixture[@]}" \
  --expected-plan-sha256 "$APPROVED_PLAN_SHA256" --output json
```

Recovery reauthenticates the same approved operation and checks all
unrelated services and project resources before it can restore the prior
digest. It performs no pull and leaves the journal in place if project
ownership, prior image or readiness cannot be verified. Resolve the cause
within the isolated fixture before retrying; do not remove the journal to
clear the denial. The rehearsal checks reader HTTP content before and
after a digest change and both recovery paths, alongside the unchanged API
and seed container IDs and the API's volume-backed HTTP response. The
rehearsal alone tears down its disposable project with `down --volumes`.

## Clean-host rehearsal

Qualify one coherent set on a disposable Linux amd64 VM with a local Docker Engine and Compose, an empty image cache, and no operator source checkout, compiler or npm. Prepare the deployment bundle and browser probes off-host. Supply reviewed, authenticated bundle inputs and generate synthetic secrets locally in a private directory. Use a unique Compose project and explicit, loopback-only browser and OIDC endpoints; keep database and broker ports internal and do not expose visitor access.

1. Authenticate the manifest, statement and all release-owned files before giving them to Compose. Render the model and reject `build` entries, non-loopback published ports, external project volumes and any role/digest mismatch. Check architecture, sufficient free space and operator registry access. Confirm the image set is absent from the daemon before timing.
2. Time `docker compose pull` against the authenticated model. Inspect the pulled images for the expected platform/digests. Time the identity/configuration and stack startup phases below separately through successful seed/init exits and bounded owner, broker, identity and UI readiness. Record the VM profile, Docker and Compose versions, exact manifest SHA-256, resolved platform digests, and exit results. Never report raw rendered config, tokens, raw container logs or fixture payloads as evidence.
3. Use a real browser and the generated CA to sign in to the restricted realm via OIDC and reach the workspace. Exercise a synthetic customer/order through Inventory reservation and Procurement readback, verify quantities and references in the affected owners, and show that a wrong organization or missing grant is refused. Reuse the applicable assertions from the [pinned source rehearsal](../../scripts/rehearsal/README.md) with the probes running off the operator host. Check that the just-created record reloads and that repeating the same operation has no duplicate effect.
4. Run `docker compose stop` for the same project and verify services stopped with their volumes retained. Tear down only the disposable project or VM after collecting evidence. Record a failed pull, model check, readiness or smoke as failed qualification; keep the prior source fallback available in a separate workspace.

### Qualification record

Record each phase against the same candidate and project. A phase with
missing inputs is **blocked**; dependent phases are **not run**. Keep the
fixture and source-rehearsal results separate from product evidence.

| Phase | Evidence to retain |
|---|---|
| Reviewed intake | Platform commit, candidate version, manifest and review SHA-256, independently pinned trust-policy SHA-256, exact Backend/UI/SDK revisions, and per-role registry manifest/config digests, producer and promotion run attempts, provenance/SBOM/scan references. Include owner schema and protocol versions, seed version and empty first-install `upgrade_paths`. |
| Cold pull | Fresh Linux amd64 VM and local daemon, Docker/Compose versions, free bytes on the daemon's image filesystem, empty image inventory before pull, exit result and elapsed time. After pull, use `docker image inspect` for each signed reference and compare OS/architecture, repository digest and image ID to the reviewed direct manifest and its config digest. |
| Startup | Identity and remaining stack elapsed times separately, through readiness. Record successful seed/init exit codes, container health, project-local volume ownership and observed host port bindings. Verify the only published sockets are `127.0.0.1:4200` and `127.0.0.1:9443`. |
| Browser and business | Probe revision and results for TLS-verified OIDC sign-in and workspace load, customer/order, Inventory reservation and Procurement readback, scoped denial and replay/readback. Run against the installed images and the restricted ingress; do not publish owner ports to reuse source-only probes. |
| Stop and cleanup | No running project containers and the same project volume set after `stop`. On the disposable project, run `docker compose down --volumes` with the same model and project, and verify project resources are gone. |

### Operator-side configuration for the restricted model

The [profile](../../infrastructure/alpha/restricted-compose.json) adapts the
pinned default Backend launcher and UI runtime above. It uses the owner's
digest for its seed/relay/worker jobs, MongoDB's digest for its database
initializers, and publishes only `127.0.0.1:4200` (UI) and `127.0.0.1:9443`
(Keycloak). Stores and owner APIs stay on the Compose project network.
MongoDB replica-set readiness and NATS readiness gate dependent jobs; the UI
depends on the three synthetic seed completions and checks `/healthz`.
Check actual owner readiness and Keycloak TLS discovery separately.

In the private operator workspace, generate a fresh `operator.json` with one
`secrets` map entry per distinct `secret` slot named by the signed model.
Generate each value independently with `openssl rand -hex 32` and write it
directly to the private file. Use the same slot wherever the model needs a
shared password. Run the authenticated verification command above with
`--operator-config operator.json` using an independently trusted `erpctl` that
supports bundle profile `2`. The verifier writes the resolved snapshot
as a private file; keep both files out of artifacts, commits and logs.
Docker daemon administrators can inspect container environments. Use only a
disposable daemon, `config --quiet`, and one explicit `-f` and project name
with `--env-file /dev/null`; never add an override. Check the exact images
and an empty project before creating containers.

Stage these exact files in project-local volumes before starting the
consumers. Prepare files from the reviewed Backend revision on a separate
workstation; the target host needs no source checkout.

| Read-only config volume | Contents |
|---|---|
| `mongo-bootstrap` | `init-master-data.sh` from `infrastructure/compose/` |
| `mongo-scripts` | `start-mongo.sh`, `init-replica-set.sh` and `init-{receipts,manufacturing,sales,inventory,procurement}-db.sh` from that same directory |
| `nats-config` | `article-nats.conf` from that same directory, with its configured per-account permissions |
| `identity-tls`, `identity-realm` | Synthetic TLS pair `localhost.crt`/`localhost.key` and the default `erp4us-preview-realm.json`, generated separately with the pinned Backend `scripts/preview-identity.py prepare`, with all optional feature switches unset |
| `owner-identity` | Generated `identity-policy.json` and `issuer-jwks.json` from the TLS-verified `https://127.0.0.1:9443/realms/erp4us-preview` issuer |
| `ui-public` | Only public `demo-oidc.json` (`issuer` above, `clientId` from the default realm). Never place credentials, realm exports or private keys in this volume. |

After pull, `compose create --no-build --pull never` creates the project
volumes without launching the services. Check each staging target's Compose
project/volume labels and local driver before writing. On this fresh project,
stream the exact files into those volumes with a reviewed, already-pulled
digest-pinned helper on the same daemon. For example, with a reviewed helper
whose `tar` supports extraction and a verified volume name:

```sh
tar -C "$APPROVED_INPUT_DIRECTORY" -cf - -- "$APPROVED_FILE" |
  docker run --rm -i --pull=never --network none \
    --mount "type=volume,source=$VERIFIED_PROJECT_VOLUME,target=/input,volume-nocopy" \
    --entrypoint tar "$REVIEWED_HELPER_REFERENCE" -C /input -xf -
```

Use operator-created archives with regular files only and permissions
readable by the intended container user, retaining private copies outside
the bundle. Start only `preview-identity` after staging TLS/realm files;
check discovery and obtain JWKS using the generated certificate and bounded
loopback probes (the pinned generator's `configure` shows the exact protocol).
Complete the owner and UI volumes before starting the rest of the model with
`up -d --no-build --pull never`. Check one-shot exit codes, UI health,
OIDC and owner probes before use. `mongo-data`, `jetstream-data` and
`preview-identity-data` persist on stop and are not staging targets.
The configuration loader validates secret substitutions and Compose structure;
the trusted operator is responsible for file identity, ownership and volume
contents. Do not copy the source launcher's generated input directory into
release artifacts.

## Upgrade and promotion

After a clean candidate passes, qualify `alpha.N` → `alpha.N+1` before declaring a supported predecessor. Before mutation, reject unsigned inputs, unsupported jumps, mixed image sets, incompatible schema/broker contracts and insufficient space. Quiesce affected writers and consumers, then create and verify a restorable backup of business stores, identity/configuration and durable messaging state. Use versioned, idempotent migrations owned by the relevant services and record progress durably before irreversible steps. Preserve pre-existing synthetic customer, order and inventory identifiers, relationships, quantities, grants and pending events across the upgrade; check health, OIDC and business readback. Also prove migration failure, interruption and recovery on disposable copies.

Only reuse prior binaries when compatibility with the current schema and protocol is proven. Otherwise restore a verified compatible backup under explicit operator control and disclose the loss of writes made since that backup. Retain the previous manifest, images, migration evidence and backup until recovery is verified. Full-stack safeguards still need implementation and live evidence; demo reset remains a separate destructive operation.

The [maintainer's development runtime publication approval](https://github.com/erp4us-org/erp4us-platform/issues/68#issuecomment-7472453418)
covers qualified GHCR images through reviewed owner workflows. Require the
owner gates, digest-preserving pull-back and independently verifiable
provenance and scans before accepting a published image. Platform then uses
the existing trust process and qualifies the exact signed combination.
Promotion of that combination as an official release, a release tag push
or a VPS deployment is outside this approval.
