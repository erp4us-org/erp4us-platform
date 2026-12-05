# Sortie development and test images

This is the candidate workflow for [Platform #25](https://github.com/erp4us-org/erp4us-platform/issues/25).
It provides Linux amd64 development toolchains. ERP4US product images, releases,
deployments and runner adoption have their own approval paths.

## Inventory and pins

| Target / GHCR package suffix | Inputs reused | Image smoke checks |
| --- | --- | --- |
| `base` | Digest-pinned Python 3.13 Bookworm builder (Git, Bash, curl, OpenSSL and native build tools) | Image architecture, UID, writable home/workspace and no default Docker socket; Git and Python start |
| `backend` | The [attested Java/Maven CI builder](https://github.com/erp4us-org/erp4us/actions/runs/47127995878), digest `sha256:3136b51f2ac5a04861df7bab5b66f74e96ede4481bc082065fa18cec9a765d36` (Temurin 21.0.13.1+2, Maven 3.9.16 with the upstream Guava fix); reuse the backend service builds' pinned Rust 1.100.0 image with rustfmt and Clippy | Upstream Java/Maven smoke including offline Maven validation, `scripts/quality/check.sh --rust` |
| `frontend` | Node 24.22.3 from both `.nvmrc` files; UI locks Playwright 1.65.1 and supplies Chromium's revision; `npm ci` supplies Angular, Astro and Prettier from each checkout | UI format, lint, test typing, build and browser fixtures; website format, lint, unit tests, Astro check, fixture build, links and Chromium playback of both recordings in English and German |
| `sdk` | Same Rust 1.100.0 per SDK `rust-toolchain.toml`; Python for contract checks; Docker CLI for the repo's opt-in local broker harness | Locked resolution, format, Clippy, tests, real isolated JetStream and Python contract checks |
| `platform` | Same Rust 1.100.0 per Platform `rust-toolchain.toml`, Docker CLI 29.5.2 and Buildx 0.34.1 from the same official image, checksummed Compose v2.40.3; Python and OpenSSL for integration tooling | Platform CI's locked Rust checks, offline signing, both Compose syntax checks and Python fixture tests |

The backend's other OCI images are product/runtime artifacts or intermediate
service build stages. Preview Keycloak is a runtime fixture, not a toolchain.
The SDK uses hosted Rust and Python setup; the UI and website use hosted Node
setup, and installed Chromium in UI CI. Platform uses hosted Rust and Docker.
The source revisions that back this inventory and the smoke tests are pinned
in the [workflow](../../.github/workflows/sortie-images.yml). Platform uses
the candidate tree itself. Playwright's installer fetches its pinned browser
revision; the package bytes are verified against the UI lockfile and Debian's
signed dated snapshot fixes the browser library resolution. Source revision
and dependency pins define the toolchain; use the published digest when the
exact image bytes matter.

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

The PR workflow uses read-only permissions. Each target is built and checked
on its own GitHub-hosted VM. The SDK broker uses a disposable Docker network;
the smoke containers do not receive a host daemon socket or GitHub token.
The backend build uses the workflow's read-only token on the runner to
pull and verify the upstream Java builder. Its package must grant Platform
Actions read access if anonymous access is unavailable.
For publishing, a maintainer separately approves and manually dispatches
**Sortie development images** on `main`. Every target must pass smoke and the
reused upstream vulnerability check before the publishing jobs can start.
The publisher loads the same-run archived image, verifies its ID and source
label, pushes it and pulls back by registry digest to compare its ID with
the tested image. The job summary records the tag and `package@sha256:…`;
the workflow attests each digest. Smoke archives expire after one day.
Review the successful run **as a set**: if a publication job fails, any tags
already pushed in that run are unqualified. A rerun creates new tags.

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

## Sortie configuration examples

Use the following as a mapping for the runner's container configuration. The
exact Sortie configuration syntax and runtime wiring must be verified by
the operator during the separately reviewed adoption.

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
public inputs and require no runtime credentials. If Sortie needs GitHub
write operations, prefer its host-side integration or inject a short-lived,
repository-scoped credential at runtime only. Give it rights to the assigned
branch and PR as supported by repository protections; never mount a host
home, credential store or another checkout, and never cache or log tokens.
Keep npm/Cargo/Maven access based on public pinned inputs.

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
run, tags and digests in #25 and coordinates linked repository-local tasks
for backend, UI, SDK and Platform (and website for the shared frontend
variant). Those tasks update each repository's canonical `AGENTS.md` or
linked agent instructions through reviewed PRs. Each records the exact
tag and digest, launch command, toolchain checks, dependency installation,
owner test commands and fallback. The parent stays open until those PRs
and a separate Sortie runtime change are reviewed and a real disposable
agent run verifies the selected digest, mounts, non-root identity,
credential scope, relevant smoke checks and fallback. Platform #25
does not edit the other repositories or switch any actual runner.
