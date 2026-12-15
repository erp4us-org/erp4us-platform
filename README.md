# erp4us Platform

Installation and operation of [erp4us](https://github.com/erp4us-org/erp4us): Docker Compose
files, the `erpctl` command-line tool, the release manifest `images.lock` and cross-repository
integration tests.

> **Status: early development.** There is no production release yet. `erpctl up` runs the
> Backend and UI images pinned by digest in [`images.lock`](images.lock).

## Quickstart

On a Linux x86_64 host with Docker Engine and the Compose plugin. The stack images are
pulled from ghcr; `erpctl` is a single static file built from `main`:

```sh
git clone https://github.com/erp4us-org/erp4us-platform && cd erp4us-platform
curl -fsSL -o erpctl https://github.com/erp4us-org/erp4us-platform/releases/download/erpctl-latest/erpctl
sudo install -m 0755 erpctl /usr/local/bin/erpctl   # or: cargo install --locked --path crates/erpctl
erpctl init     # all secrets, certificates and the first Keycloak user, in .erp4us/
erpctl up       # core stack: pulls the pinned images, waits until healthy
```

Open <https://erp4us.localhost> and sign in through Keycloak as `admin` with the
password in `.erp4us/stack/admin-password`; Keycloak then asks for a new one. Import
`.erp4us/stack/tls/ca.pem` into the browser to trust the local certificate.
`erpctl up --profile all` adds sales, purchasing, inventory, manufacturing and
diagnostics; `erpctl down` stops the stack and keeps the data. To update, take a backup
with `erpctl backup create`, `git pull`, download `erpctl` again and run `erpctl update`
([backup and restore](docs/operations.md#update-backup-and-restore)).
Single services can be restarted and updated from the admin panel while `erpctl agent`
runs ([details](docs/operations.md#single-services-from-the-admin-panel)).
Every `images.lock` on `main` is a release named `YYYY.MM.DD.N`: CI tags it with the
`Changelog:` lines of its pull requests. `erpctl status` shows the running release; the agent
tells the admin panel when `main` has a newer one.
`erpctl demo-data` fills an empty installation with synthetic demo data ([details](docs/operations.md#self-hosted-install)).

For development, build the images from checkouts of
[erp4us](https://github.com/erp4us-org/erp4us) and
[erp4us-ui](https://github.com/erp4us-org/erp4us-ui):
`erpctl up --build-from ../erp4us --ui-from ../erp4us-ui`.
Settings, a real model provider and users: [docs/operations.md](docs/operations.md#self-hosted-install).

## Contents

| Path | Purpose |
|---|---|
| `compose.yaml` | The stack: core services plus the profiles `sales`, `purchasing`, `inventory`, `manufacturing`, `diagnostics` |
| `images.lock` | erp4us image digests that `erpctl up` uses; `compose.build.yaml` is the development fallback |
| `crates/erpctl` | Initialize, start, update, back up and restore the stack from `images.lock` |
| `infrastructure` | MongoDB, NATS, Keycloak, Caddy and model gateway configuration |
| `tests/integration` | Integration tests for `erpctl` and the stack |
| `docs/operations.md` | Operator guide |

## Develop

```sh
cargo fmt --all -- --check
cargo clippy --workspace --all-targets --locked -- -D warnings
cargo test --workspace --locked
cargo build --locked -p erpctl
python3 -B tests/integration/self_host.py --erpctl target/debug/erpctl --check-config
```

Licensed under [Apache-2.0](LICENSE). See [CONTRIBUTING.md](CONTRIBUTING.md) and [SECURITY.md](SECURITY.md).
