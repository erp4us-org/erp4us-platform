# Assemble a development candidate from producer receipts

[Platform #185](https://github.com/erp4us-org/erp4us-platform/issues/185)
reuses the existing `domain-alpha-private` clean-install profile for
`0.1.0-alpha.N`: the AI-off owner services, the base synthetic seed jobs,
Linux amd64, and one private IPv4 loopback HTTPS edge on port 443. The
[frozen Alpha.3 profile](alpha3-candidate-167.md) keeps its own pins, scoped
realm and seed/BOM steps. There is no component override, upgrade or
rollback declaration.

## Stage verified inputs

Use a private working directory under `$TMPDIR`. On the review workstation,
select the exact successful, protected producer attempts and independently
verify artifact IDs and SHA-256 digests using the existing
[Backend procedure](https://github.com/erp4us-org/erp4us/blob/main/docs/development/promotion-301/README.md)
and [Workspace procedure](https://github.com/erp4us-org/erp4us-ui/blob/main/docs/workspace-runtime-promotion.md).
Stage these three unmodified ZIPs:

- Backend publication (`backend-promotion.json`);
- Backend qualification (`handoff.json`, raw qualification, retained producer evidence and Trivy reports);
- Workspace publication (`publication.json`, preflight, review, provenance, SBOM and scan).

Use the separately obtained pins in the review. The planner is offline:
dates and IDs are claims from those verified archives; it cannot re-query
GitHub, discover superseded runs or establish that a scan still covers new
advisories. Recheck applicable freshness and tested scope before approval.
The [existing registry evidence collector](../../scripts/restricted-alpha-evidence.py)
has a `registry_pair` helper for obtaining raw manifest/config documents from
the exact published reference. Put each raw document in the evidence directory
under its SHA-256 filename, with no `sha256:` prefix. Use the same layout for
all eleven image pairs and the hash-named source and qualification documents
below. Put the exact Mongo and NATS scanner outputs at `mongo.json` and
`nats.json`; stage Backend runtime configuration under `static/` using
the owner repository paths in [`STATIC_INPUTS`](../../scripts/alpha_product.py).

The planner derives the image set from publication/readback and checks the
original Backend build receipts, direct config linkage, platform, attestation
subjects and scans. Workspace's standard compatibility Backend commit must
match the selected Backend commit. This source compatibility check does not
establish a joint rehearsal of the exact published image set. Reuse an
unchanged digest when its qualification still applies; no new build is needed
to render another release. Schema 1 is supported. The draft schema 2 from
[Backend #498](https://github.com/erp4us-org/erp4us/pull/498) has a fixture
that preserves the original build/run/tag and the separate selected source
and tested manifest; the CLI rejects it until that producer contract lands
and is reviewed.

## Review input JSON

| Field | Value |
|---|---|
| `schema_version`, `decision`, `candidate_sha256` | `1`, `"review-only"`, and `null` for the first rendering. |
| `receipts` | Object with `backend`, `qualification` and `workspace`: independently verified raw ZIP SHA-256 pins. |
| `backend_revision`, `ui_revision`, `sdk_revision`, `backend_lock_sha256` | Exact owner and SDK commits; raw `Cargo.lock` SHA-256 from the selected Backend. |
| `release` | `platform_version`, Platform `git_commit`, UTC `created_at`, public `release_notes`, `min_erpctl_version`, `demo_dataset_version`, `database_schemas`, `protocol_versions`, and `published_service_versions` keyed by the seven Backend roles, `preview-identity` and `workspace-ui`. Use the source-inspected owner metadata shape from the [existing collector](restricted-development-alpha.md#plan-sign-and-rehearse); review versions at the chosen owner commits. |
| `compose_sha256`, `static_inputs` | Raw hash of [`restricted-compose.json`](../../infrastructure/alpha/restricted-compose.json) and the map of exact Backend runtime file path → SHA-256 for `STATIC_INPUTS`. |
| `migration`, `migrations_sha256`, `seed_sha256` | `"clean-install-only"`; raw hash of the reviewed owner migration/bootstrap record; raw hash of the owner seed scenario JSON (`version: N` must match `demo_dataset_version: "N.0.0"`). Stage both documents. The runtime starts only the commands in the reviewed Compose model. |
| `identity` | `manifest` and `config` are `sha256:` digests. `backend_pin_sha256`, `scan_sha256`, `sbom_sha256`, `verified_provenance_sha256` pin the Backend image selection and existing identity qualification documents. Carry the matching, still-applicable [identity evidence](product-intake-94.md) or refresh it using the existing qualification workflow. |
| `reviewed_at`, `stores` | UTC review instant; one `mongo` and one `nats` object, each with `image`, `config_digest`, owner `service_version`, normalized `scan_sha256`, UTC `expires_at`, and `remediation` issue URL. Use the [existing store risk shape and scope](restricted-development-alpha.md#store-risk-review). |
| `access` | `origins` (`workspace` and `identity`: distinct canonical HTTPS DNS origins), `private_access` (actual authenticated path), `stop_owner` (named operator), UTC `expires_at`, and `store_reachability` per store (`scan_sha256`, `disposition: "accept-restricted-reachability"`, and the reviewed `reachability` text). Address pre-authentication peer access, monitor bind and broker ACLs. The signed bundle expires at the access deadline, no later than either store deadline and at most seven days from `reviewed_at`. |
| `signing_policy_sha256` | Independently obtained pin of the already approved nightly [trust policy](../rfc/platform-release-trust.md). Stage the exact public policy JSON under that digest. The policy pin supplied to the installer still comes from trusted operator configuration. |

SHA-256 pins are lowercase hex without a prefix except the OCI
`sha256:` digests and complete `repository@sha256:…` references. Use
RFC 3339 UTC timestamps. Keep access details out of public release notes.

## Render, review and hand off

```bash
planner=(python3 -B scripts/plan-alpha-candidate.py --development-candidate
  --backend-receipt "$BACKEND_PUBLICATION_ZIP" --backend-qualification "$BACKEND_QUALIFICATION_ZIP"
  --workspace-receipt "$WORKSPACE_PUBLICATION_ZIP" --evidence-dir "$EVIDENCE"
  --erpctl "$BUNDLE_ERPCTL" --verifier "$TRUSTED_ERPCTL" --minimum-free-bytes "$MINIMUM_BYTES")
time "${planner[@]}" --review "$REVIEW" --review-sha256 "$REVIEW_SHA256" --output-dir "$PROPOSAL"
sha256sum "$PROPOSAL/proposal.json"
```

`TRUSTED_ERPCTL` must be an absolute path. Fixed inputs yield identical
review packets while the evidence remains current. There is no `manifest.json`
in the proposal directory. Review the rendered model, evidence, actual
access and expiry, seed/migration limits and policy pin together. After
the existing private-scope review approves that exact proposal, use its
independently obtained digest and the approved review file's digest:

```bash
jq --arg sha "$APPROVED_PROPOSAL_SHA256" \
  '.decision = "approved-private" | .candidate_sha256 = $sha' "$REVIEW" > "$APPROVAL"
time "${planner[@]}" --review "$APPROVAL" --review-sha256 "$APPROVED_REVIEW_SHA256" --output-dir "$BUNDLE"
install -m 0755 "$BUNDLE_ERPCTL" "$BUNDLE/erpctl"
```

The unsigned manifest binds Compose, `erpctl` and the inventory. The
inventory binds the rehearsal and the approval record (JSON in the existing
`access-review.md` slot). The rehearsal records producer attribution and
the exact configuration and policy pins. Give the manifest to the separately
authorized signer for the existing detached release statement. Continue
with the [existing private installer](alpha2-operator.md) using
`--domain-alpha-private`, `--inputs "$EVIDENCE/static"` and the independently
configured trust policy. Verify with `--prepare-only` before any separately
authorized pull-only acceptance. Stop before expiry; follow the existing
private-project recovery procedure. No publication or exposure is authorized
by assembling a packet.

## Timing and operator work

On the native sandbox, with all fixture inputs staged, the offline CLI
measured 0.252 s for a synthetic proposal, 0.243 s for its repeat and 0.242 s
to finalize it (including `erpctl release validate`; excluding signing).
Verification of staged public schema 1 receipts
([Backend publication](https://github.com/erp4us-org/erp4us/actions/runs/48648688387/artifacts/16457760726),
[Backend qualification](https://github.com/erp4us-org/erp4us/actions/runs/48648688387/artifacts/16456915524),
[Workspace publication](https://github.com/erp4us-org/erp4us-ui/actions/runs/48715345116/artifacts/16490012296))
and their direct registry documents took 0.335–0.397 s in three local replays.
That check exercised receipt pairing only.

The planner removes hand-copying the owner image pairs, manually rewriting
the Compose image bindings and independently reconstructing a signable
manifest. Independent receipt and registry evidence collection can run in
parallel and reuse still-valid digest-bound documents. Carry the proposal
digest into the existing approval record rather than repeating an unchanged
topology review. Keep protected producer promotion, actual host/store-risk
review, independent policy pinning, authorized signing and exact-image
acceptance.

For the first separately authorized candidate, record merge → producer
start/receipt → evidence available → proposal → private approval/statement
→ verified installable bundle. Include queue and operator waits. On the
approved host, separately record cache state, verify, pull, configuration,
seed/start to ready and acceptance/recovery. The 30–45 minute coherent
candidate and 5–10 minute installation targets are unmeasured end to end.
