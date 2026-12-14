# ERP4US Platform

ERP4US Platform integrates independently deployable ERP4US services and provides installation and lifecycle tooling. The public repository extractions and coordinated source-built runtime integration have landed under [migration #190](https://github.com/erp4us-org/erp4us/issues/190). This is a development integration baseline, not a production distribution; retained legacy paths and outstanding owner handoffs are tracked separately.

## Ownership

- **Platform (this repository):** public Compose orchestration, cross-service integration rehearsals, and installation and lifecycle operations with `erpctl`.
- **[erp4us](https://github.com/erp4us-org/erp4us):** business services, their domain contracts, product requirements and architecture decisions. Each service owns its business rules and data.
- **[erp4us-sdk](https://github.com/erp4us-org/erp4us-sdk):** reusable technical libraries for messaging and identity, and shared protocol contracts.
- **[erp4us-ui](https://github.com/erp4us-org/erp4us-ui):** the browser workspace and its compatibility tests.

See the [current container topology](docs/development/container-topology.md) for the source-pinned development stack and the [architecture baseline](https://github.com/erp4us-org/erp4us/blob/main/docs/architecture/baseline.md) for the logical ERP target.

## Installation and migration status

To try ERP4US today, use the [existing source quickstart](https://github.com/erp4us-org/erp4us#run-the-first-slice). The upstream source paths and quickstarts remain in use during migration. The [initial Platform snapshot](https://github.com/erp4us-org/erp4us-platform/pull/1) records its source provenance.

For the joined local NovaMotion Workspace with synthetic business records, see the [exact-pin developer launch and browser walkthrough](scripts/rehearsal/README.md#full-joined-local-developer-handoff-241).

For an operator-only browser rehearsal with real Preview OIDC, follow the [restricted-access development demonstrator runbook](docs/development/restricted-demonstrator.md).

The [signed rehearsal merged in PR #10](https://github.com/erp4us-org/erp4us-platform/pull/10) passed in the [PR runtime check](https://github.com/erp4us-org/erp4us-platform/actions/runs/47325894907) using backend revision `9a7e749c228590bae37ab8afb0f98bc30fe5b87c`. That run covered two separate paths:

- **Source-pinned Compose runtime:** build the owner images from that exact backend revision and run a synthetic cross-service workflow through Procurement and explicit purchase issuance.
- **Signed `erpctl` lifecycle:** install only the loopback Master Data development stack (Master Data and MongoDB). The fixture uses a disposable signer and puts the source-built Master Data image in a temporary loopback registry. It verifies digest-pinned install and readiness, signed prefetch and upgrade, recovery to the last committed release after a failed upgrade, and preservation of a scoped Article. It also checks backup tamper rejection and restore into a separate empty deployment on the same release. See the [`erpctl` operator guide](docs/development/erpctl.md) and [release manifest specification](docs/specifications/platform-release-manifest.md).

`erpctl` consumes prebuilt images by digest without building on the deployment host. The rehearsal builds those fixtures from source and uses development trust. It does not qualify a standalone release or a production trust root. A clean-host installation of the complete platform using only published, immutable, provenance-verified artifacts and versioned signed manifests remains a distribution acceptance requirement tracked in [#144](https://github.com/erp4us-org/erp4us/issues/144), not a blocker for continued development.

See the [pull-only development alpha qualification](docs/development/pull-only-alpha.md) for producer handoffs, the candidate contract and the clean-host and upgrade acceptance checks.
See the [Alpha.2 restricted VPS handoff](docs/development/alpha2-operator.md) for the exact HTTPS candidate and the [domain alpha profiles](docs/development/domain-alpha.md) for the installer, Workspace `demo-oidc.json` contract and separate isolated and private review scopes.
The [public synthetic demo preparation](docs/development/public-synthetic-demo.md) provides the bounded ingress candidate, isolated checks and operator acceptance contract.

The [Platform #11 runtime rehearsal](https://github.com/erp4us-org/erp4us-platform/actions/runs/47418376464) passed at `d12c726eaa52a227258f5f5d4cefbfff2a7a656e`, against backend `1c05ca999d63525412cbae7235f829e21c14c5ac` and UI `ca21e197a13809173344dc2e898d57275990e5b6`. It exercises the opt-in observer, scoped diagnostic API and live browser grant/redaction checks with synthetic data. Platform main [CI](https://github.com/erp4us-org/erp4us-platform/actions/runs/47428135135) passed after the merge; the runtime rehearsal remains PR-only. See the [cutover checklist](docs/migration/cutover-checklist.md) for the owner handoff and retained paths.

For the opt-in host inventory, resource samples, sanitized event feed and
component provenance, see the [runtime observer runbook and artifact contract](docs/development/runtime-observer.md).

The [private identity directory recipe](docs/development/private-identity-directory.md)
configures the optional read-only Keycloak adapter for Master Data.

## Development checks

Read [AGENTS.md](AGENTS.md) and [CONTRIBUTING.md](CONTRIBUTING.md). Prefer the [digest-pinned Platform development image](docs/development/sortie-images.md#platform-checkout) for static and offline checks. For [native validation](docs/development/sortie-images.md#native-platform-fallback), use the pinned Rust toolchain, a disposable development environment, and synthetic fixtures. Select the checks relevant to the change and run them from the repository root:

```sh
cargo fmt --all -- --check
cargo clippy --workspace --all-targets --locked -- -D warnings
cargo test --workspace --locked
cargo build --locked -p erpctl
python3 tests/integration/erpctl_signing.py --erpctl target/debug/erpctl
git diff --exit-code -- Cargo.lock
docker compose --env-file tests/quality/compose.env -f compose.yaml -f compose.delivery.yaml config --quiet
```

These commands cover the [Platform CI](https://github.com/erp4us-org/erp4us-platform/actions/runs/47329602604) static and offline checks. Compose syntax verification does not start a stack. The separate required `rehearsal` check runs on pull requests into `main`. Follow [the rehearsal guide](scripts/rehearsal/README.md) to run `bash scripts/rehearsal/runtime.sh` on a disposable Docker host.

See [development and test images](docs/development/sortie-images.md) for the toolchain inventory, publication evidence and adoption checkpoint.

## Contributing and license

Follow [CONTRIBUTING.md](CONTRIBUTING.md) and [AGENTS.md](AGENTS.md), including DCO sign-off and required CI checks. The project is licensed under [Apache-2.0](LICENSE). See [SECURITY.md](SECURITY.md) for vulnerability reporting.
