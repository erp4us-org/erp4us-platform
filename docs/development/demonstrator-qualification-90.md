# Demonstrator qualification — Platform #90

The [restricted source rehearsal](restricted-demonstrator.md) remains the
fallback for [Platform #81][parent]. The existing signed-product intake stays
AI-off. The source-built Registry fixture is opt-in and separate from
product installation. No runtime image, scanner rule or migration pin changed.

## Owner source and publication

| Input | Exact revision and evidence | Intake decision |
|---|---|---|
| NovaMotion order, seed and replay | [Backend #311][demo] merged at `29065aa965434e815d76ddf56c87caf5775bebe5`; [canonical main CI `47811011232/1`][demo-ci] passed. Its [Backend runtime transfer ZIP][demo-backend-zip] is `16055364087`, archive SHA-256 `80a29f5c9d37deba5ca14b9236f43e316061635e0734f0f94d2ce3e8d49043f9`. The [scenario guide][demo-guide] describes the owner workflow and expected quantities. | Source and CI transfer evidence only. Keep the existing product seed pins until there is an exact compatible publication and seed/replay/reset evidence for that bundle. |
| Registry trusted HTTPS | [Backend #315][https] merged at `9f5b2d998fab0195d781b595b658fe0c8d885f8e`, whose first parent is the #311 merge. The pinned [owner contract][https-contract] is the source for Platform's renderer. [Exact PR-head CI `47812884204`][https-pr-ci] passed. [Main CI `47820011977/1`][https-main-ci] built Registry, but [Diagnostics][diagnostics-job] timed out fetching the Rust toolchain channel checksum and the aggregate Backend transfer was skipped. | Use the merge pin for the disposable source fixture. Main CI is not green and the Registry CI transfer has no publication receipt. |
| Last compatible publication | Backend [promotion `47769038130/1`][backend-publish] receipt `16037727936` and Workspace [promotion `47762110229/1`][ui-publish] receipt `16035016719`. The [verified #84 receipt index](alpha-preflight-84.json) captures immutable references and archive hashes. Both receipts refer to Backend `21b1b57d5a4d6fa2bff66930161309b688ffc884`. [Newer UI main compatibility `47806991708/1`][ui-ci] still pins that same Backend. | Historical compatible pair. Neither receipt covers #311 or #315. The old Registry image remains useful only for the loopback fixture. |

Both merged sources lock SDK `c50adda337a677e90b5cada1507b8fad12b88895`.
At #315, the scenario JSON has Git blob `59ec67fab0e8aa29c63bc8597fea42f6824583d5`,
the synthetic supplier CSV `28728359c91f4b3514ba3873b5166496a7366369`,
and the HTTPS contract `bcc948bac26dd71801fb68f6cfa6723037fe2332`.
The historical Backend and Workspace publication ZIPs both matched the
recorded hashes. The [#311 Registry CI evidence ZIP][demo-registry-evidence]
matched its archive hash and binds the #311 merge to the CI subject
`sha256:e52a2b7b35b61459e005450c0fc57081867efb0c1d21a3907f77863252d166de`.
Registry's [main CI transfer ZIP][https-registry-zip] is `16058503868`
(SHA-256 `fdb925dd0108e6c328cd2526d58e9816161c6c0d5148b07f083020780efc40f9`).
The Linux amd64 Registry CI manifest subject is
`sha256:5f16e81a739c26a8e97b4369e91b822384f4da94f3606e7ed66a041e17a46169`;
the [CI evidence ZIP][https-registry-evidence] matches GitHub's archive
digest and binds this subject to the merge in the source pin, SPDX and
provenance. A CI subject is not a GHCR pull reference.

For intake, the owner needs a green main qualification and reviewed
[Backend promotion][backend-workflow] with immutable publication receipts and
registry config readback for the selected roles. Pair those with a
[Workspace compatibility run][ui-workflow] at the same Backend pin and a
new Workspace receipt. Coordinate runtime-status UI with
[UI #87][admin-ui] and the typed lifecycle boundary with [Backend #316][restart].
Neither adds permission to control services from the demonstrator.

## Same-series store candidates

The Docker Hub Linux amd64 tag listings still resolve `library/mongo:8.0`
and `8.0.38-noble` to the same child (no later stable patch or current Jammy
tag). `library/nats:2.12`/`2.12.15` default, Linux and scratch share a child;
the Alpine tags resolve to the already pinned alternative. MongoDB also
publishes a separate [Community Server namespace][community]. Its publisher
deprecates the Ubuntu, UBI 8 and non-slim lines; UBI 9 slim is the publisher's
recommended path. UBI 10 slim is also present at the same server patch.

The unchanged [owner scan gate][store-gate] requires zero HIGH/CRITICAL
findings with an available fix. Counts below are findings per target/package,
not deduplicated advisory IDs. The reports use Trivy `0.76.2` and DB
`2026-12-07T07:04:39.731363656Z`:

```sh
trivy image --image-src remote --platform linux/amd64 --scanners vuln \
  --severity HIGH,CRITICAL --format json --output "$TMPDIR/store.json" "$IMAGE"
jq -e '[.Results[].Vulnerabilities[]? | select((.FixedVersion // "") != "")] | length == 0' \
  "$TMPDIR/store.json"
```

| Candidate | Linux amd64 manifest SHA-256 | Fixable HIGH / CRITICAL |
|---|---|---:|
| Docker Official MongoDB 8.0.38 Noble | `872223afd9b2ea8688ed47dad8abbc1eef89d8f2ef4c4a1bebfb448f09420ae2` | 36 / 1 |
| Docker Official NATS 2.12.15 Alpine | `e01e9f09c03f60a8ded4785444ec4c5b2fd18a773b8b874daeefeff559119316` | 23 / 0 |
| Docker Official NATS 2.12.15 scratch | `df46ea780c940a8c2a2b0e83fa62a9939104eb323047cd03f3d7f8f2139bd706` | 11 / 0 |
| MongoDB Community Server 8.0.38 UBI 9 slim | `2a02e3566c1731617a9fda34b7bc78557d9865c438acaadcf7a9306e69306a75` | 0 / 0 |
| MongoDB Community Server 8.0.38 UBI 10 slim | `1d9b019274210c328586f6fd2bf8cbb1581cf39cb57873d69a1fc6d0ecae4f4e` | 0 / 0 |

Raw JSON and checked CI ZIPs are in `.sortie/issue-90-evidence/` in the
assigned checkout. The UBI 9 and UBI 10 slim scan hashes are
`63e727fae93b8e667fd5d76b08e7edac6f9119cb6f4e92502ccbfdbef5229ab7` and
`cb132eff9a49a97184baa4e3b3a0748b0f4aa4c14dea2da4a023438234c16492`.
The deprecated Ubuntu and UBI 8 slim variants also returned zero fixable
findings. All three inspected non-slim images (Ubuntu, UBI 8 and UBI 9)
returned 13 HIGH findings with fixes. None of those variants advances.

The qualification order is exact-digest scan and trusted provenance first,
then disposable compatibility and recovery. No candidate can be selected
without signed publisher provenance or a reviewed reproducible build recipe,
SBOM and license/notice inventory. Tags and checksums alone do not establish
publisher signature or builder identity.

- **MongoDB Community Server:** the two UBI slim images pass the Trivy
  predicate; the scanner found only the OS inventory (20 and 23 RPMs
  respectively, zero language-specific files). Docker Hub returned no OCI
  referrers for either amd64 child, and no conventional `.sig`, `.att`
  or `.sbom` attachment was found. Ask the [publisher][community] for
  signed image/build provenance and SBOM covering the server and separately
  supplied tools, and review its [SSPL license][mongo-license] and notices.
  In a networkless Compose inventory probe, both exact images ran `mongod
  --version` (8.0.38) as UID/GID 1000 (`mongod`) and supplied `mongosh`. Both
  lack `mongodump` and `mongorestore`, and their entrypoint
  `/usr/local/bin/docker-entrypoint` differs from the `docker-entrypoint.sh`
  and `mongodb` user required by Platform's
  [keyfile bootstrap](../../infrastructure/compose/start-mongo.sh).
  Compatibility requires a reviewed bootstrap for that UID and verified
  external database tools, then the replica/auth/transaction/restore and
  rollback tests. This was an inventory probe; no database was started.
  The assigned project was removed with `docker compose down --volumes`.
- **MongoDB:** Noble still needs updates to `gosu`'s embedded Go standard
  library (including the CRITICAL match), MongoDB tools' `golang.org/x/net`
  (`v0.61.0` to at least `v0.62.0` for the observed findings), and the shell's
  `js-yaml` (`3.13.1`, fixed independently of the server version). A
  [publisher Dockerfile][mongo-source] rebuild that only replaces `gosu`
  cannot clear those gaps, and [gosu 1.20][gosu] still ships Go 1.24.6.
  Track the combined refresh in [Backend #80][mongo-owner] and with the
  [official image][mongo-images], [database tools][mongo-tools] and
  [shell][mongosh] publishers. A verified new
  digest must preserve privilege drop, keyfile/replica initialization and
  app-user auth, transactional writes and dump/restore/rollback on an
  isolated project. Validate the alternate publisher entrypoint, UID,
  permissions and tool inventory before assuming it can replace the official image.
- **NATS:** Both official variants embed Go `1.25.12`. The observed fixes
  include `1.26.10` or `1.27.3`; an Alpine patch alone leaves the binary
  findings. The Alpine image additionally needs BusyBox/`ssl_client`
  `1.37.0-r21`, musl `1.2.5-r13`, OpenSSL `3.5.10-r0` and zlib `1.3.2-r1`
  for the observed fixes. Scratch also lacks the current `wget` readiness
  probe. Watch the [2.12 release][nats-release] and [publisher Dockerfiles][nats-images]
  for a same-series update: the recipe uses the publisher binary, so
  rebuilding that recipe against a patched base does not rebuild its Go
  standard library. [Backend #83][nats-owner] explicitly deferred a
  local Go rebuild pending maintainer review; preserve that decision. A
  passing exact binary/base combination must still prove readiness,
  authenticated JetStream, file-store ownership, durable restart and replay,
  and same-volume rollback.

## Rehearsal boundary

The [optional model fixture](alpha-model-profile.md#reproduce-the-isolated-fixture)
checks synthetic HTTPS only in a namespace with loopback and no published
ports. Its `off` stages verify deterministic owner reads before opt-in and
after rollback. The fixture uses synthetic issuer, owner and model responses.
A green run establishes transport and request/rollback wiring; product
qualification still requires the signed bundle, exact same-origin Registry
route with adjacent paths denied, reviewed owner-socket wiring, real OIDC and
business readback. The restricted classic path remains deployable in the
existing disposable source rehearsal.

[parent]: https://github.com/erp4us-org/erp4us-platform/issues/81
[demo]: https://github.com/erp4us-org/erp4us/pull/311
[demo-ci]: https://github.com/erp4us-org/erp4us/actions/runs/47811011232/attempts/1
[demo-backend-zip]: https://github.com/erp4us-org/erp4us/actions/runs/47811011232/artifacts/16055364087
[demo-registry-evidence]: https://github.com/erp4us-org/erp4us/actions/runs/47811011232/artifacts/16055996374
[demo-guide]: https://github.com/erp4us-org/erp4us/blob/29065aa965434e815d76ddf56c87caf5775bebe5/docs/development/novamotion-order-scenario.md
[https]: https://github.com/erp4us-org/erp4us/pull/315
[https-contract]: https://github.com/erp4us-org/erp4us/blob/9f5b2d998fab0195d781b595b658fe0c8d885f8e/docs/development/workspace-intent-pilot.md#trusted-https-opt-in-314
[https-pr-ci]: https://github.com/erp4us-org/erp4us/actions/runs/47812884204
[https-main-ci]: https://github.com/erp4us-org/erp4us/actions/runs/47820011977/attempts/1
[diagnostics-job]: https://github.com/erp4us-org/erp4us/actions/runs/47820011977/job/146632002695
[https-registry-zip]: https://github.com/erp4us-org/erp4us/actions/runs/47820011977/artifacts/16058503868
[https-registry-evidence]: https://github.com/erp4us-org/erp4us/actions/runs/47820011977/artifacts/16058953681
[backend-publish]: https://github.com/erp4us-org/erp4us/actions/runs/47769038130/artifacts/16037727936
[ui-publish]: https://github.com/erp4us-org/erp4us-ui/actions/runs/47762110229/artifacts/16035016719
[ui-ci]: https://github.com/erp4us-org/erp4us-ui/actions/runs/47806991708/attempts/1
[backend-workflow]: https://github.com/erp4us-org/erp4us/actions/workflows/promote-backend-runtime.yml
[ui-workflow]: https://github.com/erp4us-org/erp4us-ui/actions/workflows/backend-compatibility.yml
[admin-ui]: https://github.com/erp4us-org/erp4us-ui/issues/87
[restart]: https://github.com/erp4us-org/erp4us/issues/316
[community]: https://hub.docker.com/r/mongodb/mongodb-community-server
[mongo-license]: https://www.mongodb.com/legal/licensing/server-side-public-license
[store-gate]: https://github.com/erp4us-org/erp4us/blob/9f5b2d998fab0195d781b595b658fe0c8d885f8e/.github/workflows/database-image.yml
[mongo-owner]: https://github.com/erp4us-org/erp4us/issues/80
[mongo-source]: https://github.com/docker-library/mongo/blob/5fd7eb19024b73c9ec84644f1b23acbb33bee8b0/8.0/Dockerfile
[mongo-images]: https://github.com/docker-library/mongo
[mongo-tools]: https://github.com/mongodb/mongo-tools
[mongosh]: https://github.com/mongodb-js/mongosh/releases
[gosu]: https://github.com/tianon/gosu/releases/tag/1.20
[nats-owner]: https://github.com/erp4us-org/erp4us/issues/83
[nats-release]: https://github.com/nats-io/nats-server/releases/tag/v2.12.15
[nats-images]: https://github.com/nats-io/nats-docker/tree/aa0caa57b71c01566a100b47b2ed94de6ef6cf80/2.12.x
