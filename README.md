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

## Local assistant and object storage

Opt-in overlays for development on a Backend checkout, with synthetic data only:
`compose.assistant.yaml` (Registry assistant behind a TLS LiteLLM gateway with a mock
model) and `compose.documents.yaml` (Documents and Master Data article images on Garage).
Copy them into the Backend checkout, then:

```sh
sh scripts/init-dev.sh && python3 tests/integration/identity_fixture.py
sh "$PLATFORM/scripts/init-local-services.sh"   # dev CA, keys, configs in .dev-local
docker compose -f compose.yaml -f compose.assistant.yaml -f compose.documents.yaml up --build -d
```

Registry listens on `127.0.0.1:8095`, Documents on `127.0.0.1:8100`. For a real provider,
copy `infrastructure/local-services/models.provider.example.yaml` outside Git, set
`ERP4US_MODEL_GATEWAY_CONFIG` to it and `ERP4US_MODEL_PROVIDER_KEY_FILE` to a key file, set
the prices in `.dev-local/workspace-models.json`, and add `-f compose.assistant-provider.yaml`.
`docker compose ... down -v` and `rm -r .dev-local` reset everything.

## Develop

```sh
cargo fmt --all -- --check
cargo clippy --workspace --all-targets --locked -- -D warnings
cargo test --workspace --locked
cargo build --locked -p erpctl
python3 tests/integration/erpctl_signing.py --erpctl target/debug/erpctl
docker compose --env-file tests/quality/compose.env -f compose.yaml -f compose.delivery.yaml config --quiet
python3 -B tests/integration/local_services.py --check-config
```

Licensed under [Apache-2.0](LICENSE). See [CONTRIBUTING.md](CONTRIBUTING.md) and [SECURITY.md](SECURITY.md).
