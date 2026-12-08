# Restricted development alpha — Platform #99

This rehearsal is for a disposable Linux amd64 host, two loopback endpoints
and synthetic data. The [nine reviewed publications](product-intake-94.md),
[AI-off topology](pull-only-alpha.md#ai-off-boundary) and
[source fallback](restricted-demonstrator.md) remain the inputs. No Registry,
model calls, visitor ingress, production data or store ports are permitted.

## Store risk review

The [same-series inventory](demonstrator-qualification-90.md#same-series-store-candidates)
records Docker Official MongoDB Noble (36 fixable HIGH and one CRITICAL) and
NATS Alpine (23 fixable HIGH) failing the existing predicate. Neither is
qualified for production by this rehearsal. The Docker Hub child pin
identifies the image bytes; publisher-signed provenance and recovery
qualification remain separate.

The [draft risk review](../../infrastructure/alpha/restricted-development-alpha.json)
pins the image, config and replayable report digest for each store. Scanned on
2026-12-07 with Trivy 0.76.2 (`--image-src remote --platform linux/amd64
--scanners vuln --severity HIGH,CRITICAL --format json`) and vulnerability DB
`2026-12-07T13:03:22.937857819Z`. The scan had no unfixed HIGH/CRITICAL
matches in either image.
The exact-head `restricted-alpha-public-evidence` CI artifact contains the
unmodified JSON reports, raw manifest/config documents, and their SHA-256
evidence index. The scanner executable and database are pinned by both
download identity and checksum. The review digest retains every report field
except Trivy's per-run `CreatedAt` and `ReportID`; the index also hashes the
exact raw bytes. The counts below are per target and package, not deduplicated
CVEs. This job uses remote scanning and never starts stores.

| Affected component | Exact advisories | Rehearsal reachability and controls |
|---|---|---|
| MongoDB Noble `gosu`, Go `v1.24.6` (26: 25 HIGH, 1 CRITICAL) | **CRITICAL** CVE-2025-68121. HIGH CVE-2025-61726, CVE-2025-61729; CVE-2026-111943, CVE-2026-25679, CVE-2026-27145, CVE-2026-32280, CVE-2026-32281, CVE-2026-32283, CVE-2026-33811, CVE-2026-33814, CVE-2026-33818, CVE-2026-39820, CVE-2026-39821, CVE-2026-39822, CVE-2026-39836, CVE-2026-42499, CVE-2026-42504, CVE-2026-56853, CVE-2026-56858, CVE-2026-56859, CVE-2026-56860, CVE-2026-56862, CVE-2026-78667, CVE-2026-78669, CVE-2026-97031 | The critical match requires Go TLS session resumption; `gosu` only performs local privilege drop and exec in the official bootstrap, with fixed user/arguments. There is no `gosu` TLS peer, URL, DNS, HTTP, input parser or untrusted work directory in this flow. The Windows-specific finding does not apply to the pinned Linux platform. These are binary inventory matches, not findings against `mongod`. |
| MongoDB `mongosh` dependency `js-yaml 3.13.1` (3 HIGH) | CVE-2026-59869, CVE-2026-84375, GHSA-5p4m-2wfm-xmqj | Requires YAML parsing. The shell runs direct local readiness and pinned initialization scripts, not user YAML. Do not stage a `mongosh` customization, import YAML or run ad hoc operator commands. |
| MongoDB tools `golang.org/x/net v0.61.0` (8 HIGH) | CVE-2026-78661 in `bsondump`, `mongodump`, `mongoexport`, `mongofiles`, `mongoimport`, `mongorestore`, `mongostat`, `mongotop` | Requires an affected process parsing untrusted HTML. None of these binaries executes in the rehearsal. No dump, restore, uploads or imported data. |
| NATS Alpine BusyBox `1.37.0-r20` (3 HIGH) | CVE-2026-140044 in `busybox`, `busybox-binsh`, `ssl_client` | Requires the affected BusyBox HTTP server. The only BusyBox health path is a **client** `wget` to the NATS monitor; no BusyBox HTTP daemon is started. |
| NATS Alpine OpenSSL `3.5.7-r0` (6 HIGH) | CVE-2026-107494, CVE-2026-124709, CVE-2026-14456, each in `libcrypto3` and `libssl3` | Requires OpenSSL QUIC processing. No QUIC socket and no remote HTTPS in the broker container; the readiness URL is fixed plain HTTP. |
| NATS Alpine musl `1.2.5-r12` and zlib `1.3.2-r0` (3 HIGH) | CVE-2026-107891 in `musl` and `musl-utils`; CVE-2026-85091 in `zlib` | Requires a C regular-expression compilation path or the affected zlib gzip path. Neither is used by the reviewed fixed health command; NATS uses its Go protocol implementation and plain local TCP. Binary presence does not establish call-path absence for arbitrary commands; do not extend the command set. |
| NATS `nats-server`, Go `v1.25.12` (11 HIGH) | CVE-2026-111943, CVE-2026-33818, CVE-2026-39821, CVE-2026-56853, CVE-2026-56858, CVE-2026-56859, CVE-2026-56860, CVE-2026-56862, CVE-2026-78667, CVE-2026-78669, CVE-2026-97031 | TLS/certificate, ASN.1, HTTP/2, HTTP Range/URL and HTML/XML processing require the relevant input and runtime path. The pinned config enables plain client TCP and a container-local Go HTTP monitor; it configures no TLS, routes, gateways, leaf nodes, WebSocket listener or public monitoring. Treat the monitor's HTTP request processing as live; only the fixed health GET is used, and it has no host binding. No paths accepting external HTML/XML or certificate inputs are expected. Exact linker/call-path absence has not been demonstrated. |

NATS still handles project-local client traffic before authorization. Subject
permissions constrain authenticated traffic; they do not protect the
pre-authentication protocol path or a compromised co-resident container.
MongoDB has per-owner credentials and no host port. Use only the fixed model,
the reviewed initialization scripts, a private project network, disposable
secrets and storage, and a single trusted operator and probe. Do not attach
other containers, mount a Docker socket, reuse volumes, or add reverse proxies.
Review the NATS configuration and reachability again on any change to listeners
or features. These are defensive reachability assessments; no vulnerability
was reproduced.

Unknown reachability and materially exploitable findings block public
exposure. A development exception covers only a named finding on an exact
amd64 store digest and scan, with documented preconditions, controls, a UTC
expiry and a remediation issue. Keep raw findings available; new or unmatched
findings require a new review. Production qualification and promotion retain
their existing predicates. [Platform #98](https://github.com/erp4us-org/erp4us-platform/issues/98)
and [SDK #80](https://github.com/erp4us-org/erp4us-sdk/issues/80) track
production hardening.

## Plan, sign and rehearse

The risk proposal covers one isolated rehearsal only, with expiry
`2026-12-14T00:00:00Z`; it does not itself authorize a signer or a run.
The planner and verifier both reject future review timestamps and bound
acceptance to seven days from the recorded review time. The review pins the
entire rendered Compose model and the publication/static-input index.
Use a dedicated disposable Ed25519 signer and separately provisioned nightly
trust policy for this rehearsal. Before signing, review the complete scan
reports, this assessment and the specific host isolation controls against the
exact policy pin. Sign using the
[existing release statement](../rfc/platform-release-trust.md#signed-release-statement).

Use the exact-head CI evidence artifact on the review workstation, or
reproduce it using `python3 -B scripts/restricted-alpha-evidence.py --out
"$TMPDIR/restricted-evidence" --platform-sha "$REVIEWED_SHA" --candidate "$N"`.
The planner checks report subjects, diff IDs, canonical report digests and
the raw manifest/config identities for all eleven exact Linux amd64 images.
Different findings or other stable report fields, expired reviews, and changed
image/topology inputs require a new pinned review. The nine non-store images
come from #95 and are not eligible for a store exception.

The evidence collector generates `release-metadata.json` from the exact
published owners: Cargo/package versions and Preview Keycloak's config label;
the Sales order, Master Data partner and Procurement manual draft document
schema revisions; the OpenAPI and material-plan event contracts; and the
NovaMotion v1 reference scenario. `1.0.0` encodes that scenario's integer
version `1`; the actual default seed programs are independently pinned in
the evidence index. This is not a version claim about every collection
or a claim that the optional upstream scenario seed ran. The planner sets
nightly and empty upgrade paths.

```sh
python3 -B scripts/plan-alpha-candidate.py --restricted-development-alpha \
  --review infrastructure/alpha/restricted-development-alpha.json \
  --review-sha256 "$RISK_REVIEW_SHA256" --release evidence/release-metadata.json \
  --evidence-dir evidence --erpctl bundle/erpctl \
  --verifier /absolute/path/to/trusted/erpctl \
  --minimum-free-bytes "$MINIMUM_BYTES" --output-dir unsigned
```

Sign `unsigned/manifest.json` and stage the other three output files next to
the exact `bundle/erpctl`. Normal `erpctl release verify-bundle` rejects this
inventory even with a valid signature. Only explicit
`verify-bundle --restricted-development-alpha` accepts it; fixture lifecycle,
component update and the production review format do not consume it.

### Standalone live lane — only after risk and isolation review

The [host driver](../../scripts/restricted-alpha-host.sh) is for a dedicated
ephemeral Linux amd64 VM, such as a standard GitHub-hosted runner. It is not
invoked by a pull request or by the evidence job. The assigned agent sandbox
has neither the tools nor permission to create the namespaces, so it cannot
qualify this lane. On the dedicated VM, use a trusted kernel, Docker Engine
and Compose, `ip`/network namespace support, `socat`, `setpriv`, `curl`, `jq`,
Python 3, OpenSSL and the pinned UI Node version. Do not mount repository
secrets or host credential directories. Use a short private `$TMPDIR` so
the Unix socket paths fit, a fresh explicit Compose project name and an
independently built `erpctl` from the exact reviewed Platform revision.

Before entering the offline phase, prepare `product/` at published Workspace
commit `06f97616fc6333ec05444855abc4345b6cb1e088` and `restricted/` at the
[UI #98 probe revision with the UI #114 fix][ui-probe]
(`bd675bb1571e8e5acb6647fcd3b0d33461b27456`) under a private directory owned by a
dedicated non-root probe user. Install each checkout's locked dependencies
using `npm ci`; with `PLAYWRIGHT_BROWSERS_PATH="$PROBE_ROOT/browsers"`, install
each checkout's pinned Chromium with its Playwright CLI. This does not start
Angular or any product image. Do not add a pre-existing `.erp4us-preview`.
Confirm normal [UI #114 review][ui-fix] and exact-head CI before using this revision.

```sh
# On the dedicated VM, after maintainer review. Set ROOT_TMPDIR to a short,
# root-owned 0700 directory on a local disk with at least 4 GiB free.
sudo env -i "PATH=$PATH" "TMPDIR=$ROOT_TMPDIR" "COMPOSE_PROJECT_NAME=$COMPOSE_PROJECT_NAME" \
  /bin/bash scripts/restricted-alpha-host.sh --live-reviewed "$REVIEWED_SHA" \
  "$RISK_REVIEW_SHA256" "$REVIEWED_EVIDENCE_INDEX_SHA256" \
  "$TRUSTED_ERPCTL" "$CI_EVIDENCE" "$PROBE_ROOT" "$PROBE_USER" "$SANITIZED_RESULT"
```

The [first dedicated VM run][vm-run] found three host prerequisites. The guest
`sudo --preserve-env` dropped `TMPDIR` and its tmpfs `/tmp` did not meet the
space gate. The private Docker daemons need a classic image store: Docker 29's
default containerd store on that VM returned the manifest digest as `.Id`.
When that identity is observed, the updated driver requires both original OCI
metadata blobs from the local Docker export and verifies the config hash
against the reviewed manifest. If the driver cannot verify the export,
use the classic store, which reports the direct config digest. The runtime mount namespace also
needs a visible cgroup v2 mount; the guest's `ip netns exec` hid it.
Confirm these prerequisites on the disposable VM before pulling. If the
isolated daemon cannot start with its cgroup mount or fails its namespace,
route or digest checks, stop and report the failed step.

Provision the evidence-index digest independently after reviewing the
exact-head CI artifact. The driver binds owner metadata to that index,
signs locally with a disposable key and pins its trust policy.
It times `compose pull` using a fresh private Docker data root and an
anonymous pull-only daemon with no bridge or firewall changes on the VM.
It stops that daemon without creating containers. A second daemon opens
the same verified image store inside a separate namespace with no uplink
or default route. Before creating containers, the runner verifies the
daemon PID's namespace, its private root, the interface/route inventory and
every pulled image again. The probe namespace has loopback only; two local
Unix-socket relays forward only loopback UI and OIDC, without a routable link
between namespaces. Runtime health and port observations use the signed model.

The browser runs without supplemental groups or privilege escalation; preflight
denies a probe identity that can write to the VM's Docker socket. It runs both
the five pinned product tests and the
UI #98 probe with synthetic identity material and a verified local certificate.
It must record five passes without skips/retries and a passing restricted
probe. The workflow records the probe revisions and performs Compose
stop/volume checks and `down --volumes`. The rerun must reach the separate
stop/retention check, which the first VM run did not reach.

Retain the sanitized result. If the restricted probe fails, extract only the
fixed failed step names and the UI reporter's bounded `Rejected browser
traffic:` summary: the total and at most eight samples with kind, method,
origin class and a fixed or redacted path. The driver keeps the reporter
output in `restricted.log` in its root-only run directory. The probe reports
Keycloak sign-out and auditor session verification separately; it still fails
on any unexpected dispatch. Do not attach raw browser output, URLs, query strings,
headers, bodies, passwords, rendered Compose or signer material. Discard
private scratch with the VM. There is no upgrade, backup or production
promotion claim.

[ui-probe]: https://github.com/erp4us-org/erp4us-ui/blob/bd675bb1571e8e5acb6647fcd3b0d33461b27456/docs/ui-evidence/87/restricted-acceptance.md#replay-from-the-separate-probe-workstation
[ui-fix]: https://github.com/erp4us-org/erp4us-ui/pull/114
[vm-run]: https://github.com/erp4us-org/erp4us-platform/pull/100#issuecomment-7507332770
