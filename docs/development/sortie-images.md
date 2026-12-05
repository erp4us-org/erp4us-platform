# Development and test images

This is the candidate workflow for [Platform #25](https://github.com/erp4us-org/erp4us-platform/issues/25).
It provides Linux amd64 toolchains for running repository checks from an
existing checkout, independent of editor or automation framework.

## Inventory and pins

| Target / GHCR package suffix | Inputs reused | Image smoke checks |
| --- | --- | --- |
| `base` | Digest-pinned Debian 13.8 slim, Python 3.13, Git, Bash, curl and OpenSSL | Image architecture, UID, writable home/workspace and no default Docker socket; Git and Python start |
| `backend` | The [attested Java/Maven CI builder](https://github.com/erp4us-org/erp4us/actions/runs/47127995878), digest `sha256:3136b51f2ac5a04861df7bab5b66f74e96ede4481bc082065fa18cec9a765d36` (Temurin 21.0.13.1+2, Maven 3.9.16 with the upstream Guava fix); reuse the backend service builds' pinned Rust 1.100.0 image with rustfmt and Clippy | Upstream Java/Maven smoke including offline Maven validation, `scripts/quality/check.sh --rust` |
| `frontend` | Node 24.22.3 from both `.nvmrc` files with checksummed npm 11.21.3 and its compatible tar 7.5.24 update; UI locks Playwright 1.65.1 and supplies Chromium's revision; `npm ci` supplies Angular, Astro and Prettier from each checkout | UI format, lint, test typing, build and browser fixtures; website format, lint, unit tests, Astro check, fixture build, links and Chromium playback of both recordings in English and German |
| `sdk` | Same Rust 1.100.0 per SDK `rust-toolchain.toml`; Python with checksummed uv 0.13.13 for the disposable contract-test environment; Docker CLI for the repo's opt-in local broker harness | Locked resolution, format, Clippy, tests, real isolated JetStream and Python contract checks |
| `platform` | Same Rust 1.100.0 per Platform `rust-toolchain.toml`, official Docker CLI 29.10.1, Buildx 0.39.1 and Compose v5.8.1 rebuilt from checksummed upstream source; Python and OpenSSL for integration tooling | Platform CI's locked Rust checks, offline signing, both Compose syntax checks and Python fixture tests |

The backend's other OCI images are product/runtime artifacts or intermediate
service build stages. Preview Keycloak is a runtime fixture, not a toolchain.
The SDK uses hosted Rust and Python setup; the UI and website use hosted Node
setup, and installed Chromium in UI CI. Platform uses hosted Rust and Docker.
The source revisions that back this inventory and the smoke tests are pinned
in the [workflow](../../.github/workflows/sortie-images.yml). Platform uses
the candidate tree itself. Playwright's installer fetches its pinned browser
revision; the package bytes are verified against the UI lockfile. Debian
upgrades and installs use the same signed dated snapshot for all targets.
APT validates the archive signatures and the build checksums the three
signed metadata files before installing packages, including over HTTP.
The shared base installs the common tools; only the Rust variants install
native build tools. Source revision and dependency pins define the toolchain;
use the published digest when the exact image bytes matter.

The Platform plugins use Go 1.27.4 and update `github.com/moby/go-archive`
in Buildx and `golang.org/x/net` in Compose. Return to official binaries
when compatible releases include the fixes and pass the same checks.

The smoke check is intentionally scoped to the image. Existing required CI,
including the full [Platform runtime rehearsal](../../scripts/rehearsal/README.md)
and UI's pinned backend integration, still supplies live product evidence.

## Build, publication and cache

From the Platform checkout, build a candidate with:

```sh
docker buildx build --platform linux/amd64 --load --target platform \
  -t sortie-platform:check infrastructure/sortie
docker run --rm --network none sortie-platform:check bash -ec 'id; rustc -V; docker compose version'
```

The PR workflow uses read-only permissions. Each target is built, smoke-tested
and scanned by local image ID on its own GitHub-hosted VM. The same pinned
upstream gate rejects HIGH and CRITICAL findings with an available fix.
The SDK broker uses a disposable Docker network;
the smoke containers do not receive a host daemon socket or GitHub token.
The backend build uses the workflow's read-only token on the runner to
pull and verify the upstream Java builder. Its package must grant Platform
Actions read access if anonymous access is unavailable.
For publishing, a maintainer separately approves and manually dispatches
**Sortie development images** on `main`. Choose `safe-four` to qualify and
publish `base`, `backend`, `sdk` and `platform` while `frontend` is blocked.
The default `all` scope requires all five targets. Every selected target
must pass its build, non-root, provenance (where applicable), repository
smoke and unchanged upstream vulnerability checks before any publishing
job starts. PR CI still runs all five targets, including the frontend scan
and both of its repository smoke suites.

The publisher loads the image archive from the same run and attempt,
verifies its ID and source label, then pushes it and pulls it back by
registry digest to compare its ID with the tested image. The job summary
records the tag and `package@sha256:…`;
the workflow attests each digest. Smoke archives expire after one day.
Review the successful run **as the selected set**: if a publication job
fails, any tags already pushed in that attempt are unqualified. Start a new
dispatch or rerun **all** jobs together so every publisher uses evidence
from the current attempt.

| Packages | Tag format |
| --- | --- |
| `ghcr.io/erp4us-org/erp4us-sortie-{base,backend,frontend,sdk,platform}` | `source-<platform-commit>-run-<run-id>-<attempt>` |

There is no floating tag. No new digest is recorded until a reviewed dispatch
publishes and verifies it. Check the attestation against the Platform repo,
signer workflow and reviewed source revision before pinning it:

```sh
gh attestation verify "oci://$IMAGE" --repo erp4us-org/erp4us-platform \
  --signer-workflow erp4us-org/erp4us-platform/.github/workflows/sortie-images.yml \
  --source-ref refs/heads/main --source-digest "$REVIEWED_SHA" \
  --predicate-type https://slsa.dev/provenance/v1 --deny-self-hosted-runners
```

The workflow uses only the ephemeral build cache on each hosted runner;
there is no cross-run cache or cache write from PRs. At runtime, keep Cargo,
npm, Maven and pip caches disposable, scoped to the checkout or agent slot,
and isolated from other trust contexts. Invalidate on toolchain, architecture
or lockfile changes. Cache downloads only; never share credentials, `.env`,
`node_modules` or build outputs between repositories. Refresh image and
dependency pins via the existing [maintenance policy](https://github.com/erp4us-org/.github/blob/main/docs/dependency-maintenance.md).

## Vulnerability evidence

The [failed publication run](https://github.com/erp4us-org/erp4us-platform/actions/runs/47532076707)
reported available fixes in Debian PAM, Python tooling, npm and the Docker
tools. The slimmer Debian base uses distribution Python and leaves pip and
its bundled dependencies out of the images. The SDK creates its disposable
contract-test environment with uv.

The `frontend` candidate still depends on npm's tar 7 API. Some findings
have fixes only on the incompatible tar 8 line. Track the supported
upgrade through [npm/cli#10404](https://github.com/npm/cli/issues/10404);
these findings block frontend publication under the exact-image gate.
Directly overriding tar 7 with tar 8 breaks npm's package operations.
An alternative must preserve `package-lock.json` semantics, `npm ci`
and both repository smoke suites. The upstream tar 8 migration also
requires coordinated changes in npm's package acquisition and native
build dependencies; a downstream build needs its own review and full
verification before adoption.

Findings with no fixed version are separate from those blockers. The scan
table for each candidate records them with an empty **Fixed Version** field.
For example, the [first Trixie base scan](https://github.com/erp4us-org/erp4us-platform/actions/runs/47537315323/job/145727527824)
reported 91 HIGH findings with no fixed version and no CRITICAL findings.
Examples from that candidate run include Git CVE-2026-105437 in the base,
Linux headers CVE-2026-139281 in the Rust variants, and libxml2
CVE-2026-6653 in the browser variant. See the candidate scan tables for
the full inventory and check the new scan when reviewing an updated pin.
Use scoped, disposable checkouts and test data for these development tools.
The Platform maintainer reviews the outstanding findings when refreshing
the pins, and again before publication.

## Running tests from an existing checkout

Use these settings in a container runtime that supports the repository's
checks.

| Setting | Platform agent example | Website agent example |
| --- | --- | --- |
| Image pin | `ghcr.io/erp4us-org/erp4us-sortie-platform@sha256:<verified-platform-digest>` | `ghcr.io/erp4us-org/erp4us-sortie-frontend@sha256:<verified-frontend-digest>` |
| Checkout | Assigned Platform checkout → `/workspace`, read/write | Assigned website checkout → `/workspace`, read/write |
| Start | `/bin/bash` (or the approved agent entry command), working directory `/workspace` | Same; allow at least 1 GiB shared memory for Chromium |
| Identity | UID:GID `10001:10001`, or match the non-root owner of the checkout | Same |
| First checks | `rustc -V; cargo fmt --version; cargo clippy --version; docker compose version` | `node -v; npm -v; npm ci; npm run verify` |
| Docker daemon | None by default; opt in for a live rehearsal in a disposable runner | None |

Equivalent interactive launch for a checkout owned by the current non-root
user (set `IMAGE` to a reviewed digest):

```sh
test "$(id -u)" -ne 0
docker run --rm -it --init --shm-size=1g --user "$(id -u):$(id -g)" \
  --env HOME=/tmp/agent-home \
  --mount "type=bind,src=$PWD,dst=/workspace" "$IMAGE" \
  /bin/bash -ec 'mkdir -p "$HOME"; exec /bin/bash'
```

Pull images from the runner, using anonymous reads for public packages or a
short-lived package-read credential held by the runner. Smoke checks use
public inputs and require no runtime credentials. Keep repository write
operations on the host. Never mount a host home, credential store or another
checkout, and never cache or log tokens. Keep npm/Cargo/Maven access based
on public pinned inputs.

Docker daemon access grants control of its host. For live checks, provision
a dedicated disposable VM or a per-agent isolated daemon, with a unique
Compose project and synthetic fixtures. For scripts that use loopback and
bind mounts, prefer running directly in the disposable VM. If using a
container on that VM, match required checkout and scratch paths on both
sides of the daemon and provide loopback connectivity explicitly. Never
use a shared host socket, an unauthenticated daemon, or `--privileged` as
the default. Tear down the fixture project and daemon when the task ends.

If an image, verified digest or registry pull is unavailable, use the
owner repository’s native toolchain pins and documented checks on a
disposable runner. An earlier qualified digest is also an option if it
still matches the checkout’s pins.

## Adoption checkpoint

After publication and verification, the maintainer records the successful
run, selected targets, tags and digests in #25 and coordinates linked
repository-local tasks for the verified variants. A successful `safe-four`
run enables backend, SDK and Platform adoption; UI and website keep their
native fallback until the shared frontend image has its own verified digest.
Those tasks update each repository's canonical `AGENTS.md` or
linked agent instructions through reviewed PRs. Each records the exact
tag and digest, launch command, toolchain checks, dependency installation,
owner test commands and fallback. The parent stays open until those PRs
are reviewed and a disposable test invocation verifies the selected digest,
mounts, non-root identity, isolation, relevant smoke checks and fallback.
