# AI-off alpha preflight — 2026-12-07

Platform [#84](https://github.com/erp4us-org/erp4us-platform/issues/84)
verified the producer inputs independently of GHCR access. The
[partial inputs](alpha-preflight-84.json) identify exact source runs, image
manifest and config digests, publication and scan evidence, and missing roles
for the [restricted AI-off intake](pull-only-alpha.md#prepare-an-unsigned-candidate-plan).
This is an evidence index for reviewers. It is intentionally incomplete and
cannot be used as a product review, signed manifest, or clean-host result.

## Producer evidence

- **Backend:** the raw [publication ZIP `16037727936`][backend-pub] matched
  `0fcd9a18034d437553de40df3db6c5b6c9f5a44c68ca0fdf540d1e32e0b29cb2`.
  [Promotion `47769038130/1`][backend-promotion] passed `verify` and `publish`
  on `main`. The receipt binds the [qualification ZIP `16037382366`][backend-qual]
  (`940643e7b15c63b1a82860cab22fd4aa4f59e137d282ad6ed10f5543061cda05`),
  approved destinations, and the original [candidate and Registry artifacts][backend-build].
  Seven required roles and optional Registry matched the publication receipt's
  exact manifest/config readback. The original archive ZIP and OCI tar hashes,
  direct manifest and Linux amd64 config bytes, role receipts, source labels,
  BuildKit provenance and SPDX subjects, and both producer and promotion Trivy
  reports were checked. The promotion reports match the config IDs and the
  scans match the ordered root filesystem layers; all eight pass the fixable
  HIGH/CRITICAL predicate. The BuildKit statements are CI evidence.
- **Workspace:** the raw [publication ZIP `16035016719`][ui-pub] matched
  `87f3d1bfdfa1a16e9d7439066d0a2f14e51a36df4c92783c5493e5751272cbed`.
  [Promotion `47762110229/1`][ui-promotion] passed `preflight` and `publish`
  on `main`. Publication binds the preflight; the direct manifest/config
  bytes from [verified transfer `16034511546`][ui-transfer] match readback.
  The producer provenance and SPDX subjects match the manifest. The Trivy
  report identifies the CI-local Docker image, whose ordered rootfs diff IDs
  match the published OCI config; the producer scan digest receipts also
  bind the exact published manifest and config. The report passes the
  fixable HIGH/CRITICAL predicate.
- **Compatibility:** [Backend `47748891517/1`][backend-build] uses
  `21b1b57d5a4d6fa2bff66930161309b688ffc884`. [UI `47755760779/1`][ui-build]
  uses `46f9655255306191cf1989b3cedf2d636c6c326b`; its workflow and promotion
  receipt name that same Backend pin. Its required runtime, owner, browser
  and real OIDC jobs passed, as did [UI quality `47755760567/1`][ui-quality].
  Both Backend SDK dependencies resolve to
  `4a70a6cd851de3d85a718b986c188ae4adea794f` in the pinned `Cargo.toml`
  and `Cargo.lock`. The ten static inputs required by #83 were fetched and
  hashed at the Backend pin. Product migration/bootstrap, dataset and
  protocol metadata still need the complete-set review.
- **Preview Keycloak:** the pinned digest has [publisher provenance][identity-build]
  and authenticated [owner CI readback, provenance verification, real OIDC
  and exact-image scan][identity-oidc]. The GitHub attestation response
  identifies the exact digest, publisher workflow, `main`, and publisher
  source `014ce2eae7cfba52aae415027e45597f6591be14`. Raw direct manifest,
  config, SBOM and raw scan are still
  missing for Platform intake. Local anonymous OCI provenance verification
  stopped at registry authorization.

### Anonymous access

For each exact reference in `anonymous_ghcr_probes`, made a manifest GET
without authorization and a separate `repository:<package>:pull` token
request. The seven Backend roles, optional Registry, Workspace and Preview
Keycloak each returned **401 manifest / 401 token** and `docker pull
--platform linux/amd64` with an empty Docker client configuration reported
`unauthorized`. Public GHCR control `oras-project/oras` returned **401 / 200**
and **200** on the manifest GET with its anonymous scoped token. Token and
manifest response bodies from the probes were discarded. Operator access
for all required GHCR packages remains unproven.

## Official Docker Hub stores

From the [base](../../compose.yaml) and [delivery](../../compose.delivery.yaml)
Compose pins, hashed each index, selected its unique `linux/amd64` child,
and hashed the direct manifest and linked config. Anonymous digest pulls
on Docker Engine 29.9.2 returned both direct references and matching
`linux/amd64` config IDs. The digest-linked Docker Official Images BuildKit
provenance points to:

| Compose pin | Official build source | Exact Trivy fixable findings |
|---|---|---|
| `mongo:8.0.38` | [docker-library/mongo `5fd7eb1`, `8.0/Dockerfile`][mongo-source]; Ubuntu 24.04. Attached SPDX subject matches the child. | **36 HIGH, 1 CRITICAL** findings counted per target/package. `gosu` embeds Go `1.24.6` (including CRITICAL `CVE-2025-68121`); MongoDB tools embed `x/net` `v0.61.0` (fixed in `0.62.0`); the Node.js inventory contains `js-yaml` `3.13.1` with three fixable HIGH findings. Look for an official MongoDB 8.0 image with refreshed `gosu`, database tools, and shell dependencies. |
| `nats:2.12.15-alpine` | [nats-io/nats-docker `aa0caa5`, `2.12.x/alpine3.22/Dockerfile`][nats-source]; Alpine 3.22.5. The selected attachment contains provenance only. | **23 HIGH, 0 CRITICAL** findings counted per target/package. BusyBox family needs `1.37.0-r21`, musl `1.2.5-r13`, OpenSSL libraries at least `3.5.10-r0`, and zlib `1.3.2-r1` for the observed OS findings. The NATS binary also needs a refreshed Go toolchain; the report lists `1.26.10` or `1.27.3` for the highest required Go fixes. Look for an official compatible NATS 2.12 image that refreshes both the base and the binary. |

Both failed the [unchanged upstream gate][store-gate] using its pinned Trivy
`0.76.2` and vulnerability database updated at `2026-12-07T01:06:13Z`.
The scan command for each direct child was:

```sh
trivy image --image-src remote --scanners vuln --severity HIGH,CRITICAL \
  --format json --output "$report" "$image"
trivy convert --format table "$report"
jq -e '[.Results[].Vulnerabilities[]? | select((.FixedVersion // "") != "")] | length == 0' "$report"
```

In the assigned disposable Compose project (Compose 5.6.1), staged the
reviewed Backend config and scripts in named volumes because the daemon
denied bind mounts. Both exact images reached healthy state: MongoDB after
the replica-set initializer, and NATS with the scoped authorization
configuration and JetStream health check. `receipts-db-init` also exited
successfully using the same MongoDB image. No host ports were published.
`docker compose down --volumes` removed the project containers, volumes and
network. This establishes store configuration compatibility for the tested
paths; it does not qualify either digest or prove product startup.

## Handoff

- Reuse the seven Backend and Workspace inputs and the verified static input
  hashes. Registry stays excluded from AI-off.
- Obtain Preview Keycloak's missing raw intake evidence and an approved
  anonymous pull path for all required GHCR packages.
- Qualify compatible same-line store replacements through the same gate,
  plus provenance, SBOM and configuration checks. Keep the current digests
  as failed observations. NATS also needs reviewed SBOM evidence.
- The raw evidence files are staged by SHA-256 in the assigned checkout's
  `.sortie/issue-84-evidence/sha256/` and the static files by path in its
  `static/` directory. Only the compact index is tracked. Some owner artifacts
  expire; preserve the staged bytes for follow-up review.

[backend-pub]: https://github.com/erp4us-org/erp4us/actions/runs/47769038130/artifacts/16037727936
[backend-promotion]: https://github.com/erp4us-org/erp4us/actions/runs/47769038130/attempts/1
[backend-qual]: https://github.com/erp4us-org/erp4us/actions/runs/47769038130/artifacts/16037382366
[backend-build]: https://github.com/erp4us-org/erp4us/actions/runs/47748891517/attempts/1
[ui-pub]: https://github.com/erp4us-org/erp4us-ui/actions/runs/47762110229/artifacts/16035016719
[ui-promotion]: https://github.com/erp4us-org/erp4us-ui/actions/runs/47762110229/attempts/1
[ui-transfer]: https://github.com/erp4us-org/erp4us-ui/actions/runs/47762110229/artifacts/16034511546
[ui-build]: https://github.com/erp4us-org/erp4us-ui/actions/runs/47755760779/attempts/1
[ui-quality]: https://github.com/erp4us-org/erp4us-ui/actions/runs/47755760567/attempts/1
[identity-build]: https://github.com/erp4us-org/erp4us/actions/runs/47141478750/attempts/1
[identity-oidc]: https://github.com/erp4us-org/erp4us/actions/runs/47762610847/job/146441071034
[mongo-source]: https://github.com/docker-library/mongo/blob/5fd7eb19024b73c9ec84644f1b23acbb33bee8b0/8.0/Dockerfile
[nats-source]: https://github.com/nats-io/nats-docker/blob/aa0caa57b71c01566a100b47b2ed94de6ef6cf80/2.12.x/alpine3.22/Dockerfile
[store-gate]: https://github.com/erp4us-org/erp4us/blob/e9125cd1f0cc8a954e5404e45aa8009646fa2c8a/.github/workflows/database-image.yml
