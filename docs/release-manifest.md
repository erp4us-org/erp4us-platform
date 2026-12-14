# Release manifest, trust policy and signed statement

`erpctl` reads three JSON inputs for every operation that accepts release
artifacts (`release verify`, `release verify-bundle`, `install`, `update *`,
`reset *`, `alpha *`, `runtime-versions ... candidate`). Unknown fields are
rejected everywhere; an incompatible change needs a new schema version.

## Manifest (`release.json`)

UTF-8 JSON object, at most 1 MiB. All fields are required.

| Field | Meaning |
|---|---|
| `schema_version` | `1` (development install), `2` (pull-only alpha bundle) or `3` (schema 1 plus build identity). |
| `platform_version` | Exact SemVer without build metadata. `stable` needs a normal version; `preview`/`nightly` need a pre-release. |
| `channel` | `nightly`, `preview` or `stable`. |
| `git_commit`, `created_at` | 40-digit lowercase hex commit; UTC RFC 3339 instant. |
| `images` | Nonempty list of `{service, service_version, repository, digest}`. `repository` is lowercase and fully qualified without tag/digest; `digest` is `sha256:` + 64 hex. Runtime reference is `repository@digest`. |
| `database_schemas`, `protocol_versions` | Nonempty lists of `{component, version}` (SemVer, unique names). |
| `demo_dataset_version` | SemVer of the compatible seed bundle, or `null`. |
| `min_erpctl_version` | Minimum client SemVer (schema 3: at least `0.2.0`). |
| `compatible_architectures` | Unique subset of `amd64`, `arm64`. |
| `upgrade_paths` | List of `{from, migration}`; `migration` is `none`, `backup_required` or `offline_backup_required`. Empty means no upgrade; no downgrade or transitive path is implied. |
| `release_notes` | Nonblank public text; no secrets or private endpoints. |

Service/component identifiers are lowercase alphanumerics with single
hyphens. A well-formed manifest does not prove the image set is complete or
available.

### Schema 2: pull-only alpha bundle

For `nightly` `0.1.0-alpha.N`; requires `compatible_architectures: ["amd64"]`,
empty `upgrade_paths`, and an `alpha_bundle` object:

| `alpha_bundle` field | Meaning |
|---|---|
| `schema_version` | `1` fixture model, `2` restricted runtime model. |
| `compose_sha256`, `inventory_sha256`, `erpctl_sha256` | SHA-256 of `compose.json`, `inventory.json` and `erpctl` in the bundle directory (JSON ≤ 1 MiB, binary ≤ 128 MiB). |
| `minimum_free_bytes` | Free space the operator must have on the Docker store before pulling. |
| `services` | `{service, image_role}` bindings; every Compose service maps to exactly one image role and every role is used. |
| `development_override` | Optional `{base_manifest_sha256, image_role, migration: "none"}`; only accepted by `update plan-component`, refused by `release verify-bundle`. |

`inventory.json` (schema 1 or 2) has one record per image role with
`image_role`, `source_repository`, `source_revision`, `workflow`, `run_id`,
`run_attempt` and `evidence` (`fixture` with `build_metadata_sha256`, or
`candidate` with `provenance_sha256`, `sbom_sha256`, `scan_sha256`). Schema 2
adds `review_sha256`, the exact `image` reference and `run_sha256`, and
rejects fixture evidence.

`compose.json` is a strict JSON subset of Compose: top-level `services` and
optional `volumes`. Services may use `image` (the exact manifest reference),
`platform: "linux/amd64"`, `command`, `depends_on`
(`service_started`/`service_completed_successfully`/`service_healthy`),
`ports` (long form, host IP `127.0.0.1` or `::1` only) and named project-local
`volumes`. Bundle profile 2 also allows `entrypoint`, `restart: on-failure`,
`healthcheck` (exec `CMD`, 1–300 s, 1–60 retries), `read_only`,
`cap_drop: ["ALL"]`, `security_opt: ["no-new-privileges:true"]`, the UI
`tmpfs` and `environment`. Environment values are literals (no `$`) or
`{secret, prefix?, suffix?}` slots resolved only from the operator file
`{"secrets": {"SLOT": "<64 hex>"}}` passed with `--operator-config`. No host
paths, overlays, env files, build sections, external volumes or networks.

### Schema 3: build identity

Each image may add `builds`, keyed by architecture, with `manifest_digest`
(platform image manifest), `config_digest` (as reported by Docker),
`source_revision` (40 hex) and optional `built_at`.

## Trust policy

UTF-8 JSON, at most 64 KiB. Its exact-byte SHA-256 is passed as
`--trust-sha256` and must come from trusted operator configuration, never
from the download being verified.

```json
{
  "schema_version": 1,
  "valid_from": "2026-12-01T00:00:00Z",
  "expires_at": "2027-03-01T00:00:00Z",
  "signers": [{"id": "nightly-publisher", "public_key": "<64 lowercase hex>", "channel": "nightly",
    "workflow": "https://github.com/erp4us-org/erp4us/.github/workflows/publish.yml@refs/heads/main",
    "revoked": false}]
}
```

The local clock must satisfy `valid_from <= now < expires_at`. A key is bound
to exactly one channel and workflow; there are no wildcards.

## Signed release statement (`--signature`)

UTF-8 JSON, at most 8 KiB, with exactly `schema_version` (`1`), `signer`,
`workflow`, `channel`, `manifest_sha256` (64 hex) and `signature` (64-byte
Ed25519 signature as 128 hex). The signed message is:

```text
"erp4us-release-authority-v1" NUL signer NUL workflow NUL channel NUL <32 raw bytes of manifest_sha256>
```

`erpctl` authenticates the policy, checks signer/workflow/channel, verifies the
signature and the manifest digest, and only then parses the manifest, whose
channel must match too.

`release validate --signature FILE --public-key HEX` checks the older raw
format (64 raw bytes over `"erp4us-release-manifest-v1" NUL <32 raw SHA-256
bytes>`). It cannot authorize install or update.

## Rotation and revocation

Distribute a new policy and its pin as one configuration change. For planned
rotation, publish an overlap policy listing old and new keys, switch the
workflow's signer, then revoke or remove the old key in a fresh policy. On
compromise, ship a policy with the key revoked and replace the old pin. The
verifier is offline: an old pin keeps working until its policy expires, so
keep expiry short and never revert to an old pin to work around a denial.

Exit codes are listed in [operations.md](operations.md#erpctl).
