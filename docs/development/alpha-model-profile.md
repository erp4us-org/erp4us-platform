# Optional alpha model profile

The restricted [pull-only alpha](pull-only-alpha.md) remains AI-off by
default. Platform [#86](https://github.com/erp4us-org/erp4us-platform/issues/86)
provides an independent Registry/Agent Gateway fixture alongside it. The
fixture pulls the published Registry digest and exercises the
[owner's read-only workspace pilot][pilot] in an isolated namespace. This
does not qualify a signed AI-on product bundle.

## Configure the optional pilot

The `off` profile retains deterministic workspace lookup when Registry is
present; omitting `ERP4US_WORKSPACE_INTENT_CONFIG` disables the workspace
routes entirely. The `on` profile additionally allows one verified tenant and
organization to opt into model-assisted classification. Registry chooses an
exact, authorized read from its fixed catalog and sends the original bearer
and scope only to the reviewed owners. The model never chooses an owner,
supplies verified identity, or grants permission to mutate.

Prepare a private operator JSON file. The following values illustrate the
shape only; substitute your approved loopback sockets, scope, model alias,
limit and secret mount. `model`, `embedding` and `index` must all be `null`
in `off` mode. In `on` mode the last two may both be `null`.

```json
{
  "mode": "on",
  "master_data": "127.0.0.1:8080",
  "inventory": "127.0.0.1:8081",
  "model": {
    "scope": {
      "tenant": "ddcae139-c1e8-47d2-8b48-349cb6f30ce5",
      "organization": "3e793fb5-75a7-45f6-8f66-45a58fcec674"
    },
    "calls_per_minute": 2,
    "generation": {
      "endpoint": "127.0.0.1:18888",
      "model_id": "replace-with-reviewed-text-alias",
      "max_input_tokens": 1024,
      "secret_file": "/run/secrets/workspace-model"
    }
  },
  "embedding": null,
  "index": null
}
```

```sh
python3 -B scripts/alpha-model-profile.py \
  --profile "$PRIVATE_PROFILE_JSON" --output "$NEW_REGISTRY_CONFIG"
```

The renderer writes a new private file. Mount it read-only and readable by
Registry's UID 10001, and set `ERP4US_WORKSPACE_INTENT_CONFIG` to the in-container
path. Mount any separate bearer file read-only for that UID; the renderer never
reads it. Use `null` for `secret_file` only if the approved local endpoint needs
no bearer. For Registry identity and store prerequisites see the [owner runtime
runbook][runtime]. Installations need reviewed namespace wiring for both owner
sockets and appropriately scoped same-origin ingress for the exact workspace
route. The authenticated AI-off bundle schema does not yet admit that
topology. Do not layer the fixture Compose model over an installed bundle.

The generation profile is used for classification only. Extraction is not
implemented in this published image. Embeddings are independent: for a
planned embedding profile and reviewed index, supply the `embedding` and
`index` objects with `model_id`, positive `dimensions`, and `index_version`.
The renderer rejects a mismatch even when only the model or index version
changes. Use a new index version and reindex under the index owner's procedure
before enabling an incompatible profile. The check compares operator-supplied
metadata; it neither inspects an index nor registers a route, reads a vector,
or sends an embedding request.

### Synthetic trusted HTTPS (Backend #315)

For the source fixture, set `mode` to `trusted-https`, keep both `embedding`
and `index` null, and replace `generation.endpoint` with:

```json
{
  "origin": "https://fixture-model.invalid:18092",
  "connect_ip": "127.0.0.1",
  "ca_file": "/fixture/model-ca.der"
}
```

In this mode `generation.secret_file` is required. The fixture generates a
local CA and DNS-name leaf certificate and stages the DER trust anchor,
configuration and synthetic bearer in Registry's read-only volume. The leaf
key lives in the driver volume; neither the CA private key nor user identity
keys are mounted in Registry. The renderer accepts only reserved `.invalid`
DNS origins and literal IPv4 loopback connect addresses for this rehearsal.
Registry sends a single TLS-verified `POST /v1/chat/completions`, with the
origin name for SNI and Host. The fast text alias alone can classify an
authorized read. Assistant, reasoning and embedding routes are metadata;
embedding health remains `disabled`. Removing the `model` object restores
deterministic reads; the classic AI-off installation model remains separate.

The [owner's exact HTTPS contract][https-pilot] covers explicit TLS trust,
usage and egress limits. Product activation requires a compatible, published
Registry digest and reviewed ingress, namespace and admission wiring. See
the [owner and store reconciliation](demonstrator-qualification-90.md).

### Loopback-only published fixture

The previously published Registry adapter uses exactly one operator-selected IPv4
loopback socket and `POST /v1/chat/completions`. Only a LiteLLM listener in the
**same Registry namespace** with upstream forwarding prohibited fits this
contract. For that setup the operator supplies the socket and the LiteLLM
model alias in `generation`, configures bearer validation on the listener
if needed, and verifies the reviewed input maximum (including templates)
and the 128-token completion ceiling. Configure the listener to disable prompt
logging, persistence, forwarding and provider fallbacks, and enforce no
upstream egress at the network boundary. A DNS name, bridge hostname, HTTPS
URL or loopback relay to a remote LiteLLM instance is outside this contract.
Using a remote service would require a reviewed deployment egress and data
policy and a separately qualified image. Both rehearsals use synthetic local
model endpoints.

Registry admits at most one model call at a time and 1–60 calls per minute
per instance, charging the worst-case 2048 input and 128 output tokens per
admission. The model deadline is two seconds and the owner read deadline is
six. There are no retries or automatic model fallbacks. Model health requires
`platform.health.read`: `configured` means admitted by local configuration;
the last observation describes an attempted request and can be absent, failed
or stale. It does not expose endpoints, model IDs, bearer values or questions.
`/health/live` proves process liveness only. On timeout, outage or budget
exhaustion, exact queries and classic owner search remain available.

To roll back, render and mount `off`, or remove
`ERP4US_WORKSPACE_INTENT_CONFIG`, and recreate Registry. No data migration is
required. The default AI-off alpha continues to install independently of
Registry, model configuration and model availability.

## Reproduce the isolated fixture

With Docker/Compose, Bash, Python 3, OpenSSL and an empty disposable Compose
project:

```sh
bash tests/integration/alpha_model_fixture.sh
bash tests/integration/alpha_model_fixture.sh --source
```

Use the assigned `COMPOSE_PROJECT_NAME` and `TMPDIR`. The harness verifies the
pinned owner fixture hashes, pulls images with an empty Docker client
config, seeds disposable volumes, and shares the networkless fixture
namespace with Registry. It publishes no ports and tears down the project
with `docker compose down --volumes`. It tests routes absent, deterministic
fallback, scoped read-only intent against HTTP owner fixtures, access denial
without owner/model calls, model success, timeout, unavailability, per-request
opt-out, quota and redacted health. Registry runs from the real image; the
identity, owners and OpenAI-compatible endpoint are synthetic. This provides
no live store, Keycloak login, browser ingress, business durability, document
extraction or semantic index evidence.

`--source` instead builds Registry from the exact Backend #315 merge with
the owner's Dockerfile. It checks AI-off before and after the opt-in,
DNS-name rejection before model HTTP, authorized TLS classification,
redirect and missing-usage denial, request opt-out, scope and grant denial,
and redacted health and logs. Builds and pulls acquire public inputs before
runtime; the shared fixture namespace has only loopback, with no public
ports, external DNS or model egress. This lane is source-build evidence.

See the [#86 exact-image preflight](alpha-preflight-86.md) for Registry
intake evidence and the remaining product blockers.

[pilot]: https://github.com/erp4us-org/erp4us/blob/21b1b57d5a4d6fa2bff66930161309b688ffc884/docs/development/workspace-intent-pilot.md
[https-pilot]: https://github.com/erp4us-org/erp4us/blob/9f5b2d998fab0195d781b595b658fe0c8d885f8e/docs/development/workspace-intent-pilot.md#trusted-https-opt-in-314
[runtime]: https://github.com/erp4us-org/erp4us/blob/21b1b57d5a4d6fa2bff66930161309b688ffc884/docs/development/registry-runtime-candidate.md
