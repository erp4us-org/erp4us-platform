# erp4us Platform

Installation and operation of [erp4us](https://github.com/erp4us-org/erp4us): Docker Compose
files, the `erpctl` command-line tool, signed release manifests and cross-repository
integration tests.

> **Status: early development.** There is no production release yet, and the Backend and
> UI images are not published as a pinned set yet (see [`images.lock`](images.lock)).

## Quickstart

On a Linux host with Docker Engine and the Compose plugin, and Rust to build `erpctl`:

```sh
git clone https://github.com/erp4us-org/erp4us-platform && cd erp4us-platform
cargo install --locked --path crates/erpctl
erpctl init     # all secrets, certificates and the first Keycloak user, in .erp4us/
erpctl up       # core stack: pulls the pinned images, waits until healthy
```

Open <https://erp4us.localhost> and sign in through Keycloak as `admin` with the
password in `.erp4us/stack/admin-password`; Keycloak then asks for a new one. Import
`.erp4us/stack/tls/ca.pem` into the browser to trust the local certificate.
`erpctl up --profile all` adds sales, purchasing, inventory, manufacturing and
diagnostics; `erpctl down` stops the stack and keeps the data.

Until `images.lock` lists published images, `erpctl up` names the missing ones. For
development, build them from checkouts of
[erp4us](https://github.com/erp4us-org/erp4us) and
[erp4us-ui](https://github.com/erp4us-org/erp4us-ui):
`erpctl up --build-from ../erp4us --ui-from ../erp4us-ui`.
Settings, a real model provider and users: [docs/operations.md](docs/operations.md#self-hosted-install).

## Contents

| Path | Purpose |
|---|---|
| `compose.yaml` | The stack: core services plus the profiles `sales`, `purchasing`, `inventory`, `manufacturing`, `diagnostics` |
| `images.lock` | erp4us image digests that `erpctl up` uses; `compose.build.yaml` is the development fallback |
| `crates/erpctl` | Initialize, start and stop the stack; install, upgrade, back up and verify signed releases |
| `infrastructure` | MongoDB, NATS, Keycloak, Caddy and model gateway configuration |
| `scripts/rehearsal` | Start the full stack from pinned Backend and UI revisions and run end-to-end checks |
| `tests/integration` | Integration tests for `erpctl` and the stack |
| `docs/operations.md` | Operator guide |

## Develop

```sh
cargo fmt --all -- --check
cargo clippy --workspace --all-targets --locked -- -D warnings
cargo test --workspace --locked
cargo build --locked -p erpctl
python3 tests/integration/erpctl_signing.py --erpctl target/debug/erpctl
python3 -B tests/integration/self_host.py --erpctl target/debug/erpctl --check-config
```

Licensed under [Apache-2.0](LICENSE). See [CONTRIBUTING.md](CONTRIBUTING.md) and [SECURITY.md](SECURITY.md).
