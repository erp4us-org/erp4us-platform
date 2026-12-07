# Local Diagnostics manufacturing restart adapter

The owner contract is
[`diagnostics-restart-preview-v1.yaml`](https://github.com/erp4us-org/erp4us/blob/ca5dd67427c47979666f21918966fcad0c78661d/contracts/openapi/diagnostics-restart-preview-v1.yaml)
at the merge of [erp4us#317](https://github.com/erp4us-org/erp4us/pull/317),
`ca5dd67427c47979666f21918966fcad0c78661d`. That revision of Diagnostics
still uses `UnavailableHost`. This Platform adapter implements the local host
side of its `snapshot` and `compare_and_restart` methods. Wiring those methods
to the socket remains an owner change. Keep the two Diagnostics POST routes
off public ingress and the owner fail-closed until that wiring is reviewed.

## Host registration

Use an operator-owned `erpctl init --profile demo` root on a trusted Linux
host. Use the resulting `deployment_id` as Diagnostics'
`ERP4US_RESTART_DEPLOYMENT_ID`. Under that private root, create a mode-0600
`restart-agent.json` with the exact operator-reviewed bindings:

```json
{
  "project": "erp4us-demo",
  "working_directory": "/srv/erp4us-demo",
  "docker_socket": "/var/run/docker.sock",
  "diagnostics_uid": 42001,
  "actor_id": "b2421522-eacf-4af5-b697-715ad1add95f"
}
```

`working_directory` is the Compose project's working directory as recorded
on its containers. `docker_socket` must be a local Unix socket. Use a single
non-one-off `manufacturing` container with a meaningful Docker health probe.
Use one root (and therefore one `operation.lock`) for the registered project.
Keep direct Compose and Engine access with trusted host operators. Every
operator action modifying this project must take an exclusive `flock` on
the **same** `operation.lock`, including manual recovery. Bypassing that lock
is outside the adapter's concurrency guarantee. Set up and change registration
with the agent stopped and no in-flight operations.

Run `erpctl --root <root> restart-agent serve --socket <absolute-path>` under
the host operator account. Use a supervisor-managed socket directory owned by
that account, with no group or world write access. Give the dedicated
Diagnostics OS user access through the socket's group (mode 0660; a setgid
directory can supply the group). The agent verifies that user's host-visible
UID via `SO_PEERCRED`; mismatched peers get no response. The client must
connect through the trusted directory and verify the host agent's peer UID.
Diagnostics needs only the adapter socket and must have no Docker access.
The host operator runs the trusted Docker CLI and controls its environment.
No application process or independent user may share the Diagnostics UID.
After a crash, the supervisor/operator may remove the stale socket entry once
the old listener is stopped. The listener never unlinks an existing entry.

The actor UUID is the one verified platform principal admitted by this
registration. Diagnostics still owns JWT verification, the exact
`platform.service.restart` grant and actor-bound preview validation. Forward
only the authenticated actor and the original owner-issued `Preview`. Do not
forward a browser-supplied actor or unchecked preview.

## Local protocol and recovery

Use one UTF-8 JSON request per socket connection, at most 1024 bytes. Half-close
the write side after sending; read the JSON response to EOF. These are local
messages, not HTTP requests.

| Request | Successful response |
| --- | --- |
| `{"operation":"snapshot","target":<Target>}` | Owner `Snapshot` (`revision`, `state`) |
| `{"operation":"execute","dispatch":{"actor_id":<UUID>,"preview":<Preview>,"confirm_restart":true}}` | Owner `Progress` with `restarted` / `restart_verified` |

`Target`, `Snapshot`, `Preview` and `Progress` use the pinned owner schema.
The agent processes requests serially. It compares revision, state and expiry
under the lifecycle lock. The revision covers the binding, agent instance,
local daemon socket and the Compose project inventory, including container
IDs, image IDs, Compose config hashes and Engine start/finish metadata. A
restart that returns to `running` invalidates an earlier preview. The fixed
Docker command targets only the full checked container ID. Success requires
the same container and image/config identity, a newer start timestamp and a
healthy running service. There are no caller-controlled Docker arguments,
Compose files or shell commands.

Use the preview UUID as the operation ID. Before dispatch the agent atomically
persists a receipt and recovery block in `restart-receipts-v1.json`. An
identical authorized retry returns the saved result for up to five minutes
from preview issuance, including after an agent restart. Agent restart
invalidates any snapshot with no recorded dispatch. Use a bounded client
deadline (the fixture uses 45 seconds); a timeout or disconnect following
confirmation is uncertain. Retry only the **same** confirmation to retrieve
its receipt; never issue a fresh preview to retry an uncertain restart.

On `recovery_required`, record the operation ID and reconcile on the host.
The agent blocks fresh previews and mutations. After restoring the original
container to a healthy state, run
`erpctl --root <root> restart-agent recover --operation-id <preview-id>`.
Recovery only verifies readiness and clears the block. The original receipt
continues to report uncertainty. If the original container cannot be
reconciled, retire the registration after investigating the host outcome.
The journal is private audit state; keep it with the root. At 512 accepted
dispatches it refuses new operations. Retire that demonstration registration
and provision a fresh deployment ID/root rather than deleting the journal.
Disabling the adapter consists of stopping the listener and disabling any
Diagnostics client configuration; retain the journal for reconciliation.

## Fixture

On a disposable Linux host with a local Docker socket and an unused
`COMPOSE_PROJECT_NAME`, run:

```sh
cargo build --locked -p erpctl
python3 tests/integration/erpctl_restart_agent.py --erpctl target/debug/erpctl
```

The fixture uses independent containers and synthetic persistent data. It
checks the exact operation, peer/actor/target denials, stale and locked
requests, duplicate dispatch, unhealthy restart, interruption during dispatch
and operator recovery. It
removes the fixture with `docker compose down --volumes`. It does not depend
on alpha images or exercise a live Diagnostics or ERP deployment.
