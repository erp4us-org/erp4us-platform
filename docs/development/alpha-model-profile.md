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

### Existing operator-managed LiteLLM

The reviewed Registry adapter uses exactly one operator-selected IPv4
loopback socket and `POST /v1/chat/completions`. Only a LiteLLM listener in the
**same Registry namespace** with upstream forwarding prohibited fits this
contract. For that setup the operator supplies the socket and the LiteLLM
model alias in `generation`, configures bearer validation on the listener
if needed, and verifies the reviewed input maximum (including templates)
and the 128-token completion ceiling. Configure the listener to disable prompt
logging, persistence, forwarding and provider fallbacks, and enforce no
upstream egress at the network boundary. A DNS name, bridge hostname, HTTPS
URL or loopback relay to a remote LiteLLM instance is outside this contract.
Remote use of the existing service needs a reviewed owner transport with TLS,
destination and data policy, and a new exact-image qualification. The rehearsal
never accesses that service.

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
```

Use the assigned `COMPOSE_PROJECT_NAME` and `TMPDIR`. The harness verifies the
pinned owner fixture digests, pulls the images with an empty Docker client
config, seeds disposable volumes, and shares the networkless fixture
namespace with Registry. It publishes no ports and tears down the project
with `docker compose down --volumes`. It tests routes absent, deterministic
fallback, scoped read-only intent against HTTP owner fixtures, access denial
without owner/model calls, model success, timeout, unavailability, per-request
opt-out, quota and redacted health. Registry runs from the real image; the
identity, owners and OpenAI-compatible endpoint are synthetic. This provides
no live store, Keycloak login, browser ingress, business durability, document
extraction or semantic index evidence.

See the [#86 exact-image preflight](alpha-preflight-86.md) for Registry
intake evidence and the remaining product blockers.

[pilot]: https://github.com/erp4us-org/erp4us/blob/21b1b57d5a4d6fa2bff66930161309b688ffc884/docs/development/workspace-intent-pilot.md
[runtime]: https://github.com/erp4us-org/erp4us/blob/21b1b57d5a4d6fa2bff66930161309b688ffc884/docs/development/registry-runtime-candidate.md
