# Pull-only development alpha qualification

Status: producer inventory and acceptance plan for [Platform #68](https://github.com/erp4us-org/erp4us-platform/issues/68). [Platform #70](https://github.com/erp4us-org/erp4us-platform/issues/70) adds authenticated bundle validation and a same-run OCI fixture rehearsal. A complete pull-only product candidate has not been assembled. For today's operator-only workflow, use the [restricted source rehearsal](restricted-demonstrator.md) ([Platform #65](https://github.com/erp4us-org/erp4us-platform/pull/65)).

## Producer intake

Start with the exact source combination in the [Platform scenario](../../scripts/rehearsal/scenario-v1.json): Backend `8a4e0c15dfb205e547fd6530769a40a1453aed0b`, UI `6cf37585e9379ed1472c4e923084235a9bc130ed` and Backend-locked SDK `4a70a6cd851de3d85a718b986c188ae4adea794f`. These pins establish source compatibility evidence. An owner may supply later reviewed revisions; qualify the resulting set together. The SDK is a build input, not a runtime image.

| Runtime input | Available evidence | Required owner handoff |
|---|---|---|
| Master Data, Article Delivery, Inventory, Procurement, Manufacturing, Sales and Diagnostics | [Backend main CI](https://github.com/erp4us-org/erp4us/actions/runs/47679636289) passed the amd64 matrix, Compose, OIDC and aggregate gates at the scenario revision. The seven runtime archives are short-lived same-run transfer artifacts. The [Backend inventory](https://github.com/erp4us-org/erp4us/blob/8a4e0c15dfb205e547fd6530769a40a1453aed0b/docs/development/public-artifact-inventory.md) distinguishes shared-action SPDX/provenance evidence for four services from the three remaining runtime builds. | Coordinate with [Backend #144](https://github.com/erp4us-org/erp4us/issues/144). Supply the approved registry reference per service and exact-image scan, SBOM, provenance and successful owner CI evidence. Seed, init, relay and worker containers must reuse their owner's image digest. |
| Configured Preview Keycloak | [Publisher run](https://github.com/erp4us-org/erp4us/actions/runs/47141478750) produced amd64 `ghcr.io/erp4us-org/preview-keycloak@sha256:6516ee25d7eb95cc6eaf222eace815333314d8f52ddae74fcbcaf7d6d1cd9520` at `014ce2eae7cfba52aae415027e45597f6591be14`. The [identity pin](https://github.com/erp4us-org/erp4us/blob/8a4e0c15dfb205e547fd6530769a40a1453aed0b/infrastructure/preview-identity-image.json) matches both publishing input blobs at the scenario revision; the [OIDC consumer job](https://github.com/erp4us-org/erp4us/actions/runs/47679636289/job/146178317500) passed. The upstream inventory reports anonymous pull authorization returned HTTP 401. | Backend and the package owner confirm approved operator read access on the clean host, provenance, SBOM, and a fresh exact-digest scan. Platform provides the restricted realm and client configuration using disposable local credentials. The Java builder and the source-only identity recipe are excluded from the runtime set. |
| Standalone browser workspace | [UI CI](https://github.com/erp4us-org/erp4us-ui/actions/runs/47685266961) builds Angular, and [compatibility CI](https://github.com/erp4us-org/erp4us-ui/actions/runs/47685267009) exercises it against the pinned backend. Neither publishes a UI OCI image; the [development proxy](https://github.com/erp4us-org/erp4us-ui/blob/6cf37585e9379ed1472c4e923084235a9bc130ed/proxy.cjs) routes to host loopback owner ports. | [UI #65](https://github.com/erp4us-org/erp4us-ui/issues/65) tracks the static runtime with same-origin owner routing, SPA navigation and restricted OIDC runtime configuration. Supply the immutable amd64 image and exact CI, scan, SBOM and provenance evidence. No Node or npm on the operator host. |
| MongoDB and NATS | The [base](../../compose.yaml) and [delivery](../../compose.delivery.yaml) models pin upstream image indexes. The Backend inventory observed each index resolving anonymously and listing amd64. The [dedicated advisory run](https://github.com/erp4us-org/erp4us/actions/runs/46506578332) at these pins failed. | Verify the selected amd64 child digest and upstream source/provenance, and require passing fresh advisory results for each exact runtime and initializer before acceptance. An index response alone does not establish pullability or qualify its child image. |

Use the existing Backend lifecycle, installation and data issues [#140](https://github.com/erp4us-org/erp4us/issues/140), [#145](https://github.com/erp4us-org/erp4us/issues/145), [#152](https://github.com/erp4us-org/erp4us/issues/152) and [#153](https://github.com/erp4us-org/erp4us/issues/153) for owner work. Coordinate links on Platform #68; Platform does not implement the missing producer workflows.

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
produces two amd64 fixtures in the same attempt, pushes them to a disposable
loopback registry and removes their local image references. It verifies the
signed bundle and runs Compose `pull`, validates platform, digest reference
and image IDs, starts with `up -d --no-build --pull never`, checks successful
seed exit and loopback HTTP readback from a project-owned volume, verifies
stop preserves the volume, and tears down with `down --volumes`. The job
reports loopback pull and startup separately. This fixture exercise does
not establish a clean operator registry pull, real OIDC/UI/business
behavior, or upgrade/recovery qualification.

## Clean-host rehearsal

Qualify one coherent set on a disposable Linux amd64 VM with a local Docker Engine and Compose, an empty image cache, and no operator source checkout, compiler or npm. Prepare the deployment bundle and browser probes off-host. Supply reviewed, authenticated bundle inputs and generate synthetic secrets locally in a private directory. Use a unique Compose project and explicit, loopback-only browser and OIDC endpoints; keep database and broker ports internal and do not expose visitor access.

1. Authenticate the manifest, statement and all release-owned files before giving them to Compose. Render the model and reject `build` entries, non-loopback published ports, external project volumes and any role/digest mismatch. Check architecture, sufficient free space and operator registry access. Confirm the image set is absent from the daemon before timing.
2. Time `docker compose pull` against the authenticated model. Inspect the pulled images for the expected platform/digests. Time `docker compose up -d --no-build --pull never` through successful seed/init exits and bounded owner, broker, identity and UI readiness. Keep both timings separate and record the VM profile, Docker and Compose versions, exact manifest SHA-256, resolved platform digests, and exit results. Never report raw rendered config, tokens, raw container logs or fixture payloads as evidence.
3. Use a real browser and the generated CA to sign in to the restricted realm via OIDC and reach the workspace. Exercise a synthetic customer/order through Inventory reservation and Procurement readback, verify quantities and references in the affected owners, and show that a wrong organization or missing grant is refused. Reuse the applicable assertions from the [pinned source rehearsal](../../scripts/rehearsal/README.md) with the probes running off the operator host. Check that the just-created record reloads and that repeating the same operation has no duplicate effect.
4. Run `docker compose stop` for the same project and verify services stopped with their volumes retained. Tear down only the disposable project or VM after collecting evidence. Record a failed pull, model check, readiness or smoke as failed qualification; keep the prior source fallback available in a separate workspace.

## Upgrade and promotion

After a clean candidate passes, qualify `alpha.N` → `alpha.N+1` before declaring a supported predecessor. Before mutation, reject unsigned inputs, unsupported jumps, mixed image sets, incompatible schema/broker contracts and insufficient space. Quiesce affected writers and consumers, then create and verify a restorable backup of business stores, identity/configuration and durable messaging state. Use versioned, idempotent migrations owned by the relevant services and record progress durably before irreversible steps. Preserve pre-existing synthetic customer, order and inventory identifiers, relationships, quantities, grants and pending events across the upgrade; check health, OIDC and business readback. Also prove migration failure, interruption and recovery on disposable copies.

Only reuse prior binaries when compatibility with the current schema and protocol is proven. Otherwise restore a verified compatible backup under explicit operator control and disclose the loss of writes made since that backup. Retain the previous manifest, images, migration evidence and backup until recovery is verified. Full-stack safeguards still need implementation and live evidence; demo reset remains a separate destructive operation.

Candidate builds and qualification need no release keys, protected publication permissions or deployment access. Use [Backend #144](https://github.com/erp4us-org/erp4us/issues/144) to review promotion: require exact-head owner and Platform gates, candidate digest and pull-back comparison, independently verifiable provenance and scans, signed bytes, and retained predecessor evidence. Bring the first alpha prerelease to a maintainer for explicit approval of actual publication after qualification. A candidate run or draft PR authorizes neither a release/tag push nor VPS deployment.
