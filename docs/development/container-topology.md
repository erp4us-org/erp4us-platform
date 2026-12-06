# Current container topology

This is the public **source-build development configuration** under
[migration #190](https://github.com/erp4us-org/erp4us/issues/190). Its Compose
model and source wiring were checked at these revisions:

| Input | Exact revision |
| --- | --- |
| Platform Compose and fixtures | [`b497a496768d16a096e71579d996e07cbac0d001`](https://github.com/erp4us-org/erp4us-platform/tree/b497a496768d16a096e71579d996e07cbac0d001) |
| Rust services | [`7b3542da1d2e4398f72553a64c78e19e5a080a42`](https://github.com/erp4us-org/erp4us/tree/7b3542da1d2e4398f72553a64c78e19e5a080a42/services) |
| Angular UI | [`27371f5a45aebc9d4c5ad3c9ba711f34f2977ffc`](https://github.com/erp4us-org/erp4us-ui/tree/27371f5a45aebc9d4c5ad3c9ba711f34f2977ffc) |
| Backend identity and messaging SDK | [`22a40011935fa0e6d8b0c04d86812ad3db9c18ae`](https://github.com/erp4us-org/erp4us-sdk/tree/22a40011935fa0e6d8b0c04d86812ad3db9c18ae), from the backend [Cargo.lock](https://github.com/erp4us-org/erp4us/blob/7b3542da1d2e4398f72553a64c78e19e5a080a42/Cargo.lock) |

The table and links below describe that snapshot. See the
[rehearsal inventory](../../scripts/rehearsal/scenario-v1.json) for the current
Backend, UI and locked SDK pins. The [runner](../../scripts/rehearsal/runtime.sh) builds seven
independent Rust package images from the backend workspace, then starts
selected roles using Platform Compose. The SDK is a build dependency.

## Configured paths

The diagram combines optional overlays; only Master Data and MongoDB with
its init job are in the base file. Arrows show requests or event flow; the
table lists one-shot jobs and opt-in roles.

```mermaid
flowchart LR
    UI["Angular UI (host dev server)"]
    UI -. preview sign-in .-> OIDC["Keycloak (preview overlay)"]
    UI -->|loopback HTTP via dev proxy| APIs["Master Data, Sales, Inventory,<br/>Procurement, Manufacturing APIs"]
    UI -->|loopback HTTP via dev proxy| Diag["Diagnostics API"]
    OIDC -. host prepares policy and JWKS .-> Files["Mounted identity files"]
    Files -.-> APIs
    Files -.-> Diag
    Diag -->|Master Data and Manufacturing readiness| APIs
    Observer["Optional host observer"] -. read-only artifact .-> Diag
    APIs -->|logical owner databases| Mongo[("One MongoDB container")]
    Mongo -->|Master Data outbox| Article["Article relay"]
    Mongo -->|Sales outbox| Sales["Sales relay"]
    Mongo -->|Inventory plan outbox| Plan["Inventory plan relay"]
    Article -->|Article registered| NATS["One NATS server with JetStream"]
    Sales -->|Sales order confirmed| NATS
    Plan -->|Material plan netted| NATS
    NATS -->|Article registered| Receipts["Article receipts consumer"]
    NATS -->|Sales order confirmed| Inv["Inventory worker"]
    NATS -->|Material plan netted| Proc["Procurement worker"]
    Receipts -->|article_receipts| Mongo
    Inv -->|inventory| Mongo
    Proc -->|procurement| Mongo
    Diag <-->|metadata, heartbeat and interval observation| NATS
```

### Services, roles and overlays

API ports below are the default host loopback bindings. Multiple roles in an
owner row reuse the same Rust image; database init jobs use the MongoDB image.

| Rust package / build | Compose source | Configured roles and data paths |
| --- | --- | --- |
| [Master Data](https://github.com/erp4us-org/erp4us/blob/7b3542da1d2e4398f72553a64c78e19e5a080a42/services/master-data/Dockerfile) | [Base](../../compose.yaml), [Manufacturing](../../compose.manufacturing.yaml) | `master-data` API (:8080) owns `master_data` and writes the Article outbox there. `master-data-seed` seeds preview partners with the `seed` profile. The MongoDB first-start script creates the database user; `mongo-init` initializes the replica set. |
| [Sales](https://github.com/erp4us-org/erp4us/blob/7b3542da1d2e4398f72553a64c78e19e5a080a42/services/sales/Dockerfile) | [Sales](../../compose.sales.yaml), [Sales events](../../compose.sales-events.yaml) | `sales` API (:8092) and `sales-db-init` use `sales`. The events overlay adds `sales-relay`, which publishes confirmed orders from the Sales outbox. |
| [Inventory](https://github.com/erp4us-org/erp4us/blob/7b3542da1d2e4398f72553a64c78e19e5a080a42/services/inventory/Dockerfile) | [Inventory](../../compose.inventory.yaml) | `inventory` API (:8093), `inventory-db-init` and `inventory-seed` (`seed`) use `inventory`. `inventory-consumer-init` provisions the confirmed-order consumer; `inventory-worker` handles those events in `inventory`. `inventory-plan-relay` publishes netted material plans from the Inventory outbox. |
| [Procurement](https://github.com/erp4us-org/erp4us/blob/7b3542da1d2e4398f72553a64c78e19e5a080a42/services/procurement/Dockerfile) | [Procurement](../../compose.procurement.yaml), [approvals](../../compose.procurement-approvals.yaml) | `procurement` API (:8094) and `procurement-db-init` use `procurement`. `procurement-consumer-init` provisions the material-plan consumer; `procurement-worker` consumes those plans into `procurement`. The opt-in approvals overlay mounts a selected budget policy into the API. |
| [Manufacturing](https://github.com/erp4us-org/erp4us/blob/7b3542da1d2e4398f72553a64c78e19e5a080a42/services/manufacturing/Dockerfile) | [Manufacturing](../../compose.manufacturing.yaml) | `manufacturing` API (:8090), `manufacturing-db-init` and `manufacturing-seed` (`seed`) use `manufacturing`. This overlay defines no Manufacturing broker worker or relay. |
| [Diagnostics](https://github.com/erp4us-org/erp4us/blob/7b3542da1d2e4398f72553a64c78e19e5a080a42/services/diagnostics/Dockerfile) | [Diagnostics](../../compose.diagnostics.yaml), [observer](../../compose.diagnostics-observer.yaml), [probe code](https://github.com/erp4us-org/erp4us/blob/7b3542da1d2e4398f72553a64c78e19e5a080a42/services/diagnostics/src/main.rs) | `diagnostics` API (:8091) probes Master Data and Manufacturing, observes JetStream metadata and Article Relay heartbeat/configuration, and has no MongoDB connection. The optional [host observer](../../scripts/observe-preview-runtime.py) produces a redacted artifact mounted read-only into Diagnostics; it is not a Compose service. |
| [Article Delivery](https://github.com/erp4us-org/erp4us/blob/7b3542da1d2e4398f72553a64c78e19e5a080a42/services/article-delivery/Dockerfile) | [Delivery](../../compose.delivery.yaml), [broker config](../../infrastructure/compose/article-nats.conf), [role commands](https://github.com/erp4us-org/erp4us/blob/7b3542da1d2e4398f72553a64c78e19e5a080a42/services/article-delivery/src/main.rs) | `delivery-init` provisions JetStream; `article-relay` uses the Master Data outbox and heartbeat settings in `master_data`. `article-receipts` consumes Article events into `article_receipts`, provisioned by `receipts-db-init`. The `operator` profile adds `article-replay` (explicit `replay <sequence>` command) and `article-config-reader` (`get-heartbeat`). No HTTP API. |

- **Persistence and transport.** The owner database names refer to logical
  databases on the same `mongo` container and `mongo-data` volume. The
  [replica-set init](../../infrastructure/compose/init-replica-set.sh)
  configures one voting member for transactions; there is no redundant
  member or failover. MongoDB redundancy is deferred to [#253](https://github.com/erp4us-org/erp4us/issues/253).
  `nats` is also a single container, with JetStream on `jetstream-data`.
- **UI and identity.** The pinned [Angular dev proxy](https://github.com/erp4us-org/erp4us-ui/blob/27371f5a45aebc9d4c5ad3c9ba711f34f2977ffc/proxy.cjs)
  routes to the six APIs over loopback. The UI runs separately on the host;
  no UI container is declared. The [Preview identity overlay](../../compose.preview-identity.yaml)
  adds a locally [source-built Keycloak](../../infrastructure/preview-identity/Dockerfile)
  on `https://127.0.0.1:9443`. The pinned [preview launcher](https://github.com/erp4us-org/erp4us/blob/7b3542da1d2e4398f72553a64c78e19e5a080a42/scripts/demo-start.sh)
  configures OIDC on the host and points the APIs to generated policy and
  JWKS files. The APIs use those mounted files; the source rehearsal uses a
  synthetic issuer fixture instead of signing in to Keycloak.

## Reproduce the Compose checks

From the Platform repository root, use a Compose CLI as in the
[native fallback](sortie-images.md#native-platform-fallback). To reproduce
the exact snapshot, use the Platform revision above. The checks use only
synthetic values and deliberately nonexistent mount paths; `config --quiet`
validates the model without building images, mounting files or starting services.

```sh
env -i PATH="$PATH" bash <<'SH'
set -eu
export DOCKER_CONFIG
DOCKER_CONFIG=$(mktemp -d)
trap 'rmdir "$DOCKER_CONFIG"' EXIT

if command -v docker-compose >/dev/null; then
    compose=(docker-compose)
else
    compose=(docker compose)
fi

git rev-parse HEAD
"${compose[@]}" version

export COMPOSE_PROJECT_NAME=erp4us-topology-syntax
export DEV_MANUFACTURING_MONGO_PASSWORD=syntax-fixture
export DEV_SALES_MONGO_PASSWORD=syntax-fixture
export DEV_INVENTORY_MONGO_PASSWORD=syntax-fixture
export DEV_PROCUREMENT_MONGO_PASSWORD=syntax-fixture
export ERP4US_DIAGNOSTICS_ARTIFACT_DIR="$DOCKER_CONFIG/observer-fixture"
export ERP4US_PROCUREMENT_BUDGET_POLICY_FILE="$DOCKER_CONFIG/budget-fixture.json"

base=(--env-file tests/quality/compose.env -f compose.yaml)
delivery=("${base[@]}" -f compose.delivery.yaml)
owners=("${delivery[@]}" -f compose.manufacturing.yaml -f compose.diagnostics.yaml
    -f compose.sales.yaml -f compose.sales-events.yaml
    -f compose.inventory.yaml -f compose.procurement.yaml)

"${compose[@]}" "${base[@]}" config --quiet
"${compose[@]}" "${delivery[@]}" config --quiet
"${compose[@]}" "${owners[@]}" --profile seed --profile operator \
    -f compose.procurement-approvals.yaml -f compose.diagnostics-observer.yaml config --quiet
ERP4US_IDENTITY_DIR=./.erp4us-preview \
    "${compose[@]}" "${owners[@]}" -f compose.preview-identity.yaml config --quiet
SH
```

The [pinned rehearsal guide](../../scripts/rehearsal/README.md) provides
`runtime.sh --check-config` to check the source pins and staged Compose models
together. The [earlier hosted rehearsal](https://github.com/erp4us-org/erp4us-platform/actions/runs/47547279180)
provides separate live evidence with the same backend/UI pins. This snapshot
does not identify a running deployment, qualify Preview OIDC sign-in, or
establish a complete artifact-only installation.

## Logical ERP target

The [ERP architecture baseline](https://github.com/erp4us-org/erp4us/blob/main/docs/architecture/baseline.md)
describes the logical API/Agent Gateway, Documents and S3-compatible storage;
[RFC #248](https://github.com/erp4us-org/erp4us/issues/248) proposes optional
federated RAG and derived indexes. Those components are absent from this
Compose model. The Angular development proxy routes to owner APIs and does
not implement the target gateway. The separate
[Pages showcase #20](https://github.com/erp4us-org/erp4us-org.github.io/issues/20)
tracks how the architecture and product concepts are presented publicly.
