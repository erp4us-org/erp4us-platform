# Development and test images

This workflow was developed for [Platform #25](https://github.com/erp4us-org/erp4us-platform/issues/25).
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

### Platform checkout

Prefer the Linux amd64 Platform image for static and offline checks. The
[successful `safe-four` dispatch](https://github.com/erp4us-org/erp4us-platform/actions/runs/47545474634)
on `main` at `46ec6438e3fb8923c23819daf91456eb89803b00` passed the selected
base, backend, SDK and Platform checks and all four publisher jobs. See
the [Platform smoke job](https://github.com/erp4us-org/erp4us-platform/actions/runs/47545474634/job/145753006312)
for the exact-image scan and fixture checks, and the
[Platform publisher](https://github.com/erp4us-org/erp4us-platform/actions/runs/47545474634/job/145754394803)
for the registry pull-back and attestation of the tested image. The
[base publisher](https://github.com/erp4us-org/erp4us-platform/actions/runs/47545474634/job/145754394764)
verified base manifest `sha256:9bb090ccdfd426ecbfc336daa0c4ed0d4cef8d40e6d09525890f5d8efcc081b4`.
The source tag for both is `source-46ec6438e3fb8923c23819daf91456eb89803b00-run-47545474634-1`.
Use the Platform manifest subject digest below. The frontend image remains
outside this publication; UI and website use their native instructions.

Run from the root of the assigned Platform checkout on a disposable runner
as its non-root owner. The checkout needs self-contained Git metadata
and no credentials or real fixture data. The runner must map the selected
UID/GID to a non-root identity with write access to the mount; use the
native fallback if the mount cannot satisfy these requirements.

```sh
(
  set -eu
  test "$(id -u)" -ne 0
  IMAGE='ghcr.io/erp4us-org/erp4us-sortie-platform@sha256:451dbb18fb150d88e4d0236da9190f57216b3fa0de041dd75f2360e093a6ec0f'
  docker pull --platform linux/amd64 "$IMAGE"
  docker run --rm --init --pull=never --platform linux/amd64 \
    --user "$(id -u):$(id -g)" --workdir /workspace \
    --mount "type=bind,src=$PWD,dst=/workspace" "$IMAGE" \
    /bin/bash -euc '
      id
      test "$(id -u)" -ne 0
      test -w /workspace
      test ! -S /var/run/docker.sock
      HOME=$(mktemp -d /tmp/platform-home.XXXXXX)
      CARGO_HOME="$HOME/.cargo"
      export HOME CARGO_HOME
      mkdir -p "$CARGO_HOME"
      git rev-parse HEAD
      rustup show active-toolchain
      rustc --version
      cargo fmt --version
      cargo clippy --version
      cargo fetch --locked
      bash infrastructure/sortie/smoke.sh platform
    '
)
```

The image supplies Rust, native build tools, Python, OpenSSL and the Docker
CLI with Compose and Buildx. Cargo needs network access to fetch the public
dependencies pinned in `Cargo.lock`. The Python fixture tests use the
standard library. The smoke script checks
the Rust version against `rust-toolchain.toml`, runs locked metadata, fmt,
Clippy, tests and the `erpctl` build, tests offline signing with disposable
keys, checks Docker CLI/plugin versions and both synthetic Compose models,
runs the observer and rehearsal inventory fixture tests, and checks that
`Cargo.lock` stays unchanged. Compose syntax checks need no daemon.

The writable home and Cargo downloads are discarded with the container;
`target/` stays local to the checkout and should not be staged. If reusing
downloads, use a separate disposable cache for this checkout, architecture,
toolchain and lockfile, without credentials or build outputs.

Pull images from the runner, using anonymous reads for public packages or a
short-lived package-read credential held by the runner. Smoke checks use
public inputs and require no runtime credentials. Commit and push on the
host. Never mount a host home, credential store or another checkout, and
never cache or log tokens. Keep npm/Cargo/Maven access based on public
pinned inputs.

### Native Platform fallback

If Docker, the verified digest or registry access is unavailable, use a
disposable native runner. Install the Rust toolchain and components from
[`rust-toolchain.toml`](../../rust-toolchain.toml), native build tools and
OpenSSL development headers, Git, Python 3 and OpenSSL. Use a writable,
disposable Cargo home, run `rustup show` and `cargo fetch --locked`, then
follow the [`erpctl` and `compose-syntax` jobs in Platform CI](../../.github/workflows/ci.yml)
from the checkout root with the documented synthetic inputs. A trusted
standalone `docker-compose` can run the same `config --quiet` checks
without a daemon; record its version and any checks you could not run.
Record the checkout revision (`git rev-parse HEAD`), commands and results.
A native run does not verify the GHCR pull or container launch.

Docker daemon access grants control of its host. For live checks, provision
a dedicated disposable VM or a per-agent isolated daemon, with a unique
Compose project and synthetic fixtures. Prefer running
`bash scripts/rehearsal/runtime.sh` directly on the disposable host because
the [live rehearsal](../../scripts/rehearsal/README.md) uses loopback and
bind mounts. Never use a shared host socket, an unauthenticated daemon or
`--privileged` as the default. Tear down the fixture project and daemon
when the task ends. The separate required PR rehearsal still supplies live
runtime evidence.

### Website checkout

Until a frontend digest qualifies, use the website's native toolchain. With
a verified frontend digest, set `IMAGE` to that digest and run from the
assigned website checkout as its non-root owner:

```sh
(
  set -eu
  test "$(id -u)" -ne 0
  docker run --rm -it --init --shm-size=1g --user "$(id -u):$(id -g)" \
    --env HOME=/tmp/agent-home \
    --mount "type=bind,src=$PWD,dst=/workspace" "$IMAGE" \
    /bin/bash -ec 'mkdir -p "$HOME"; exec /bin/bash'
)
```

In the container, run `node -v`, `npm -v`, `npm ci` and `npm run verify`.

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
