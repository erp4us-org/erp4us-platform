# erp4us Platform

Installation and operation of [erp4us](https://github.com/erp4us-org/erp4us): Docker Compose
files, the `erpctl` command-line tool, signed release manifests and cross-repository
integration tests.

> **Status: early development.** There is no production release. The services are still built from
> the backend source; a simple self-hosting install from published images is on the
> [roadmap](https://github.com/erp4us-org/erp4us/blob/main/ROADMAP.md).

## Contents

| Path | Purpose |
|---|---|
| `compose*.yaml` | Base stack and one overlay per service |
| `crates/erpctl` | Install, upgrade, back up and verify signed releases |
| `scripts/rehearsal` | Start the full stack from pinned backend and UI revisions and run end-to-end checks |
| `tests/integration` | Integration tests for `erpctl` and the stack |
| `infrastructure` | MongoDB, NATS and Keycloak configuration |
| `docs/operations.md` | Operator guide |

## Run the full stack locally

On a disposable Docker host:

```sh
bash scripts/rehearsal/runtime.sh
```

See [scripts/rehearsal/README.md](scripts/rehearsal/README.md) for options.

## Develop

```sh
cargo fmt --all -- --check
cargo clippy --workspace --all-targets --locked -- -D warnings
cargo test --workspace --locked
cargo build --locked -p erpctl
python3 tests/integration/erpctl_signing.py --erpctl target/debug/erpctl
docker compose --env-file tests/quality/compose.env -f compose.yaml -f compose.delivery.yaml config --quiet
```

Licensed under [Apache-2.0](LICENSE). See [CONTRIBUTING.md](CONTRIBUTING.md) and [SECURITY.md](SECURITY.md).
