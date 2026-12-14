# Runtime observation for an isolated Compose project

Platform [#243](https://github.com/erp4us-org/erp4us-platform/issues/243) supplies
the host-side artifact for Backend [#613](https://github.com/erp4us-org/erp4us/issues/613)
and follow-up to [#122](https://github.com/erp4us-org/erp4us/issues/122).
The artifact covers container state, resource measurements and approved
service events. Application readiness, MongoDB and JetStream metadata, public
API authorization and browser rendering belong to their owners.

## Run and connect

Run the observer as the trusted operator of a dedicated disposable Linux
Compose engine. Use the same reviewed Compose files, enabled profiles and
project name as the running stack. Use a project name reserved for this
installation. A snapshot performs no lifecycle actions:

```sh
python3 scripts/observe-preview-runtime.py --project "$COMPOSE_PROJECT_NAME" \
  --compose-file compose.yaml --compose-file compose.delivery.yaml \
  --compose-env-file tests/quality/compose.env --snapshot
```

`--compose-file` and `--compose-profile` are repeatable. The observer asks
Compose for `config --no-env-resolution --services` with local inputs and
reads the service names once on startup. Restart it after changing the
configured service set or enabled profiles. Supply the Compose interpolation
inputs explicitly; `--compose-env-file` defaults to `/dev/null`. The observer
does not render a full Compose model to its output. Alternatively use
repeatable `--service` arguments, derived from the operator's reviewed model.
For example, the small `erpctl install` development stack uses
`--service master-data --service mongo`. Both switches opt in to v2.

For ongoing observation, select a dedicated operator-owned directory (no
symlink and no group/other write access), then use `--directory` in place of
`--snapshot`. The observer publishes `observation-v2.json` by atomic rename,
with mode `0444`. Prepare the directory with permissions that let the
Diagnostics reader traverse it; a dedicated reader group and mode `0750`
are sufficient when the reader's mapped GID matches. Export
`ERP4US_RUNTIME_OBSERVATION_DIR` with the directory's absolute path and add
[`compose.runtime-observer.yaml`](../../compose.runtime-observer.yaml) after
the normal Diagnostics overlay to mount it read-only at
`/run/erp4us/runtime-observation`. The mount creates no host directory, adds
no network endpoint and does not switch the pinned Diagnostics API to v2.

For a disposable fixture, for example:

```sh
export ERP4US_RUNTIME_OBSERVATION_DIR="$TMPDIR/runtime-observation"
install -d -m 0755 "$ERP4US_RUNTIME_OBSERVATION_DIR"
python3 scripts/observe-preview-runtime.py --project "$COMPOSE_PROJECT_NAME" \
  --service master-data --service manufacturing --service article-relay \
  --directory "$ERP4US_RUNTIME_OBSERVATION_DIR"
```

In the terminal or supervisor that launches Compose, set the same directory
and add the overlay to the Diagnostics service's reviewed file list.

Using `--directory` or `--snapshot` without a service selection retains the
old v1 behavior. The [legacy overlay](../../compose.diagnostics-observer.yaml)
still mounts `observation-v1.json` for the pinned API. During migration, use
separate directories and observer processes if consuming both versions. To
roll back v2, stop its collector and remove its overlay; no persistent
service state or v1 files need editing.

The observer queries the local Unix Docker endpoint only (Python 3, Docker
CLI/Compose and `curl` for exact Linux Engine counters). Prefer a dedicated
rootless daemon. Unix socket access is still authority over that daemon;
this is an operator process, not a way to delegate Docker control. It
lists by exact project label, intersects with the configured service names,
ignores Compose one-offs, and observes only the full IDs selected from that
list. Duplicate replica numbers or invalid ownership metadata make that
service unavailable. The daemon and operators able to assign Compose
labels are trusted. Never accept service lists, paths, Engine filters or
selectors from API clients. Give only the dedicated sanitized directory to
Diagnostics; UI, business services and API containers need no Engine socket,
source files, trust policy files, credentials or application storage mounts.

## v2 artifact contract

UTF-8 JSON, maximum 5 MiB. Validate the version and exact expected project
before accepting any data. Limit input bytes before decoding and reject
unknown versions and malformed values. Limits are 64 configured services and
128 selected instances per scan. Each poll starts after a five-second pause;
inventory and event reads have separate cycle deadlines (12 and 8 seconds
respectively), per-command time/output limits and at most eight parallel
service queries per phase. Transient failures are part of the contract.

| Field | Consumer interpretation |
|---|---|
| `state`, `observed_at_unix_ms`, `expires_at_unix_ms` | `fresh` means scoped discovery succeeded. Before presenting current values, require `observed_at <= now < expires_at` and a TTL of at most 30 seconds; a previously valid expired artifact is **stale**. Missing, invalid, wrong-project and explicitly `unavailable` observations provide no current inventory. On a scan failure the timestamps and `services` are null. A stopped/paused collector cannot mark its own last file stale. |
| `services[service]` | `absent` is a successfully scanned configured service with no eligible container. `present` has instance entries, ordered by Compose `replica`; individual reads may fail. `unavailable` denotes ambiguous selection. Unconfigured services are omitted. |
| Instance `state` | `created`, `running`, `paused`, `restarting`, `removing`, `exited`, `dead`, `unsupported` (unknown Engine state), or `unavailable` (could not inspect; only `replica` and `state` are present). Instance timestamps are UTC Unix milliseconds. `started_at_unix_ms` is the latest usable Engine start time; `uptime_ms` is measured only for a running instance. No readiness inference. |
| `configured_image`, `configured_image_tag`, `image_config_digest` | `configured_image` is the bounded Engine Config.Image reference, when syntactically valid; the explicit tag is configuration, not an observed application version. A `@sha256:` suffix is the configured artifact pin. `image_config_digest` is the immutable local image configuration identity, not an OCI manifest/index digest. Null means the field could not be established. |
| Measurements | `{ "state": "available", "value": 0 }` is measured zero. `unavailable`, `unsupported` and `exited` measurements have null values. CPU is percentage of one logical CPU and can exceed 100%; it uses two Engine samples. Memory is Linux cgroup working set (usage less inactive file cache) in bytes, plus the limit reported by Engine. `metrics_at_unix_ms` is the Engine sample time. Metrics for an exited container are not reported as zero. |
| Storage | `volume_mount_count` counts volume-type attachments, not unique volumes or bytes. `--writable-layer-size` enables an additional Docker `SizeRw` query in bytes (may cost daemon I/O); the default is `unsupported`. Named-volume usage is `unsupported`: the Engine offers no scoped byte-usage query here, and inspecting host paths, executing in an app container or using global `docker system df` would cross the boundary. Owner storage measurements can complement this, e.g. [Backend #391](https://github.com/erp4us-org/erp4us/issues/391). |
| `versions` | `not_configured`, `unavailable`, or `available` with independently timestamped `installed` and `candidate`; see below. Expire this metadata 30 seconds after its own observation time. |

Example (an artifact with one configured service, one retained event and no
registered release metadata):

```json
{
  "version": 2,
  "project": "erp4us-workspace-local",
  "state": "fresh",
  "observed_at_unix_ms": 1800000000000,
  "expires_at_unix_ms": 1800000030000,
  "services": {
    "worker": {
      "state": "present",
      "instances": [{
        "replica": 1,
        "state": "running",
        "observed_at_unix_ms": 1800000000100,
        "started_at_unix_ms": 1799999940100,
        "uptime_ms": 60000,
        "restart_count": {"state": "available", "value": 0},
        "configured_image": "example.invalid/worker:0.1.0",
        "configured_image_tag": "0.1.0",
        "image_config_digest": "sha256:0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef",
        "metrics_at_unix_ms": 1800000001100,
        "cpu_percent": {"state": "available", "value": 0.0},
        "memory_bytes": {"state": "available", "value": 10485760},
        "memory_limit_bytes": {"state": "available", "value": 268435456},
        "writable_layer_bytes": {"state": "unsupported", "value": null},
        "volume_mount_count": 1,
        "volume_used_bytes": {"state": "unsupported", "value": null}
      }]
    }
  },
  "logs": {
    "worker": {
      "state": "available",
      "gap": "observer_started",
      "started_at_unix_ms": 1799999994000,
      "through_unix_ms": 1800000000000,
      "window": {
        "generation": "75f37f4ab1414233ae0f545ba29787bd",
        "first": 0,
        "records": [{
          "observed_at_unix_ms": 1799999998000,
          "service": "worker",
          "replica": 1,
          "severity": "info",
          "code": "job_ready",
          "correlation_id": "4e80d550-66c3-46cf-a3af-befa04b7dc40"
        }]
      }
    }
  },
  "versions": {"state": "not_configured"}
}
```

### Structured events and gaps

The v2 reader supports configured services with explicit producer contracts.
It recognizes the four existing Manufacturing/Article Relay v1 codes when
those services are configured. For other codes, pass a reviewed
`--event-catalog FILE` of up to 64 KiB with up to 64 codes per declared
service. Severity is supplied by the catalog (`debug`, `info`, `warning`,
`error`), and Engine supplies the timestamp and container attribution.

```json
{"version":1,"services":{"worker":{"job_ready":{"severity":"info","correlation":true}}}}
```

On stdout/stderr the enrolled producer emits exactly
`erp4us-diagnostic-v2 job_ready` or `erp4us-diagnostic-v2 job_ready 4e80d550-66c3-46cf-a3af-befa04b7dc40`.
Enable `correlation` only for an owner-generated opaque UUIDv4 expressly
approved for diagnostics. Never use session IDs, secrets, tenant/user or
business IDs as correlation metadata. Unknown codes, unapproved correlations,
free text, extra fields and oversized lines are discarded. The feed is
operational evidence from the enrolled service, not an authenticated audit log.

Each configured service has its own generation. `unsupported` means no
approved event policy; `absent` means no selected instance; `pending`
means the generation has an initial watermark and has not read an interval;
`available` is a bounded sanitized window; `unavailable` exposes no window.
New observers start at the current watermark without replaying older raw logs.
Read failures/overflow, ambiguous inventory, replacements (including scale
changes), clock jumps and long pauses indicate gaps (`read_failed`,
`inventory_unavailable`, `source_changed`, `poll_gap`); initial coverage is
marked `observer_started`. A new generation cannot continue an old cursor.
`first` counts evicted records in the current generation. Retain at most
24 hours and 4 MiB of serialized event records across all services, with
independent service budgets. A successful poll covers the range Docker
returned for that interval; log driver truncation/rotation while the observer
was away cannot be ruled out. A snapshot seeds watermarks only. It does not
replay logs or prove that no event occurred.

Backend should apply separate platform runtime and logs grants, enforce an
expected project, bound public pages and invalidate cursors on generation
change or retained-start advancement past the cursor. Reject arbitrary target
selectors and do not echo raw artifact errors. The v1 endpoint contract remains
the [Backend preview specification](https://github.com/erp4us-org/erp4us/blob/main/contracts/openapi/diagnostics-runtime-preview-v1.yaml).

### Recorded and candidate versions

For the registered `erpctl install` development project, `--erpctl-root PATH`
uses the local `erpctl runtime-versions` command (optionally provide a trusted
executable with `--erpctl PATH`). It verifies that the project belongs to the
development root and that the committed version record is usable. Other
install profiles, source workspaces and interrupted installs have no
registered identity from this adapter. This is recorded install metadata;
use the Engine observation separately to reason about the running images.

An operator can supply local metadata with
`--candidate MANIFEST SIGNATURE POLICY TRUST_SHA256`. `erpctl` evaluates it
with the deployment channel and the independently pinned release policy.
`candidate.state` is `not_configured`, `unavailable` (including failed
verification), or `verified` with `platform_version`, `manifest_sha256`, and
`relation`: `newer`, `same`, `older`, or `version_conflict` (same version,
different signed content). Both digests are 64 lowercase hex characters.
This determines metadata availability for the development target. It does not
prove image availability, select the latest release, establish a compatible
upgrade path, or authorize an update. No polling of a registry or update
execution is part of the observer.

```json
{
  "state": "available",
  "observed_at_unix_ms": 1800000002030,
  "installed": {
    "platform_version": "0.2.0-nightly.1",
    "manifest_sha256": "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"
  },
  "candidate": {
    "state": "verified",
    "platform_version": "0.2.0-nightly.2",
    "manifest_sha256": "abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789",
    "relation": "newer"
  }
}
```

### Opt-in v3: component build provenance

For [Platform #245](https://github.com/erp4us-org/erp4us-platform/issues/245),
add `--component-provenance` to the configured observer to select `version: 3`
(`observation-v3.json` in directory mode). This is the operator/consumer
handoff for component identity. It leaves the v2 file and wire shape
unchanged. Use a separate directory if you need both versions. Existing
Diagnostics v2 readers should continue consuming `observation-v2.json` until
the Backend owner adopts v3. Match entries by configured service name (the
owner catalog `id`) and replica number, checking project and freshness as in v2.

```sh
python3 scripts/observe-preview-runtime.py --project "$COMPOSE_PROJECT_NAME" \
  --service master-data --service mongo --erpctl-root "$ERP4US_DEPLOYMENT_ROOT" \
  --component-provenance --snapshot
```

In v3, `versions.installed` and a verified `versions.candidate` can include a
`components` map. These are signed/recorded release claims, with each role's
exact `version`, `image` digest reference and optional `build` containing
`manifest_digest`, `config_digest`, `source_revision` and `built_at`.
`components: null` denotes an old record or reader without component
evidence; `build: null` means no per-platform build was supplied. The
[manifest schema](../specifications/platform-release-manifest.md#schema-3-development-component-build-identity)
does not reuse the product Git SHA or release timestamp as build evidence.
Existing installations can acquire component records on a successful
install retry using the same signed manifest or on a verified update.
Use erpctl 0.2.0 or later for lifecycle operations on these updated records:
the 0.1.0 strict reader does not recognize the provenance field.

Verified candidates also expose `compatibility: "compatible" | "unknown"`.
`compatible` means the same signed release, or a supported development
upgrade from the committed baseline with a declared direct, migration-free
path, retained Mongo image, and equal database/schema, protocol and dataset
contracts. It is not approval to apply or proof that the runtime is healthy
or the image reachable. `relation: "newer"` alone is a version comparison;
a failed/absent verification or missing baseline evidence does not establish
availability. Alpha bundle records and source-only projects are not legacy
`erpctl install` records and this adapter supplies no installed provenance for
them. The signed alpha component planner retains its own compatibility checks.

In a v3 replica, `image_config_digest` remains the immutable local config
identity. `image_manifest_digest` is the observed platform manifest descriptor
when Engine exposes it, or `null`. On stores without a descriptor, it can also
be established when the configured pin and signed platform manifest match and
the daemon associates that manifest with the observed config. In particular,
neither an OCI index pin nor a matching tag alone can establish the selected
manifest. Only when **both** digests match the signed installed component does
`component_build` have `state: "verified"` with `version`, `source_revision`
and `built_at` (which can be null). Otherwise it has `state: "unknown"`.
Stopped/replaced replicas and stale observations retain the same runtime and
freshness semantics as v2. Labels and SDK/REST/NATS metadata are not guessed
from an image name; those service details remain with their SDK/Backend owners.

## Focused proof

```sh
python3 -B -m unittest discover -s tests/integration -p test_preview_observer.py
# With COMPOSE_PROJECT_NAME reserved for this proof on an isolated local daemon:
docker pull --platform linux/amd64 \
  docker.io/library/busybox@sha256:66a6306db78bf2dbf3487f293aa8d6990d8e506fdffab9cc43fe422becf886e4
python3 -B tests/integration/runtime_observer_v2.py
```

The fixture uses the existing digest-pinned BusyBox, verifies the read-only
mount with an unprivileged reader, and tears down its Compose project and
volumes. `--skip-bind-reader` is available for restricted disposable daemons
that allow named volumes and prohibit host bind mounts.
