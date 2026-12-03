# ERP4US Platform

Public integration, installation and lifecycle tooling for ERP4US. This repository is a migration candidate under [erp4us#190](https://github.com/erp4us-org/erp4us/issues/190); the existing monorepo remains authoritative until the coordinated cutover.

## Ownership

- Compose and public installation orchestration, cross-service integration and lifecycle operations with `erpctl`.
- Business services and requirements remain in [erp4us](https://github.com/erp4us-org/erp4us); reusable technical libraries and language-neutral contracts belong in [erp4us-sdk](https://github.com/erp4us-org/erp4us-sdk). The browser workspace belongs in [erp4us-ui](https://github.com/erp4us-org/erp4us-ui).
- Private infrastructure is out of scope.

## Development checks

Read [AGENTS.md](AGENTS.md) and [CONTRIBUTING.md](CONTRIBUTING.md). Use the pinned Rust toolchain, a disposable development environment, and synthetic fixtures. From the repository root:

```sh
cargo fmt --all -- --check
cargo clippy --workspace --all-targets --locked -- -D warnings
cargo test --workspace --locked
cargo build --locked -p erpctl
python3 tests/integration/erpctl_signing.py --erpctl target/debug/erpctl
git diff --exit-code -- Cargo.lock
docker compose --env-file tests/quality/compose.env -f compose.yaml -f compose.delivery.yaml config --quiet
```

These commands mirror the candidate baseline CI. Compose syntax verification alone is not a running-stack test. The additional source-pinned runtime rehearsal is staged separately in [PR #5](https://github.com/erp4us-org/erp4us-platform/pull/5); run its script only from a checkout containing that PR, on a disposable Docker host. See the [hosted rehearsal evidence](https://github.com/erp4us-org/erp4us-platform/actions/runs/47084845126).

## Installation and migration status

This is not yet a released standalone distribution. Continue using the [existing source quickstart](https://github.com/erp4us-org/erp4us#run-the-first-slice). Source rehearsal and a verified artifact-only installation are separate acceptance criteria. The latter must reference immutable, provenance-verified owner images and versioned manifests; do not treat mutable tags or staging source snapshots as releases. Final installation, update and recovery instructions follow the coordinated cutover.

The initial source snapshot and its provenance are documented in [PR #1](https://github.com/erp4us-org/erp4us-platform/pull/1). Original paths and history remain upstream. See [LICENSE](LICENSE) and [SECURITY.md](SECURITY.md).
