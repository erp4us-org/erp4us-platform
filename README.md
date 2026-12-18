# erp4us Platform

Self-host the open-source ERP [erp4us](https://github.com/erp4us-org/erp4us) with `erpctl`,
[`compose.yaml`](compose.yaml) and the images pinned in [`images.lock`](images.lock).
Early development: use synthetic data only.

## Quickstart

On an x86-64 Linux host with the local container daemon and Compose plugin:

```sh
git clone https://github.com/erp4us-org/erp4us-platform
cd erp4us-platform
curl -fsSL -o erpctl https://github.com/erp4us-org/erp4us-platform/releases/download/erpctl-latest/erpctl
sudo install -m 0755 erpctl /usr/local/bin/erpctl
erpctl init
erpctl up --profile all
erpctl status
```

Trust `.erp4us/stack/tls/ca.pem` locally. Open <https://erp4us.localhost> as `admin`
with the temporary password from `.erp4us/stack/admin-password`. `erpctl down`
stops the stack and keeps the data.

See the [installation guide](https://erp4us.org/docs/install/) and
[operations](docs/operations.md) for profiles, demo data, access, updates and recovery.

## Develop

```sh
cargo fmt --all -- --check
cargo clippy --workspace --all-targets --locked -- -D warnings
cargo test --workspace --locked
cargo build --locked -p erpctl
python3 -B tests/integration/self_host.py --erpctl target/debug/erpctl --check-config
```

Licensed under [Apache-2.0](LICENSE). See [CONTRIBUTING.md](CONTRIBUTING.md) and [SECURITY.md](SECURITY.md).
