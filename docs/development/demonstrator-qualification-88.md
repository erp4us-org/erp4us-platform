# Restricted demonstrator qualification — Platform #88

For the merged #311/#315 source pins and newer store candidates, see the
[Platform #90 reconciliation](demonstrator-qualification-90.md).

The [pull-only AI-off profile](pull-only-alpha.md#clean-host-rehearsal) has
no qualified product bundle as of 2026-12-07. The same candidate must pass
producer intake, the store gate and the disposable clean-host rehearsal.
[Platform #81](https://github.com/erp4us-org/erp4us-platform/issues/81) remains open.
See also [Platform #68](https://github.com/erp4us-org/erp4us-platform/issues/68)
and [Backend lifecycle tracking #140](https://github.com/erp4us-org/erp4us/issues/140).

## Immutable inputs

- **Previously published and compatible:** use the exact references and
  receipt hashes in [#84's index](alpha-preflight-84.json):
  [Backend publication `16037727936`][backend-publish] for Backend
  `21b1b57d5a4d6fa2bff66930161309b688ffc884` and
  [Workspace publication `16035016719`][ui-publish] for UI
  `46f9655255306191cf1989b3cedf2d636c6c326b`. That UI receipt names the same
  Backend, which locks SDK `4a70a6cd851de3d85a718b986c188ae4adea794f`.
  Anonymous pull-scoped manifest GETs now return 200 and the exact
  `Docker-Content-Digest` for all seven Backend roles, Workspace, Keycloak
  and Registry. This supersedes the older access observation for those
  digests; it does not refresh the published binaries or prove a cold pull.
- **Refreshed Backend:** [#313][security-fix] merged at
  `2c56d14e334a696766c701f6bb81ef72ad83899d`, locking SDK
  `c50adda337a677e90b5cada1507b8fad12b88895` and `serde_json` `1.0.157`.
  The table below records [main CI attempt `47806504053/1`][backend-ci].
  Each evidence ZIP matched GitHub's archive digest; its source pin and both
  SPDX and provenance subjects match the recorded build. These are CI
  subjects. The latest owner promotion remains `47769038130/1` for the
  older Backend. A refreshed qualification, publication receipt and registry
  config readback are still required for these subjects. The observed
  [newer UI main compatibility run][ui-ci] still pins the older Backend.
  Obtain a UI owner compatibility run and receipt for the repaired pair
  before signing a bundle.
- **Installer:** `erpctl` also pins the first repaired `serde_json` patch,
  `1.0.157`, for [RUSTSEC-2026-0649](https://rustsec.org/advisories/RUSTSEC-2026-0649)
  and [RUSTSEC-2026-0650](https://rustsec.org/advisories/RUSTSEC-2026-0650).
  Its lock changes only that crate and its checksum. The patch retains the
  MIT OR Apache-2.0 license and Rust 1.71 minimum; there is no manifest
  format, feature, or storage migration. Rebuild the installer for the
  reviewed bundle; restoring `1.0.150` reopens the advisory findings.
- **NovaMotion dataset ([Backend #309][dataset-owner]):** [Backend #311][demo-pr] is open at
  `a6cc45441ed9aee5397830a992770a2fb91ef885`; its PR CI is separate from
  canonical publication. Retain the current signed profile's pinned seed
  jobs and use the existing source scenario for fallback. The extended
  Atlas/Vectordrive order seed, replay and reset need a merged dataset
  revision and owner proof with the candidate; no #311 image is selected.
- **Preview Keycloak and optional Registry:** carry forward [#86][optional]
  and [merged #87][registry-pr]. Keycloak
  `sha256:6516ee25d7eb95cc6eaf222eace815333314d8f52ddae74fcbcaf7d6d1cd9520`
  has public readback, publisher provenance and exact-image evidence at that
  reviewed pin. The Registry fixture still uses its reviewed older digest
  `sha256:c9d6859cf7e2ac461bc774e8ce54c78c9b56ed30c0f26d3aee64b0206de9c74b`.
  Registry stays outside AI-off.

| Backend role | CI evidence ZIP ID | Linux amd64 CI manifest SHA-256 |
|---|---:|---|
| Article Delivery | `16054247438` | `48cf068a939d36e66a9d7c79b5ca673280b0497ead11e6a0e731c372b57dfeba` |
| Diagnostics | `16052384761` | `58007b5a396031cfde840ef8b136ff24192f6209a13d5a0ea25635e0a681d7f9` |
| Inventory | `16054860704` | `149c72c9d9f0fb5e917a2a899e82089c060571a7176da1e1c3456aacf4c33d4c` |
| Manufacturing | `16054591840` | `6788aeb018fa70936b56f22e6422442e439955004282b470d05b43b157366f2c` |
| Master Data | `16054046347` | `14fbe9e53ed4440041c08b16850f88cb759ac463640ce673e3c798bcd0de10a9` |
| Procurement | `16053687493` | `36132d4369d76e557e709b066b344c0fda2819f0888c3e176371cb3818def461` |
| Sales | `16053896715` | `6f247c48268ba799133a889c19bfc8e15a73ba057e7b1f24fbfdb55e892582a7` |
| Registry (optional) | `16054750193` | `a5664a907afd78ab05cc2be0f6e7548f02d3f5bfe53e0f50a3e45e22500aa657` |

## Store gate

The official Docker Hub tag API (`library/mongo?name=8.0` and
`library/nats?name=2.12` through the respective `/tags` endpoints) returned
five and two pages, filtered to Linux amd64. No later same-series patch or
refreshed same-patch child appeared. MongoDB `8.0`, `8.0-noble` and
`8.0.38[-noble]` share one child; `8.0-jammy` returned 404. NATS 2.12's
default/linux/scratch tags share one child, and the Alpine variants share
another. Repeated the [unchanged upstream gate][store-gate] using Trivy
`0.76.2` and DB `2026-12-07T07:04:39.731363656Z`:

```sh
trivy image --image-src remote --scanners vuln --severity HIGH,CRITICAL \
  --format json --output "$TMPDIR/image.json" "$IMAGE"
trivy convert --format table "$TMPDIR/image.json"
jq -e '[.Results[].Vulnerabilities[]? | select((.FixedVersion // "") != "")] | length == 0' \
  "$TMPDIR/image.json"
```

| Exact Linux amd64 child digest | Fixable HIGH / CRITICAL | Raw report SHA-256 |
|---|---:|---|
| MongoDB `sha256:872223afd9b2ea8688ed47dad8abbc1eef89d8f2ef4c4a1bebfb448f09420ae2` | 36 / 1 | `6df982e7043ff164ebd3ba25c88a2c76c15f6bc11df4d29cf7c956236572af31` |
| NATS Alpine `sha256:e01e9f09c03f60a8ded4785444ec4c5b2fd18a773b8b874daeefeff559119316` | 23 / 0 | `a9ac5cdbbd8f719713b33968868d95c26094f71ce3de99a7d19fe277aad4e820` |
| NATS scratch `sha256:df46ea780c940a8c2a2b0e83fa62a9939104eb323047cd03f3d7f8f2139bd706` | 11 / 0 | `3f5f90109871b07427ceed0b5c8a9330e13a2c22475cf8aba5ac37be1b9528f8` |

MongoDB needs a publisher rebuild of `gosu` (including its Go standard
library), MongoDB tools and shell dependencies. NATS Alpine needs refreshed
OS packages and a rebuilt Go binary; scratch still fails the binary scan
and cannot run the current `wget` health probe. See [#84's package and
compatibility evidence](alpha-preflight-84.md#official-docker-hub-stores)
and the store owner trackers [MongoDB #80][mongo-owner] and [NATS #83][nats-owner].
The refreshed scans and producer ZIPs are in `.sortie/issue-88-evidence/`.

## Rehearsal and remaining owner acceptance

| Capability | Reusable proof and acceptance boundary |
|---|---|
| Pull-only start, inventory and stop | The product runner authenticates via `erpctl`, checks actual Engine image/config IDs, service states, health and port bindings, stages the pinned seed inputs, then stops the stack with volumes retained. Its host-only observer records allowlisted event codes. The signed BusyBox fixture checks staging, unexpected publication denial, HTTP readback, stop and teardown. Real product startup and reports are blocked by intake. |
| Keycloak roles and actual health | In source fallback, `operator-entry` exercises three distinct logins and sign-outs: production, wrong-tenant auditor (owner `403` for Manufacturing and Diagnostics) and `platform-monitor` (application health visible; Manufacturing owner `403`). `platform-monitor` has no company grant or lifecycle permission. The default pinned realm has no company-admin persona. Require the reviewed identity-policy/client fixture and real sign-in/owner denial from [UI #87][admin-ui] and [Backend #122][diagnostics-owner] before claiming the company-admin/business role matrix. |
| Browser inventory and redacted logs | [#122's runtime/logs contract][diagnostics-contract] separates runtime and log grants from application health. The host snapshot is evidence for the trusted operator. The product profile does not mount a sanitized observation feed into Diagnostics, and the default realm grants only `platform.health.read` to the monitor. Keep those browser capabilities unavailable pending approved observer wiring and grants; the separate source diagnostics fixture tests redaction and denials. |
| Restart, update and rollback | [Backend #154][lifecycle-owner] still needs the authenticated typed per-service operator API/agent, dedicated restart/update grants and approval bound to the exact plan. There is no product route on which to assert permitted/denied restart. `erpctl alpha` uses a local typed CLI for attested fixture plans, application and recovery; the disposable OCI rehearsal checks denial, unchanged IDs/volumes and recovery to the previous digest. Run product rollback only after two independently qualified compatible inputs and reviewed migration/data recovery. |
| Seed/reset and fallback | Use the [source reset/reseed rehearsal](../../scripts/rehearsal/README.md#restricted-source-reset-and-reseed) as separate proof on a disposable host, and [the pinned source rollback](../../scripts/rehearsal/README.md#source-pin-rollback) in a separate workspace. Product reset admission, session revocation and durable dataset registration remain with [Backend #153][reset-owner]. Project `down --volumes` is disposable teardown. |
| Optional Registry ingress and LiteLLM | [UI #80][ui-ingress] requires exact, same-origin `POST /v1/workspace/goals` to Registry with adjacent paths denied, and literal loopback Master Data and Inventory sockets **in Registry's namespace**. Current static ingress sends the `/v1` fallback to Master Data. Registry's separate `GET /v1/admin/workspace-model-health` is platform-only; do not redirect the `/v1/admin` prefix. The [Registry owner adapter][model-contract] only accepts `loopback_no_upstream` and `POST /v1/chat/completions`. Remote LiteLLM requires a reviewed transport and egress/data policy from the [Backend Registry/model-adapter owner][model-owner], including allowlisted TLS destination, secret references and new image evidence. No external model calls. |

[security-fix]: https://github.com/erp4us-org/erp4us/pull/313
[backend-ci]: https://github.com/erp4us-org/erp4us/actions/runs/47806504053/attempts/1
[backend-publish]: https://github.com/erp4us-org/erp4us/actions/runs/47769038130/artifacts/16037727936
[ui-publish]: https://github.com/erp4us-org/erp4us-ui/actions/runs/47762110229/artifacts/16035016719
[ui-ci]: https://github.com/erp4us-org/erp4us-ui/actions/runs/47806991708/attempts/1
[demo-pr]: https://github.com/erp4us-org/erp4us/pull/311
[dataset-owner]: https://github.com/erp4us-org/erp4us/issues/309
[registry-pr]: https://github.com/erp4us-org/erp4us-platform/pull/87
[optional]: alpha-preflight-86.md
[store-gate]: https://github.com/erp4us-org/erp4us/blob/2c56d14e334a696766c701f6bb81ef72ad83899d/.github/workflows/database-image.yml
[mongo-owner]: https://github.com/erp4us-org/erp4us/issues/80
[nats-owner]: https://github.com/erp4us-org/erp4us/issues/83
[admin-ui]: https://github.com/erp4us-org/erp4us-ui/issues/87
[diagnostics-owner]: https://github.com/erp4us-org/erp4us/issues/122
[diagnostics-contract]: https://github.com/erp4us-org/erp4us/blob/2c56d14e334a696766c701f6bb81ef72ad83899d/contracts/openapi/diagnostics-runtime-preview-v1.yaml
[lifecycle-owner]: https://github.com/erp4us-org/erp4us/issues/154
[reset-owner]: https://github.com/erp4us-org/erp4us/issues/153
[ui-ingress]: https://github.com/erp4us-org/erp4us-ui/pull/80
[model-contract]: https://github.com/erp4us-org/erp4us/blob/21b1b57d5a4d6fa2bff66930161309b688ffc884/docs/development/workspace-intent-pilot.md
[model-owner]: https://github.com/erp4us-org/erp4us/issues/235
