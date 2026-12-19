# nabsctl changes

`nabsctl` (named `erpctl` up to 0.6.0) uses its own pre-1.0 SemVer, independent of the product release,
manifest schema, REST/NATS contracts, source commit and image digests. The CLI
reports the Cargo package version. At the end of a coherent functional change,
update `Cargo.toml`, `Cargo.lock` and these notes together: patch for fixes,
minor for features or an explicitly documented pre-1.0 incompatible change.
Documentation-only changes do not require a bump. Existing compatibility and
release approvals still apply; a version bump does not create a tag or publish
an artifact. See the [component versioning decision][policy].

## 0.7.0

- Rename the product to NABS: the CLI is `nabsctl` (release `nabsctl-latest`), the
  default `--root` is `.nabs`, `compose.env` keys are `NABS_*`, Compose projects are
  `nabs-<id>`, the realm is `nabs` with the clients `nabs-workspace` and `nabs-users`,
  the login themes are `nabs-v1` and `nabs-demo-v1`, the Mongo replica set is `nabs`
  and paths in the containers are under `/etc|/run|/opt|/var/lib/nabs`. Installations
  made by `erpctl` are not migrated: create them again with `nabsctl init`.

## 0.6.0

- Add `erpctl agent`: Diagnostics reaches it on a socket in the stack directory to
  list installed, available and previous images and to restart, update or roll back
  one service from the admin panel. A failed update returns to the previous image.
- Diagnostics runs as user 10001 and gets the agent's socket, deployment and user.

## 0.5.0

- Add `erpctl update`: bring an installation to the checked-out `images.lock`, add
  newly generated settings, give `admin` the release's permissions and recreate the
  remembered profiles.
- Add `erpctl backup create`, `backup verify` and `backup restore`: one bundle with the
  stack directory, every volume and SHA-256 digests; restore only into an empty
  deployment of the same `images.lock`.

## 0.4.0

- `images.lock` is the release manifest. Remove the signed-manifest and bundle
  flows that only drove the Master Data development stack and the alpha bundles:
  `install`, `status`, `start`, `stop`, `restart`, the former `update` and
  `backup` subcommands, `alpha`, `reset`, `runtime-versions`, `restart-agent` and
  `release` with its milestone flags (`--restricted-development-alpha`,
  `--domain-alpha-rehearsal`, `--domain-alpha-private`,
  `--alpha3-restricted-private`). `init` no longer takes `--profile` or
  `--channel`.

## 0.3.0

- Add the self-hosted install: `erpctl init` now also generates the Compose
  stack state (secrets, local CA and certificates, Keycloak realm with the first
  administrator, identity policy) under `.erp4us/stack`, and `erpctl up`,
  `erpctl down` and `erpctl compose` run the single `compose.yaml` with
  profiles. The default `--root` is now `.erp4us`.

## 0.2.0

- Extend the read-only runtime identity report with component provenance and
  explicit candidate compatibility.
- Read signed manifest schema 3 for per-platform build identity. Use
  `erpctl` 0.2.0 or later for lifecycle operations after an install or update
  records component provenance.

## 0.1.0 — existing baseline

- The existing CLI verifies signed release manifests and bundles, operates the
  development Compose lifecycle, backs up and restores Master Data, and plans
  rehearsed updates. It also exposes recorded release identity for the local
  runtime observer. This is the previously declared package version.

[policy]: https://github.com/notbs-org/core/issues/617
