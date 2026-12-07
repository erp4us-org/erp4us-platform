# MongoDB UBI candidate and recovery fixture — Platform #96

The [restricted source rehearsal](restricted-demonstrator.md) remains the AI-off
fallback. This fixture has its own Compose model and does not change the
[nine published image pins](product-intake-94.md), the product ingress or the
installation manifest.

## Trust and inventory

* **Publisher image:** MongoDB Community Server 8.0.38 UBI 9 slim, Linux amd64
  child `sha256:2a02e3566c1731617a9fda34b7bc78557d9865c438acaadcf7a9306e69306a75`,
  config `sha256:6c71aff5dc54bbc157c1c4294139afd057b258499beba29bdcf617622ef99799`,
  remains unqualified. [#91](demonstrator-qualification-90.md#same-series-store-candidates)
  did not find signed image provenance or a complete SBOM. The publisher entrypoint
  and `mongod` hashes from [#95](product-intake-94.md#mongodb-publisher-and-tools-probe)
  identify those files but cannot establish their provenance. The signed server RPM
  contains a **different** `mongod`. No service was started from the publisher image.
* **Alternate build:** The [recipe][recipe] consumes only the pinned MongoDB 8.0.38
  RHEL 9 server, 100.20.1 Database Tools and 2.14.3 shared OpenSSL 3 shell RPMs.
  Their exact download hashes, MongoDB 8.0 public key and retained payload hashes
  are next to the recipe. A disposable RPM keyring verifies all three packages
  before extraction (publisher key ID `4e7dca05`). The result carries the RPM
  inventories, publisher notices and licenses (including SSPL), signed tools and
  shell CycloneDX files, retained binary hashes and UBI package inventory.
  The RPMs are extracted rather than registered with the OS: MongoDB components
  require explicit reconciliation with the OS and language scanner inventories.
  The shell's optional client-side encryption library, extra database tools,
  systemd units and packaged data directories are outside this fixture.
* **Base:** The pinned Red Hat UBI 9 build and UBI 9 Minimal runtime amd64
  manifests each have a Red Hat atomic container signature. Verified the payload
  digest and repository with the [release 2 key][redhat]
  (`567E347AD0044ADE55BA8A5F199E2F91FD431D51`).
  To reproduce, download `signature-1` from
  `https://access.redhat.com/webassets/docker/content/sigstore/ubi9/<repo>@sha256=<hex>/signature-1`
  for each `FROM` in the recipe. In a disposable GPG home, import
  [the publisher key](https://security.access.redhat.com/data/fd431d51.txt),
  check the fingerprint, run `gpg --batch --decrypt signature-1`, and compare
  `critical.image.docker-manifest-digest` and `critical.identity.docker-reference`
  with the pinned manifest and public repository.
* **Open qualification:** The [server source CycloneDX][server-sbom] from
  `r8.0.38` (`11d6674e73e4b36060314e68d7a12656d6a12aab`, file SHA-256
  `e879ed29dabad8d001d919dbb53f4ef3090127292d2fbe59d967b0fdfacb5475`)
  is explicitly pre-build. It does not bind the 37 components it lists to the
  actual RPM executable. Require a publisher build-bound server inventory and
  an advisory review covering those dependencies on the exact combined image;
  include the embedded dependencies of the shell and tools. A raw scanner
  pass alone cannot close this gap. Review reproducibility and exact image
  provenance before selecting any subject. No downstream image is published
  or selected by this PR.
* **NATS:** The same series still tops out at upstream `v2.12.15`. No new
  compatible fixed digest was identified; no rescans of the [two failed
  candidates](demonstrator-qualification-90.md#same-series-store-candidates).

## Assemble and inspect the exact candidate

Run from the Platform root with the assigned, empty `COMPOSE_PROJECT_NAME` on a
disposable daemon. Use a fresh evidence directory for each run. The helper uses
an empty Docker client configuration for anonymous pulls, keeping the provided
daemon routing. It uses `$TMPDIR` for downloads, build context and scanner caches.
The hosted PR evidence job runs the same helper on the exact head when
candidate inputs change.

```bash
evidence=.sortie/issue-96-evidence
bash infrastructure/mongo-candidate/inspect-candidate.sh "$evidence"
jq -e 'length == 0' "$evidence/fixable.json"
```

The helper uses a disposable, digest-pinned BuildKit `0.34.0` builder and
exports a single-platform OCI layout to `oci/`, with `SOURCE_DATE_EPOCH`
and layer timestamp rewriting. The separate exporter avoids the Docker
image store's incompatible `unpack` option. Before scanning, it verifies the
manifest and config digests against BuildKit metadata and verifies the size and
SHA-256 of every referenced blob. The reports include the original index,
manifest and config, and the inventory read from the verified layers. No
candidate image is imported or started during evidence collection.

Checksummed Trivy `0.76.2` from the [publisher release][trivy] reads the exact
manifest from that layout for both advisories and SPDX; the advisory report
must identify the verified config and include OS coverage. CI retains the
reports and inventory, excluding OCI blobs. The separate `jq` check applies
the [existing advisory predicate][gate]. A successful evidence job means the
reports were collected; see `fixable.json` for the actual gate result.
Reconcile SPDX with the extracted inventory and publisher SBOMs; report
missing coverage separately.

### Native evidence

The local daemon (Docker `29.9.2`, Buildx `0.38.1`, BuildKit `0.34.0`)
returned `no space left on device` during the build (exit `1`).
Independently exported the pinned UBI Minimal filesystem, added the same
selected signed RPM payloads with the recipe's extraction filter, and checked
all six entries in `payload.sha256` (exit `0`). The resulting filesystem
probe is not an assembled OCI manifest or config.

Trivy `0.76.2` `rootfs` (DB `2026-12-07T13:03:22.937858219Z`,
`--scanners vuln --severity HIGH,CRITICAL --format json`, exit `0` for
scan execution) detected `CVE-2026-78661` (`golang.org/x/net` `v0.61.0`,
fixed in `0.62.0`) in **both** retained tools and again via the publisher tools
SBOM. The unchanged predicate fails (exit `1`): three fixable HIGH matches,
one distinct advisory, zero fixable CRITICAL. OS RPMs had zero fixable matches.
No scanner target established coverage of the server or shell's bundled
dependencies. The raw filesystem advisory and SPDX reports are retained
in the assigned checkout under `.sortie/issue-96-evidence/`. Obtain
publisher-signed fixed tools and complete the exact-image and build-bound
inventory review before running MongoDB.

`bash infrastructure/mongo-candidate/check-keyfile.sh` ran the wrapper in
network-disabled UBI with UID/GID `1000:1000` and a `mongod` stub that checked
the launch arguments. Creation and restart
both exited `0` with unchanged key content and mode `0400`. A mode `0600`
key and missing key after initialization were each denied with exit `1`.
No live database, transaction, dump, restore or rollback ran in this probe.

## Recovery after qualification

Once provenance, inventory and advisory review pass for the exact subject,
import that same verified local layout (for example with Skopeo) before running:

```bash
export MONGO_CANDIDATE_IMAGE="$COMPOSE_PROJECT_NAME-mongo:fixture"
skopeo copy "oci:$evidence/oci" "docker-daemon:$MONGO_CANDIDATE_IMAGE"
test "$(docker image inspect --format '{{.Id}}' "$MONGO_CANDIDATE_IMAGE")" = \
    "$(jq -er '.config.digest' "$evidence/manifest.json")" &&
    bash infrastructure/mongo-candidate/rehearse.sh "$evidence/advisories.json"
```

The runner checks the raw report against the local config ID and refuses a
nonempty Compose project. The read-only services run as `1000:1000`, use
independently generated owner-only replica keys and listen on loopback with
no container network or published ports.

The alternate builder follows MongoDB's [documented localhost procedure][init]:
start with keyfile authorization, initiate the replica, wait for writable
primary, create the first admin via the localhost exception, then use that
admin to create a database-scoped synthetic application user. This does not
exercise the binary entrypoint of the unqualified publisher image.
The fixture denies anonymous reads and app access to `admin`; it checks a
committed cross-collection transaction and an aborted write. It dumps only the
fixture database, restores into a separately initialized replica and verifies
documents and the index before changing the target. It stops the target
and verifies that a target keyfile with incorrect permissions denies startup.
Rollback restarts the original source volume and verifies the same key and
unmodified data. Replica metadata and admin state are initialized separately.
On exit the runner calls `docker compose down --volumes` and removes the
temporary synthetic archive. This is a single-node fixture, independent of
product install, point-in-time recovery and cross-version rollback.

[recipe]: ../../infrastructure/mongo-candidate/Dockerfile
[redhat]: https://access.redhat.com/security/team/key
[server-sbom]: https://github.com/mongodb/mongo/blob/11d6674e73e4b36060314e68d7a12656d6a12aab/sbom.json
[init]: https://www.mongodb.com/docs/v8.0/tutorial/deploy-replica-set-with-keyfile-access-control/
[trivy]: https://github.com/aquasecurity/trivy/releases/tag/v0.76.2
[gate]: https://github.com/erp4us-org/erp4us/blob/9f5b2d998fab0195d781b595b658fe0c8d885f8e/.github/workflows/database-image.yml
