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
pins the image, config and complete report for each store. Scanned on
2026-12-07 with Trivy 0.76.2 (`--image-src remote --platform linux/amd64
--scanners vuln --severity HIGH,CRITICAL --format json`) and vulnerability DB
`2026-12-07T13:03:22.937857819Z`. The scan had no unfixed HIGH/CRITICAL
matches in either image.
The full reports, including fixed versions, are retained under
`.sortie/issue-99-evidence/{mongo,nats}.json` on the assigned checkout. The
counts below are per target and package, not deduplicated CVEs.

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
Use a dedicated disposable Ed25519 signer and separately provisioned nightly
trust policy for this rehearsal. Before signing, review the complete scan
reports, this assessment and the specific host isolation controls against the
exact policy pin. Sign using the
[existing release statement](../rfc/platform-release-trust.md#signed-release-statement).

On the review workstation, place the raw store scans at `evidence/mongo.json`
and `evidence/nats.json`, and the ten pinned Backend inputs under
`evidence/static/`. For all eleven images, place the raw registry manifest
and its linked config in `evidence/`, named by digest without `sha256:`.
Fetch the Docker Hub configs as registry **blobs**, not as manifest URLs.
The planner checks the exact scan bytes, manifest, config, platform, scan
subject and filesystem diff IDs. New scan bytes, an expired review or changed
image require a fresh pinned review. The nine non-store images come from
#95's reviewed publication evidence and are not eligible for a store exception.

Prepare a release metadata document with the `release` fields in the
[product planner guide](pull-only-alpha.md#prepare-an-unsigned-candidate-plan),
plus `published_service_versions`, a map of the nine published role names to
reviewed SemVer versions. Use the exact Platform source revision, real owner
schema and protocol identifiers, a synthetic dataset version, a unique
`0.1.0-alpha.N`, and explicitly describe the isolated development profile in
the release notes. The planner sets nightly and empty upgrade paths.

```sh
python3 -B scripts/plan-alpha-candidate.py --restricted-development-alpha \
  --review infrastructure/alpha/restricted-development-alpha.json \
  --review-sha256 "$RISK_REVIEW_SHA256" --release release-metadata.json \
  --evidence-dir evidence --erpctl bundle/erpctl \
  --verifier /absolute/path/to/trusted/erpctl \
  --minimum-free-bytes "$MINIMUM_BYTES" --output-dir unsigned
```

Sign `unsigned/manifest.json` and stage the other three output files next to
the exact `bundle/erpctl`. Normal `erpctl release verify-bundle` rejects this
inventory even with a valid signature. Only explicit
`verify-bundle --restricted-development-alpha` accepts it; fixture lifecycle,
component update and the production review format do not consume it.

Follow the [clean-host operator runbook](pull-only-alpha.md#clean-host-rehearsal)
with `--restricted-development-alpha` on `rehearse-alpha-product.py`. Pull on
a fresh isolated host with an empty daemon. Restrict its egress to registry
transport for pull and close external egress before starting containers.
Retain only the expected loopback UI and OIDC listeners. At the browser pause
run both the five pinned product checks (including order, manufacturing,
inventory and procurement) and the [UI #98 restricted probe][ui-probe] from a
separate isolated probe workstation, with the authenticated manifest hash and
the operator's local synthetic identity material. Record their revisions
separately. Complete with stop, volume retention and `down --volumes`; retain
sanitized results and timings. There is no upgrade, backup or production
promotion claim.

[ui-probe]: https://github.com/erp4us-org/erp4us-ui/blob/8b566e779d4a1366a001f362d3fe3d229601634f/docs/ui-evidence/87/restricted-acceptance.md#replay-from-the-separate-probe-workstation
