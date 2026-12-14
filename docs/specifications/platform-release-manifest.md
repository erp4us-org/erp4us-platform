# Platform release manifest (proposed)

An operator needs to select one compatible release, not resolve independent service tags. This is the proposed metadata boundary for the deployment lifecycle ([#142](https://github.com/erp4us-org/erp4us/issues/142), [PLT-002](../requirements/catalog/PLT.yaml)). Review the release trust and publishing policy separately in [#143](https://github.com/erp4us-org/erp4us/issues/143) and [#144](https://github.com/erp4us-org/erp4us/issues/144). This format does not authorize publishing, installing or running code.

The manifest is a UTF-8 JSON object, at most 1 MiB. All fields are required; unknown fields are rejected by this v1 reader. An incompatible format needs an explicit new schema version with a compatible reader, not silent reinterpretation.

| Field | Meaning |
|---|---|
| `schema_version` | Integer `1`. Format version, independent of the platform version. |
| `platform_version` | Exact SemVer release identifier, without build metadata. Stable requires a normal version; preview and nightly require a pre-release version. |
| `channel` | `nightly` (tested development), `preview` (test installations), or `stable` (approved production). Channel selection and acceptance are separate from discovery. |
| `git_commit`, `created_at` | Full 40-digit lowercase hexadecimal commit ID and UTC RFC 3339 creation instant. |
| `images` | Nonempty list with unique `service`, SemVer `service_version`, lowercase fully qualified `repository` (registry hostname or IPv4, optional port, no tags or digest in the path) and a `sha256:` digest with 64 lowercase hexadecimal digits. The runtime reference is `repository@digest`. |
| `database_schemas`, `protocol_versions` | Nonempty lists of `component` and exact SemVer `version`; names must be unique within each list. Versions describe independent owner contracts. |
| `demo_dataset_version` | Exact SemVer for the compatible seed bundle, or `null` when the release supplies none. |
| `min_erpctl_version`, `compatible_architectures` | Minimum SemVer client version and a nonempty list of unique architectures (`amd64`, `arm64`). The publisher needs to prove component coverage for the declared architectures. |
| `upgrade_paths` | A list of explicitly rehearsed direct sources (`from`, exact older SemVer without build metadata) and `migration` (`none`, `backup_required`, `offline_backup_required`). Empty means no declared upgrade. An already selected identical platform version is not an upgrade. No downgrade or implicit transitive path is authorized. |
| `release_notes` | Nonblank public release notes. Do not include secrets, private endpoints or operator configuration. |

Service and component identifiers consist of lowercase ASCII letters and digits, with hyphens between nonempty segments. Repository paths permit dots, hyphens or underscores between lowercase alphanumeric segments. Review metadata alongside the actual CI inventory: a well-formed manifest alone does not prove that the image set is complete, the registry is trusted, the images are available, or a migration actually ran.

## Validate locally

```sh
cargo build --locked -p erpctl
target/debug/erpctl version
target/debug/erpctl release validate crates/erpctl/tests/fixtures/nightly.json \
  --channel nightly --from 0.1.0 --output json
```

The example is synthetic and cannot be deployed. `--sha256 <hex>` compares the raw file bytes with a digest obtained through a separately trusted channel. A digest served beside an untrusted file cannot authenticate it.

To check a detached Ed25519 signature, pass `--signature <file> --public-key <hex>`. The public key is the 32-byte raw, independently provisioned pin represented in lowercase hex. The signature is exactly 64 raw bytes and signs the ASCII domain `erp4us-release-manifest-v1` followed by a NUL and the 32 raw SHA-256 bytes of the exact JSON file. This command checks a signature without evaluating the [release trust policy](../rfc/platform-release-trust.md). JSON distinguishes `digest_checked` and `signature_checked`; either can be false.

Successful JSON goes to stdout; execution errors go to stderr with `code` and `message`. Exit codes: `0` success, `1` internal/output failure, `2` argument usage error (standard CLI diagnostics), `3` input I/O, `4` digest or signature mismatch, `5` incompatible release, `6` invalid manifest, digest or signature input. Commands are read-only and non-interactive.

## Schema 2: authenticated pull-only alpha bundle

[Platform #70](https://github.com/erp4us-org/erp4us-platform/issues/70) uses
manifest schema `2` for `nightly` `0.1.0-alpha.N`, where `N` is a positive
decimal unsigned 64-bit integer without leading zeros. It retains all v1
fields, requires `compatible_architectures: ["amd64"]` and an empty
`upgrade_paths`, and adds the required `alpha_bundle` object below. Schema 1
cannot contain this object. Schema 2 does not authorize the existing
`erpctl` install or update provider.

| `alpha_bundle` field | Meaning |
|---|---|
| `schema_version` | `1` for the original fixture model, `2` for the restricted runtime model below. |
| `compose_sha256`, `inventory_sha256`, `erpctl_sha256` | Lowercase hex SHA-256 of the exact bytes of `compose.json`, `inventory.json`, and `erpctl` in the bundle directory. JSON files are each limited to 1 MiB; the binary must be nonempty and at most 128 MiB. |
| `minimum_free_bytes` | Positive integer; minimum free bytes the operator checks on the target store before pull. |
| `services` | List of `{service, image_role}` objects. Every Compose service has one unique binding to an `images[].service` role and every image role is used. Several services can intentionally reuse one role, e.g. an owner and its seed job. |

`inventory.json` has `schema_version: 1` and an `images` list with one record
per manifest image role. Each record requires `image_role`, a fully qualified
`source_repository` such as `github.com/erp4us-org/erp4us-platform`, a
40-digit lowercase hex `source_revision`, a nonempty ASCII `workflow` without
spaces, a positive integer `run_id` and `run_attempt`, and `evidence`.
Evidence is either `{"kind":"fixture","build_metadata_sha256":"…"}` or
`{"kind":"candidate","provenance_sha256":"…","sbom_sha256":"…","scan_sha256":"…"}`.
The digests are 64 lowercase hex characters. The inventory and manifest
jointly bind producer evidence claims to each image reference; the verifier
does not retrieve those documents or assert that CI ran, the scan passed, or
an image is available. Fixture evidence cannot qualify a product release.
Inventory schema `2` additionally binds the independently reviewed intake's
`review_sha256`, the exact digest reference `image` per role, and
`run_sha256` in each `candidate` evidence record. It rejects fixture evidence
and references that differ from the manifest, even if the image digest alone
matches. Source revisions remain per role. Bundle profile `2` requires
inventory schema `2` for candidate evidence; synthetic fixture records still
use inventory schema `1`.

`compose.json` is a strict, self-contained JSON subset of Compose. Top-level
keys are `services` and optional `volumes`. Services use `image` (the exact
manifest `repository@digest` for their role), `platform: "linux/amd64"`,
and optionally `command` (string array), `depends_on` (map to
`{condition: "service_started"}` or `{condition: "service_completed_successfully"}`),
`ports` (long form `host_ip`, numeric `target`, decimal string `published`),
and `volumes` (long form `{type: "volume", source, target}`). Every published
port explicitly binds to `127.0.0.1` or `::1`. Each mount names a declared
project-local volume with an empty definition (`{}`); mount targets are
absolute container paths. The default project network is implicit. Unknown
keys, duplicate object keys and Compose interpolation are rejected. There
are no host paths, includes, overlays, env files, externally managed volumes
or networks, or Compose build instructions. Static inputs needed by a
fixture are carried inside the digest-pinned images.

Bundle profile `2` adds:

- `entrypoint` as a string array; `restart` can only be `on-failure`.
- `environment` as a unique map of uppercase environment names to literal
  printable ASCII strings (no `$`) or `{secret, prefix?, suffix?}`. The
  signed slot name is resolved only from the operator's separate
  `{"secrets": {"SLOT": "<64 lowercase hex characters>"}}` JSON file. Signed
  prefixes and suffixes fix URI hosts and other surrounding syntax. Missing,
  extra, duplicate or unsafe input is rejected; there is no shell or process
  environment lookup.
- `healthcheck` with an exec-form `CMD` test array, `interval` and `timeout`
  in canonical whole seconds (`1s`–`300s`), and `retries` from 1 to 60.
  `service_healthy` needs an explicit target healthcheck. The dependency
  graph must be acyclic.
- `read_only`, `cap_drop: ["ALL"]`, `security_opt: ["no-new-privileges:true"]`
  and the UI scratch mount `tmpfs: ["/tmp:uid=101,gid=101,mode=0700"]`.
  Local volume mounts can declare `read_only` and `volume: {nocopy: true}`.
  The runtime model uses these for locally staged files, without importing
  host paths, drivers, daemon sockets or external storage declarations.

Image and script behavior, volume contents and the operator's Docker
configuration are outside the Compose model check. Treat them as trusted
inputs; the profile does not enforce an in-container egress policy.

`erpctl release verify-bundle` verifies the [existing signed statement and
operator pin](../rfc/platform-release-trust.md) before opening the bound
files. New error codes are `bundle_io` (3), `bundle_digest_mismatch` (4) and
`invalid_bundle` (6). It reports the authenticated manifest digest and
minimum free bytes, and can write a validated Compose snapshot to a new file.
For runtime secret slots, `--operator-config` requires `--compose-output`.
The resulting snapshot contains the resolved values; keep it private and use
quiet Compose validation. Use a private working directory and an independently trusted `erpctl`;
the bundled executable is hashed, never invoked by the verifier. See the
[rehearsal runbook](../development/pull-only-alpha.md#authenticated-fixture-rehearsal).

### Development override compatibility

For `erpctl update plan-component`, add `development_override` to the
candidate's signed `alpha_bundle` (bundle profile `2`):

```json
{
  "base_manifest_sha256": "<64 lowercase hex characters>",
  "image_role": "ui",
  "migration": "none"
}
```

The release signer declares that the exact digest in `images` for this role
was reviewed with the exact base manifest, retained image set, and runtime model,
and requires no data migration. Review must cover the selected component's
actual schema, protocol, dataset and dependency behavior with that mixed set.
Use inventory schema `2` with the bound review digest. Equal version lists
alone never authorize mixing images. The verifier rejects a missing declaration,
an unknown migration value, any migration requiring backup, changed schema,
protocol or dataset declarations, changed retained image or source identities,
and any Compose change other than the selected image reference. A change to a
service role, dependency edge, condition, configuration or volume requires a
separate reviewed rollout. Compatibility cannot be inferred across signed
baselines or applied to a different role or digest.

`release verify-bundle` refuses candidates bearing this declaration, so the
override cannot produce a curated Compose snapshot. This declaration is not
an `upgrade_paths` entry. See the [planning command](../development/erpctl.md#plan-a-selective-development-component-override)
for the JSON contract and stale-plan checks.

## Schema 3: development component build identity

Schema 3 retains the schema 1 development install model and signature/trust
policy and requires `min_erpctl_version` of at least `0.2.0`. Each image can
additionally supply `builds`, keyed by declared Linux
architecture (`amd64`, `arm64`). Omit the object when no producer evidence is
available. Each supplied entry contains:

| Field | Verified release statement binds |
|---|---|
| `manifest_digest` | `sha256:` digest of the selected platform's **image manifest**. The existing top-level image `digest` can instead refer to an OCI index. |
| `config_digest` | `sha256:` digest of the selected image's **configuration**, as reported locally by Docker for the container's image. |
| `source_revision` | Exact 40-character lowercase Git SHA from that component's build provenance. The release's top-level `git_commit` is not a fallback. |
| `built_at` | Optional UTC RFC 3339 build timestamp (at most 35 characters) when supplied by the producer. Omit or set to `null` otherwise; release creation, image retrieval and container startup times have different meanings. |

Use the image's existing `service_version` for its exact published component
version. The release signer must verify the version, platform manifest/config
pair and component source against the exact artifact and owner evidence before
signing. `erpctl` authenticates the binding through the existing signature
policy; it does not retrieve attestations or resolve image tags. Schemas 1 and
2 are unchanged. This format does not authorize or change a publisher.

## Rehearse signing offline

Run `python3 tests/integration/erpctl_signing.py --erpctl target/debug/erpctl` with OpenSSL 3 available. The rehearsal generates temporary Ed25519 keys, calls `scripts/sign-release-manifest.py` on a synthetic fixture, and verifies the detached signature with the real CLI. It also checks that a mismatched pin or channel leaves no output, an existing signature is preserved, and modified manifest bytes are rejected. The rehearsal separately exercises `release verify` with an OpenSSL-signed statement and an independently pinned test policy.

The helper takes a local test PEM key, an independently supplied hex public pin, a manifest, an expected channel and a new signature path. It validates one snapshot of the input, verifies the result before creating the destination, and does not print tool diagnostics or take private key material on the command line. Use a private, operator-controlled working directory and ephemeral test keys only. This is not a trusted signing service; it has no CI-provenance gate or publishing credentials.

## Publication and deployment boundaries

```mermaid
flowchart LR
  CI[Required CI and image builds] --> Signed[Signed release manifest and provenance]
  Signed --> Verify[Independent operator verification]
  Verify --> Plan[Compatibility and deployment planning]
  Plan --> Apply[Privileged provider with fixed rollout definitions]
```

Development install, update planning and candidate prefetch and apply require the [pinned trust policy and signed release statement](../rfc/platform-release-trust.md). Publishing must establish tested image digests, protected signing, approval and manifest completeness. Providers for additional profiles must enforce the same verification boundary and bind any release-owned rollout inputs to the plan before a privileged operation. These obligations apply to both demo and production; there is no unsigned demo shortcut.
