# Restricted product intake — Platform #94

The [partial intake configuration](../../infrastructure/alpha/product-intake-94.json)
binds the seven required Backend roles, Preview Keycloak observations, compatible
Workspace publication, and Backend static inputs to the existing AI-off service
profile. It carries forward [the #81 evidence][partial] from Platform base
`4c07e9d44a9a5426033329b92a3ba1653fa13172`. Continue using the
[restricted source rehearsal](restricted-demonstrator.md) while release inputs
are incomplete. Registry stays outside this profile.

| Input | Evidence and remaining work |
|---|---|
| Backend | Canonical [producer `47836778240/1`][backend-ci] at `ca5dd67427c47979666f21918966fcad0c78661d`: aggregate candidate, quality gate and Compose OIDC passed. Canonical [promotion `47866696370/1`][backend-promotion]: verify and publish passed; publication ZIP `16081301031` and qualification ZIP `16081576890` matched their pins. Readback, config, producer provenance/SPDX subjects and passing exact-image scan are bound for seven required roles. All ten source inputs rehash to #84's values; the lock selects SDK `c50adda337a677e90b5cada1507b8fad12b88895`. |
| Workspace | [Compatibility `47877205226/1`][ui-compat] and [quality `47877206456/1`][ui-quality] passed for `06f97616fc6333ec05444855abc4345b6cb1e088` against the same Backend. After [UI #92][ui-merge], [dry run `47891234376/1`][ui-dry] verified local transfer. The subsequent [canonical publication `47893645198/1`][ui-publish] passed preflight and publish. Immutable receipt ZIP `16094225425` binds the compatible preflight and expected manifest/config to registry readback. The publisher scan and published config match on ordered filesystem diff IDs. |
| Preview Keycloak | [Merged #87 evidence](alpha-preflight-86.md#fresh-exact-image-scan-and-keycloak-intake) refers to the same direct manifest and config pinned by Backend. Its two pinned publisher input blobs still match. The raw #87 scan and SPDX bytes were retained only in that checkout, so #94 regenerated both against the exact subject. The refreshed scan has one HIGH without a fix and zero with a fix. GitHub CLI `2.83.2` verified SLSA v1 publisher provenance for canonical `publish-preview-identity.yml`, source `014ce2eae7cfba52aae415027e45597f6591be14`, `refs/heads/main`, hosted runners only. |
| MongoDB | Reuse [#91's store qualification](demonstrator-qualification-90.md#same-series-store-candidates). The official Noble candidate still fails the gate. UBI 9 slim has a passing historical scan but needs image-level provenance and complete inventory, a compatible bootstrap, plus isolated replica/auth/transaction/dump/restore and rollback evidence. The signed RPM and tool probe below advances the tools boundary. |
| NATS | #91 records 23 fixable HIGH findings for Alpine and 11 for scratch; scratch also lacks `wget` for readiness. The public 2.12 release list still tops out at `v2.12.15`. Wait for a fixed same-series official digest; then apply the unchanged gate and verify readiness, authenticated JetStream restart/replay and rollback. No repeat scan or local rebuild. |

Using an empty Docker client configuration, `docker pull --platform linux/amd64`
and config/OS/architecture inspection passed for all nine published references.
The daemon reused common layers and its existing Keycloak image. Independently
of Docker's cache, an anonymous GHCR pull-scoped token and HTTPS blob GETs
retrieved and verified the config and **every compressed layer** by descriptor
size and SHA-256 for each repository: three layers per Backend role, four for
Keycloak, and twelve for Workspace. This proves anonymous image transport,
separate from a clean-host product install.

## Replay the partial review

Run from the Platform root. Download only the immutable owner artifacts and raw
source files; place transient copies under `$TMPDIR`. GitHub Actions artifacts
expire, so keep the pinned ZIP bytes with the independent review evidence.

```bash
set -euo pipefail
work=$(mktemp -d "$TMPDIR/alpha-intake.XXXXXX")
mkdir "$work/docker"
pin=infrastructure/alpha/product-intake-94.json
backend=erp4us-org/erp4us
revision=$(jq -r '.backend.revision' "$pin")
for entry in publication:backend qualification:backend-qualification; do
  id=$(jq -r --arg kind "${entry%:*}" '.backend[$kind].artifact' "$pin")
  gh api "repos/$backend/actions/artifacts/$id/zip" > "$work/${entry#*:}.zip"
done
id=$(jq -r '.workspace.publication.artifact' "$pin")
gh api "repos/erp4us-org/erp4us-ui/actions/artifacts/$id/zip" > "$work/ui-publication.zip"

{
  jq -r '.static_inputs | keys[]' "$pin"
  printf '%s\n' Cargo.lock infrastructure/preview-identity-image.json
} | while IFS= read -r path; do
  mkdir -p "$work/static/$(dirname "$path")"
  curl -fsS "https://raw.githubusercontent.com/$backend/$revision/$path" > "$work/static/$path"
done

jq -r '.published | to_entries[] | [.key, .value.manifest, .value.config] | @tsv' "$pin" |
while read -r role digest config; do
  package="erp4us-runtime-$role"
  case "$role" in
    preview-identity) package=preview-keycloak ;;
    workspace-ui) package=workspace-ui ;;
  esac
  repo="ghcr.io/erp4us-org/$package"
  docker --config "$work/docker" pull --platform linux/amd64 "$repo@$digest"
  docker --config "$work/docker" buildx imagetools inspect --raw "$repo@$digest" > "$work/${digest#sha256:}"
  docker --config "$work/docker" buildx imagetools inspect --raw "$repo@$config" > "$work/${config#sha256:}"
done
# Copy the pinned Keycloak evidence from the handoff's retained raw files.
cp .sortie/issue-94-evidence/keycloak-{scan,sbom,verified-provenance}.json "$work/"
python3 -B scripts/review-alpha-intake.py --evidence-dir "$work"
```

The replay checks the pinned archive bytes, readback and producer/scan evidence,
compatibility inputs, and exact registry manifest/config bytes. Its output lists
observed image/service bindings and blocked roles; it has no planner schema or
release fields. Independently review GitHub run attempts/jobs and publisher
provenance. Once all required inputs qualify, build a **separate** independently
pinned schema-2 review through the [existing planner](pull-only-alpha.md#prepare-an-unsigned-candidate-plan).

The refreshed Keycloak evidence used Trivy `0.76.2`, vulnerability DB
`2026-12-07T13:03:22.937858219Z` and Java DB `2026-12-07T01:00:23.190710995Z`.
The original default timeout elapsed during Java analysis; the same digest
completed with `--timeout 15m image --image-src remote --platform linux/amd64`.
The scan used `--scanners vuln --severity HIGH,CRITICAL --format json`; the
separate inventory used `--format spdx-json`. Independent reruns produce new
evidence bytes; preserve the pinned originals with the review.

## MongoDB publisher and tools probe

The exact MongoDB Community Server 8.0.38 UBI 9 slim child from #91
(`sha256:2a02e3566c1731617a9fda34b7bc78557d9865c438acaadcf7a9306e69306a75`)
runs as UID/GID `1000:1000`. Its `/usr/local/bin/docker-entrypoint` is a
binary (SHA-256 `c5d0040530c769cd56f1438213a6487ea90f58f1bc268cf2debe5aac45848bf5`).
Neither `openssl` nor `docker-entrypoint.sh` was found; Platform's existing
`start-mongo.sh` also assumes the official `mongodb` user. A product bootstrap
needs a reviewed keyfile generator with owner-only permissions and the
publisher's replica/admin initialization contract.

The official [MongoDB 8.0 RPM repository][mongo-repo] supplies the following
RHEL 9 x86_64 files. Check against the raw SHA-256 and verify the RPM signature
using only the [MongoDB Server 8.0 public key][mongo-key] in a disposable RPM
database (`rpmkeys --dbpath "$db" --import server-8.0.asc`, then
`rpmkeys --dbpath "$db" --checksig --verbose FILE`).

| File | SHA-256 |
|---|---|
| `server-8.0.asc` | `8c467ea138207ee8d0cbbce3e005c82c73c81b3263e7909bdc36b9a1feff14f6` |
| `mongodb-database-tools-100.20.1-1.x86_64.rpm` | `a7f1518d0405d74da07c24e742e1631aa192b3d5285c0efbfbf4692c2b6c8302` |
| `mongodb-org-server-8.0.38-1.el9.x86_64.rpm` | `a882cb7737d332bb989eef020ef5de4a93577c94f75d0e95f4ed48bd801e1437` |

Both RPM signatures (key ID `4e7dca05`) and payload digests verified in a
network-disabled Red Hat UBI 9 container pinned to
`registry.access.redhat.com/ubi9/ubi@sha256:0101e9eef89921460f0a0d35d32eac85f4197b184b7bf110ef49692d48ca5b90`.
The signed tools RPM contains license/third-party notices and CycloneDX
inventory (SHA-256 `455645cc7631dcc5ec87d57e90b1c466f06a6bc5f2f2622aaa9f1b09385bad2d`).
After extracting with `rpm2archive < FILE | tar xzf -`, stream each tool into a
separate network-disabled UBI slim candidate container (`docker run --rm -i
--network none --entrypoint /bin/bash IMAGE -ec 'file=$(mktemp); cat > "$file";
chmod 500 "$file"; sha256sum "$file"; "$file" --version'`). Both
`mongodump` and `mongorestore` executed as the default `mongod` UID and reported
`100.20.1`, Go `1.27.3`, Linux amd64. This establishes that separately verified
tools load and run on this base. The signed server RPM's `mongod` hash
(`1574845899f02f5778f8911cc46a5d20d47499d756ae4a17ed1974b0793230fd`) differs from
the image binary (`d8d8f663466a95d2b14341f9604b1e2cd746a019b6d29041abb45ec72328177f`);
the RPM signature cannot vouch for the image. No database was started. The
exact server/tools combination still needs full advisory and publisher evidence
before a disposable authenticated backup/restore test.

[partial]: https://github.com/erp4us-org/erp4us-platform/issues/81#issuecomment-7490525301
[backend-ci]: https://github.com/erp4us-org/erp4us/actions/runs/47836778240/attempts/1
[backend-promotion]: https://github.com/erp4us-org/erp4us/actions/runs/47866696370/attempts/1
[ui-compat]: https://github.com/erp4us-org/erp4us-ui/actions/runs/47877205226/attempts/1
[ui-quality]: https://github.com/erp4us-org/erp4us-ui/actions/runs/47877206456/attempts/1
[ui-merge]: https://github.com/erp4us-org/erp4us-ui/pull/92
[ui-dry]: https://github.com/erp4us-org/erp4us-ui/actions/runs/47891234376/attempts/1
[ui-publish]: https://github.com/erp4us-org/erp4us-ui/actions/runs/47893645198/attempts/1
[mongo-repo]: https://repo.mongodb.org/yum/redhat/9/mongodb-org/8.0/x86_64/RPMS/
[mongo-key]: https://pgp.mongodb.com/server-8.0.asc
