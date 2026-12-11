# Alpha.3 pull-only candidate intake

Refs [Platform #167](https://github.com/erp4us-org/erp4us-platform/issues/167) and
[Backend #387](https://github.com/erp4us-org/erp4us/issues/387).

**Clean install first.** The [coordination decision on #167](https://github.com/erp4us-org/erp4us-platform/issues/167#issuecomment-7596234594)
sets first acceptance to clean installation and retained stop/start.
`0.1.0-alpha.3-rc.1` is an unsigned candidate identifier. The matching
owner publications are available; the restricted installation configuration
still needs review. The published baseline
and the newer shipment rehearsal have different runtime inputs:

| Input | Published Alpha.2 baseline | Alpha.3 shipment rehearsal |
|---|---|---|
| Platform | [`07d771f673fc7f6eccd2c2478db603074c4ac114`](https://github.com/erp4us-org/erp4us-platform/tree/07d771f673fc7f6eccd2c2478db603074c4ac114) | [#166 merge `9c89f03f63a854f054dc38392357edbc5e8dcf87`](https://github.com/erp4us-org/erp4us-platform/pull/166); [passing source rehearsal](https://github.com/erp4us-org/erp4us-platform/actions/runs/48592217937) at PR head `613e55bcc21ffec51aa3e95ce32878eb9af785af` |
| Backend | `ca5dd67427c47979666f21918966fcad0c78661d`, SDK `c50adda337a677e90b5cada1507b8fad12b88895`; [promotion](https://github.com/erp4us-org/erp4us/actions/runs/47866696370/attempts/1) | `15d8f1a6f2807fc3da84693fff93729c76da95ec`, SDK `b726c8774d8e596ab289e45ea41fd1f0a001bdbb`; [main CI](https://github.com/erp4us-org/erp4us/actions/runs/48567457349) |
| Workspace | `d5d37e950403055b2d63431635e326dffb65e537`, compatibility pinned to the published Backend; [promotion](https://github.com/erp4us-org/erp4us-ui/actions/runs/48054591270/attempts/1) | `4402f4703e3ef4d61cddd5aa49635e28ed3b5878`; tested against the shipment Backend in the Platform source lane |
| Preview Keycloak | `014ce2eae7cfba52aae415027e45597f6591be14`, `ghcr.io/erp4us-org/preview-keycloak@sha256:6516ee25d7eb95cc6eaf222eace815333314d8f52ddae74fcbcaf7d6d1cd9520` | Same image, with disposable scoped actor and browser execution realms |

Use the [Alpha.2 operator record](alpha2-operator.md) for the immutable
eleven-image baseline, exact configuration hashes, trust scope and
clean-install limits. Its Backend, Keycloak and store digests come from
the [publication index](../../infrastructure/alpha/product-intake-94.json)
and [store pins](../../infrastructure/alpha/restricted-development-alpha.json);
its Workspace replacement comes from the
[Workspace intake](../../infrastructure/alpha/workspace-intake-110.json).

The [source rehearsal](../../scripts/rehearsal/README.md#scoped-automation-receiving-production-and-dispatch-over-v1-with-real-oidc)
uses separate purchase, receipt, production and dispatch grants and the
receipt, production and dispatch opt-in profiles. It establishes an owner
shipment and Sales reconciliation with real OIDC, including restart and
replay. It does not supply published registry digests for those owner
images or establish a single-user public demo profile.

## Exact image intake (Platform #169 / #181)

The [review packet](../../infrastructure/alpha/alpha3-intake-169.json) binds
Backend `4112be9042d7c22f4c669965d150d5b07f636cfd`, its SDK and lockfile, seven
standard owner image pairs, the unchanged Keycloak pair, and the matching
published Workspace. Reuse the
[verified qualification, anonymous readback and sandbox pulls on #167](https://github.com/erp4us-org/erp4us-platform/issues/167#issuecomment-7600818195)
and the [operator's Backend pre-pull](https://github.com/erp4us-org/erp4us-platform/issues/167#issuecomment-7600935048).
Optional Registry/AI stays out. The base Compose, store review, Backend
bootstrap inputs, Demo principal and Automation source references are hashed.
The nine Mongo/NATS bootstrap files match the earlier inputs; stage the
**changed** `preview-identity.py` bytes from the selected Backend.

To review the inputs offline, stage the two public receipts and the hash-listed
files from the exact Backend revision under `source/`, preserving their
repository-relative paths. Include the lockfile, Keycloak pin and scoped
principal in addition to the two source file maps in the packet. Place the
direct Workspace manifest and config bytes in the evidence directory under
their SHA-256 filenames (without `sha256:`). The existing anonymous
`registry_pair` collector can fetch those two documents:

```bash
set -euo pipefail
EVIDENCE=$(mktemp -d "$TMPDIR/alpha3-intake.XXXXXXXX")
export EVIDENCE
gh api repos/erp4us-org/erp4us/actions/artifacts/16457760726/zip > "$EVIDENCE/backend.zip"
gh api repos/erp4us-org/erp4us-ui/actions/artifacts/16490012296/zip > "$EVIDENCE/ui-publication.zip"
PYTHONPATH=scripts python3 -B - <<'PY'
import json
import os
from pathlib import Path
import runpy
from urllib.request import urlopen

evidence = Path(os.environ["EVIDENCE"])
packet = json.loads(Path("infrastructure/alpha/alpha3-intake-169.json").read_bytes())
backend = packet["backend"]["revision"]
paths = [
    *packet["static_inputs"], *packet["automation_source_references"], "Cargo.lock",
    "infrastructure/preview-identity-image.json",
    "contracts/examples/identity/alpha3-scoped-demo-principal.json",
]
for path in paths:
    target = evidence / "source" / path
    target.parent.mkdir(parents=True, exist_ok=True)
    with urlopen(f"https://raw.githubusercontent.com/erp4us-org/erp4us/{backend}/{path}", timeout=30) as source:
        target.write_bytes(source.read())
pins = packet["published"]["workspace-ui"]
collector = runpy.run_path("scripts/restricted-alpha-evidence.py")
collector["registry_pair"](evidence, f"ghcr.io/erp4us-org/workspace-ui@{pins['manifest']}", pins["config"])
PY
python3 -B scripts/review-alpha-intake.py --alpha3 --evidence-dir "$EVIDENCE"
```

The offline verifier prints the checked base image bindings, including
Workspace and the separate edge's shared image binding. It verifies the
receipts, Workspace registry metadata and source files without scans, pulls,
containers or a signable manifest. The Automation CI overlays are source
references for review; they contain CI image tags and are not installer inputs.

For an unsigned private topology proposal, add two browser origins and a
proposed **host** loopback port. These are sample names and a sample port:

```bash
python3 -B scripts/review-alpha-intake.py --alpha3 --evidence-dir "$EVIDENCE" \
  --operator-plan https://workspace.test https://auth.test 18443
```

The report binds exact standard image/config pairs to each base service,
including the Mongo bootstrap jobs, the three owner seeds and the broker
provisioners/workers. `base_command` is quoted from the hashed base model;
`null` means use that image/model's default. `one_shot` comes from the
base completion dependencies and excludes those jobs from retained start.
The proposed edge, three-field public OIDC metadata and operator-side
subject binding are separate from the base services. The report
does not check whether a port is free or produce a Compose model. Store
identities come from the rehearsal review; its disposition does not carry
over. The image is selected for both Workspace and edge; the edge's route
configuration and the effective installation model still need to be reviewed.

## What is missing before signing

| Input | Exact next handoff |
|---|---|
| Acceptance scope — maintainer on #167 | Accept or revise the restricted proposal below. [Backend #477](https://github.com/erp4us-org/erp4us/pull/477) confirms receiving, production and dispatch proof capabilities are absent in the frozen binaries. Procurement's compiled receipt projection is opt-in and depends on unavailable Inventory facts. The proposed scope is owner reads and a non-binding Sales draft; a separate standard-actor path may show issuance only if the real seed, policy, workers and distinct grants are verified. No installed shipment proof, automatic clean-browser Demo login, filtered logs, upgrade or rollback can be credited. |
| Private ingress and Demo — Infra operator and Platform maintainer | Supply the two approved browser-visible HTTPS origins, unused host IPv4 loopback port, private access/forwarding and stop owner. Review the rendered edge and the [exact Demo principal and route/grant contract](https://github.com/erp4us-org/erp4us/blob/4112be9042d7c22f4c669965d150d5b07f636cfd/docs/development/alpha3-scoped-demo.md) bound to the scoped issuer. |
| Store disposition — Infra and the private-scope reviewer | The [Mongo and NATS rehearsal dispositions](restricted-development-alpha.md#store-risk-review) match the candidate pins and expire **2026-12-14 00:00 UTC**. Review actual peer reachability (including pre-authentication), bind/monitor access, broker ACLs, lack of host store/monitor publication, an expiry and named stop/remediation owner in the candidate's access decision. Stop before approved expiry and refresh the review/evidence as applicable before resume. |
| Exact model and signing — Platform and the approved private-scope signer | Render the proposal below, then prepare the unsigned manifest after approval of its exact digest. The approved signer uses the existing private trust policy. The [owner metadata](../../infrastructure/alpha/alpha3-owner-metadata.json) comes from `owner_inputs` in the [evidence collector](../../scripts/restricted-alpha-evidence.py) for the frozen Backend and Workspace and binds the inspected schema/API/event versions and source hashes. |

### Workspace receipt comparison

The published direct Linux amd64 manifest is
`sha256:8e68c9dc6962d3c4f8323eab2ad831d4233400f66e299f1a11ffd1a90a1e6d9b`;
its config is
`sha256:5550bde8ff4397277633e5cc0cab58efbd28183f28b2303ab462ba43985bf778`.
The reviewed UI CI and pinned compatibility are `48654562055/1` and
`48654562009/1`, with candidate `16460326980`, runtime `16458669089`
and scan `16460750826` (original archive hashes in the promotion inputs).

[Protected `main` promotion 48715345116 attempt 2](https://github.com/erp4us-org/erp4us-ui/actions/runs/48715345116/attempts/2)
published the matching image at workflow revision
`72c66448282dbb9a9744e405f6afb3970401d3c9`. The
[receipt ZIP 16490012296](https://github.com/erp4us-org/erp4us-ui/actions/runs/48715345116/artifacts/16490012296)
binds the publication JSON, preflight, reviewed promotion inputs, producer
identity and attestations to that image. The verifier checks the Trivy
rootfs DiffIDs against the direct config and applies the existing
fixed-version check. The Trivy `ImageID` belongs to the scan representation
and differs from the direct registry config digest.

#181 independently read the direct manifest/config from public GHCR and
pulled that exact digest anonymously on Docker (already present). The
exported nginx configuration matches the
[frozen nginx source](https://github.com/erp4us-org/erp4us-ui/blob/f4d96a54b381d2876a61596b48c191b614f020cd/runtime/nginx.conf)
byte-for-byte. The config confirms the unprivileged nginx runtime, port
8080 and health path; the nginx file supplies the static shell and
same-origin owner routing. In the edge role the same binary uses a
separate read-only config with TLS on 8443; the Workspace's broad owner
proxying does not implement the narrower Demo allowlist. This is image and
configuration compatibility evidence. The final edge bytes, scoped realm
and private runtime path remain untested.

### Standard flow and scoped Demo configuration

The restricted Demo proposal ends at the saved non-binding Sales draft.
Include scoped reads of records that the selected seed actually creates and
read-only Administration. Empty or unsupported downstream views are
acceptance gaps; no fabricated execution history or expanded Demo grants.

The standard base keeps the v1 seed jobs (`seed-preview-partners`,
Manufacturing `seed-preview`, Inventory `seed-preview`) and can target the
existing Sales confirmation → Inventory reservation/material plan →
Procurement proposal path with **separate standard actors** in the v1
organization. Issuance is conditional on the separately reviewed
[owner budget approval and issuance setup](../../scripts/rehearsal/README.md)
with an approved policy and distinct grants; the base model does not
mount that policy. Use [the owner CI scope](https://github.com/erp4us-org/erp4us/blob/4112be9042d7c22f4c669965d150d5b07f636cfd/docs/development/ci.md#ci-checks-and-build-caches)
as a source reference; repeat only the supported acceptance smoke on the
installed images. The base seeds use organization
`3e793fb5-75a7-45f6-8f66-45a58fcec674`, outside the Demo grant. A blank
Automation view against that base is not a successful data smoke.

| Boundary | Binding for the standard-image proposal |
|---|---|
| Pull-only Demo data | In a separate disposable Demo project, add a one-shot `master-data` image job using `seed-preview-catalog-v1` with `ERP4US_DISPOSABLE_CATALOG_SEED=1`, `ERP4US_NOVAMOTION_PROFILE=v2` and the [pinned v2 company fixture and bounded counts](https://github.com/erp4us-org/erp4us/blob/4112be9042d7c22f4c669965d150d5b07f636cfd/docs/development/novamotion-company-catalog.md). Use the same exact owner image and database role. A separate Automation actor with BOM-create and Article-read grants authors `NM2-AUT-00002/A` using two `NM2-AUT-00001` per piece through Manufacturing. Run `seed-preview-automation-product` as a separate one-shot on the exact Manufacturing image with its own DB role and Automation scope; the command depends on that existing BOM. Seal the dataset bytes/version, counts, order and input scopes in the reviewed model. This seeds Articles/partners and one priced product for Sales admission; it does not populate classification, confirm a v2 order or create historical execution records. Check a Demo draft for `NM2-AUT-CUSTOMER-002`: three pieces at EUR 1290 each, persisted as EUR 3870 total, replayable without confirmation or events that drive execution. |
| Standard broker | Keep `article-relay` → Article registration/heartbeat, `article-receipts` → durable `article-receipts`, `sales-relay` → `sales.event.order.confirmed.v1`, `inventory-worker` → `inventory-sales-v1`, `inventory-plan-relay` → `inventory.event.material-plan.netted.v1`, and `procurement-worker` → `procurement-material-plans-v1`. Use the hashed, [exact NATS subject and inbox ACLs](https://github.com/erp4us-org/erp4us/blob/4112be9042d7c22f4c669965d150d5b07f636cfd/infrastructure/compose/article-nats.conf) for those accounts and `platform_diagnostics`. Reserve provisioning credentials for setup, use project-local Mongo roles and NATS secrets, and keep the monitor on container loopback. Do not copy the Automation broker rewrite or its provisioners, completion/receipt/dispatch workers or subject additions into this topology. |
| Execution gap | Standard Inventory lacks the `preview-receiving-proof` receipt relay and `preview-execution-proof` production/dispatch roles; Manufacturing completion relay and Sales dispatch proof paths also require the latter capability. The contract's production release/completion, execution readiness/allocation and dispatch readbacks have capability prerequisites too. Leave the Procurement receipt projection disabled. The [Backend #477 matrix](https://github.com/erp4us-org/erp4us/blob/cb6211c8cd78a652f1dff1c67cf791745935adba/docs/development/alpha3-owner-execution.md) records the exact capability limits and owner follow-up if the maintainer selects the joined flow. |
| Subject and role switching | Bind the [hash-checked Demo principal](https://github.com/erp4us-org/erp4us/blob/4112be9042d7c22f4c669965d150d5b07f636cfd/contracts/examples/identity/alpha3-scoped-demo-principal.json) to verified subject/actor `80125f68-0e91-4486-ac10-511857d3b533` in `erp4us-alpha3-demo`, tenant `ddcae139-c1e8-47d2-8b48-349cb6f30ce5`, organization `feb9ba8d-4caa-458d-9f07-fa3aa38e2ea1`. Keep owner policy/JWKS read-only and bound to the exact private HTTPS issuer and `erp4us-master-data` audience. The pinned preparer's `prepare-scoped-demo` is a loopback reference; it does not provision this domain realm or separate operator accounts. Each role switch must sign out, end the issuer session, and sign in as a different synthetic account with its own subject and grants. Verify the change in `/v1/session` and reject grant carryover with owner requests. |
| Browser login | The selected [Workspace HTTPS path](https://github.com/erp4us-org/erp4us-ui/blob/f4d96a54b381d2876a61596b48c191b614f020cd/docs/workspace-https-runtime.md) supports interactive S256 authorization-code sign-in, callback and logout. Its three-field `/demo-oidc.json` cannot carry credentials or turn on loopback proof controls. Automatic first login in a clean browser as `demo` remains an explicit acceptance gap; an existing Keycloak SSO cookie or browser-test credential entry does not prove it. Do not add password grants, shared role credentials or public bootstrap secrets to work around it. |
| Workspace edge | Route the Workspace shell, callback, public OIDC metadata, `/v1/session` and the supported method/path subset of the [owner Demo matrix](https://github.com/erp4us-org/erp4us/blob/4112be9042d7c22f4c669965d150d5b07f636cfd/docs/development/alpha3-scoped-demo.md) via the selected Workspace nginx. In particular allow classification reads and `POST /v1/sales/orders` for the non-binding draft, with the owner enforcing the draft grant. Admin shell is `GET`/`HEAD` only; the only Admin APIs are `GET /v1/admin/application-health` and `GET /v1/admin/runtime`. Runtime may return `unavailable` without an observer. Deny other Admin paths and methods, logs, restart, observer lifecycle, secrets, Registry/AI, and other unmatched API paths. The edge has no authority to assign a role, and its denials do not replace direct owner-side tests with a valid Demo token. |
| Identity edge | Route only the selected realm's discovery, code/token, login actions, keys and logout plus required assets on the identity host. Verify TLS to Keycloak using the identity name. Deny management, administration and other realms. Use one read-only, scoped operator configuration with one private IPv4 loopback publication; no identity or Workspace bypass port. |

Use the v2 catalog defaults (120 Articles, 24 customers and 24 suppliers
across six companies) and the separate priced-product job above for the
Demo proposal. The v2 company fixture embedded at Backend `4112be9042d7c22f4c669965d150d5b07f636cfd`
(`services/master-data/src/novamotion-companies-v2.json`) hashes to
`4ecf77cf9ac74d04b5255eb7d0a087fdb0f2c8753586cf3f3f8be3fadf84a271`.
The Manufacturing rule (`services/manufacturing/src/priced_product_seed.rs`)
hashes to `81437eca0a32fc6c9e9ff2aa0ac6d518c67af0d1d522743c467b5d16a034aea3`.
These are source identities for review; there is no seed file to download
or execute on the host. Author the BOM through the private operator setup
path with its own verified grant, rather than adding a Demo edge mutation.

### Multi-company grant input for a corrected candidate

[Platform #193](https://github.com/erp4us-org/erp4us-platform/issues/193)
prepares an [explicit scope fixture](../../infrastructure/alpha/alpha3-multi-company-demo.json)
for a separately reviewed candidate. Using the pinned `source/` directory
staged above, render the proposed single Demo principal:

```bash
# Stage the catalog at its repository-relative path first. The renderer
# checks both owner inputs against the frozen hashes.
CATALOG=services/master-data/src/novamotion-companies-v2.json
mkdir -p "$EVIDENCE/source/$(dirname "$CATALOG")"
curl -fsS "https://raw.githubusercontent.com/erp4us-org/erp4us/4112be9042d7c22f4c669965d150d5b07f636cfd/$CATALOG" \
  -o "$EVIDENCE/source/$CATALOG"
python3 -B scripts/alpha3_demo_grants.py "$EVIDENCE/source" > "$EVIDENCE/multi-company-demo-principal.json"
```

The output preserves the verified Demo actor, the Automation grant and the
two platform reads. It adds the existing business read permissions in the
other five v2 companies under the same tenant. Sales draft creation stays
Automation-only; the separate BOM author is outside this principal. The v1
seed, unlisted organizations and other tenants are outside the grant.

The existing classified-catalog source lane reuses the owner v2 catalog
assertions and synthetic issuer for this exact principal, and calls the
Diagnostics owner directly with that bearer to check restart denials.
Real OIDC and Workspace navigation in the corrected installation still
need exact-candidate evidence.

Under #167, bind the resulting principal bytes to the verified Demo subject
in a new reviewed candidate after the qualified Keycloak digest is available
from [Backend #444](https://github.com/erp4us-org/erp4us/issues/444).
The frozen planner and runner still require the Automation-only principal's
hash; substituting this file into that bundle will fail verification. The
frozen edge also omits Inventory and Procurement API routes. The v2 seed
supplies Articles and partners across the six companies; Sales admission
has a priced product only in Automation. Nonempty downstream execution
views need records and the missing Inventory, Manufacturing and Sales
proof capabilities listed above. A grant cannot create those records or
turn on those owner capabilities.

## Executable Demo route and assembly fixture

```bash
WORK=$(mktemp -d "$TMPDIR/alpha3-demo.XXXXXXXX")
python3 -B scripts/assemble-alpha2-candidate.py --demo-route-fixture \
  --out "$WORK/packet"
sha256sum "$WORK"/packet/{compose.json,inventory.json,demo-oidc.json,edge.conf}
bash tests/integration/public_demo_fixture.sh
```

The unsigned packet reuses the known Alpha.2 image pins and the domain Compose
and OIDC configuration shape, with synthetic `.test` origins. It contains no
signable manifest. The same renderer supplies a separate edge configuration
only when explicitly requested with `--demo-route-fixture` and two `.test`
origins. Neither the published Alpha.2 packet, default public edge, nor signed
domain plans enable it. The fixture retains the existing Article/Manufacturing
allowlist and request limits, adds the `/administration` shell (`GET`, `HEAD`)
and only `GET /v1/admin/application-health` and `GET /v1/admin/runtime`.
It denies all other admin APIs, including logs, model health and restart.
Broader business routes and admin views depend on the #469 contract and
compatible Workspace promotion.

The existing Compose fixture runs the default edge first, then loads the
packet's opt-in edge on the same internal network with pinned nginx and stub
upstreams. TLS verification, forwarded reads, exact method/path denials and
retained fixture data are exercised without a real OIDC session or owner API.
The fixture does not start the packet's product Compose model. Do not install
the packet or use it to configure public ingress.

## Sandbox evidence

| Check | Result |
|---|---|
| Default packet and opt-in assembly | All four default hashes still match the [Alpha.2 operator record](alpha2-operator.md#assemble-and-stage). The opt-in packet built successfully and its edge bytes matched `render-public-demo-edge.py --demo-route-fixture` on the same origins. The model's secret slots require trusted resolution before Compose can use it. |
| Alpha.2 registry and Docker readback (first pass at `f77a9c2`) | All 11 anonymous `registry_pair` manifest/config checks and warm `docker pull --platform linux/amd64` requests succeeded. `docker image inspect` matched Linux amd64, expected config IDs and repository digests using the installer's Docker Hub name normalization. No images were built. |
| Native static checks | `python3 -B -m unittest discover -s tests/integration -p test_alpha_intake.py` (5) and `-p test_restricted_alpha_planner.py` (9) passed, as did `bash -n tests/integration/public_demo_fixture.sh`. The documented Platform development image returned `unauthorized` anonymously in the first pass. |
| `bash tests/integration/public_demo_fixture.sh` | The agent pulled the pinned nginx/Python fixtures. The Docker operation to create the staging container was refused (`host config: securityopt`). Compose ran `down --volumes` and removed the staged volumes. Live route checks run in the existing hosted `compose-syntax` job. |

The sandbox also lacks visibility into the daemon image/data filesystem and
the namespace tooling needed by `restricted-alpha-host.sh`. Neither local
fixture checks nor PR CI establish installed Alpha.3, owner-enforced Demo
authorization, or product data retention.

## Render the restricted candidate (review only)

Record scope and acceptance on [#167](https://github.com/erp4us-org/erp4us-platform/issues/167).
The `--alpha3-restricted-private` profile selects the frozen scoped Demo candidate;
it uses the nine exact product pins and two stores. Registry/AI, receipt,
production and dispatch proof paths and the Procurement receipt projection stay
off. Keep proposals, finalized decisions and work directories private.

Use the hash-listed `source/` inputs staged in the intake command above. Add the
raw `mongo.json` and `nats.json` scan reports and digest-named store
manifest/config documents from the existing
[evidence artifact 16477991465](https://github.com/erp4us-org/erp4us-platform/actions/artifacts/16477991465)
to `$EVIDENCE`. The planner checks Docker Hub manifest/config linkage and the
original Trivy report digest, subject, DiffIDs and scanner version.

Prepare a private JSON `DECISION` using approved or explicitly proposed input
values. Supply a real, named stop owner and record actual forwarding and store
pre-authentication reachability without credentials. `EDGE_PORT` is an integer
and timestamps use UTC `YYYY-MM-DDTHH:MM:SSZ`.

```bash
RISK=infrastructure/alpha/restricted-development-alpha.json
jq -n --slurpfile evidence "$RISK" \
  --arg workspace "https://$WORKSPACE_HOST" --arg identity "https://$IDENTITY_HOST" \
  --argjson port "$EDGE_PORT" --arg created "$(date -u +%Y-%m-%dT%H:%M:%SZ)" \
  --arg expires "$APPROVED_EXPIRY" --arg owner "$STOP_OWNER" \
  --arg access "$PRIVATE_ACCESS_DECISION" \
  --arg mongo "$MONGO_REACHABILITY_DECISION" --arg nats "$NATS_REACHABILITY_DECISION" '
  {scope: "scoped-reads-read-only-admin-sales-draft", decision: "review-only",
   origins: {workspace: $workspace, identity: $identity}, edge_port: $port,
   created_at: $created, expires_at: $expires, stop_owner: $owner, private_access: $access,
   candidate_sha256: null,
   store_reachability: {
     mongo: {scan_sha256: $evidence[0].stores.mongo.scan_sha256,
             disposition: "accept-restricted-reachability", reachability: $mongo},
     nats: {scan_sha256: $evidence[0].stores.nats.scan_sha256,
            disposition: "accept-restricted-reachability", reachability: $nats}
   }}' > "$DECISION"

planner=(python3 -B scripts/plan-alpha-candidate.py --alpha3-restricted-private
  --platform-sha "$REVIEWED_SHA" --evidence-dir "$EVIDENCE" --erpctl "$ERPCTL"
  --minimum-free-bytes "$MINIMUM_FREE_BYTES")
"${planner[@]}" --review "$DECISION" --review-sha256 "$(sha256sum "$DECISION" | cut -d' ' -f1)" \
  --propose-domain-review --output-dir "$PROPOSAL"
sha256sum "$PROPOSAL/proposal.json"
```

Proposal mode emits no `manifest.json`. Review the candidate digest, exact
Compose topology with secret slots, edge, OIDC and seed bindings, and store
reachability. Once the maintainer and private-scope reviewer approve, use
their independently obtained `APPROVED_PROPOSAL_SHA256` and
`APPROVED_DECISION_SHA256`:

```bash
jq --arg sha "$APPROVED_PROPOSAL_SHA256" \
  '.decision = "approved-private" | .candidate_sha256 = $sha' "$DECISION" > "$APPROVAL"
"${planner[@]}" --review "$APPROVAL" --review-sha256 "$APPROVED_DECISION_SHA256" \
  --verifier "$ERPCTL" --output-dir "$BUNDLE"
install -m 0755 "$ERPCTL" "$BUNDLE/erpctl"
```

The resulting `manifest.json` binds the approved proposal and exact reviewed
inputs. It is unsigned, clean-install only (`upgrade_paths: []`). The approved
private signer supplies the detached statement using the
[existing signed format](../rfc/platform-release-trust.md#signed-release-statement).
Assign a new candidate revision when changing frozen inputs. Refresh expired
store evidence and disposition through the existing review before use.

### Read-only preflight on the approved host

Choose `PROJECT` for a new acceptance project, `EDGE_PORT` for the reviewed
loopback port, `WORK` as an absolute
new path beneath an operator-owned private directory, and `DOCKER_HOST`
as the approved local Unix socket. `WORKSPACE_HOST` and `IDENTITY_HOST`
are the approved DNS names without schemes or ports. Confirm named operators
and tester access, DNS/certificate coverage, Docker/work disk headroom
against the bundle requirement, and the expected pull egress. Use the same
daemon throughout. Baseline Alpha.2 resource/config fingerprints separately.

```bash
set -euo pipefail
unset DOCKER_CONTEXT COMPOSE_FILE COMPOSE_PROJECT_NAME COMPOSE_ENV_FILES COMPOSE_DISABLE_ENV_FILE COMPOSE_PROFILES
export DOCKER_HOST
[[ $DOCKER_HOST =~ ^unix:///[a-zA-Z0-9_./-]+$ && -S ${DOCKER_HOST#unix://} ]]
[[ $PROJECT =~ ^[a-z0-9][a-z0-9_-]{0,62}$ ]]
[[ $EDGE_PORT =~ ^[1-9][0-9]{0,4}$ && $EDGE_PORT -le 65535 ]]
[[ $WORK == /* && ! -e $WORK && ! -L $WORK ]]
[[ $(uname -s)/$(uname -m) == Linux/x86_64 ]]
engine=$(docker version --format '{{.Server.Os}}/{{.Server.Arch}}')
[[ $engine == linux/amd64 ]]
docker_root=$(docker info --format '{{.DockerRootDir}}')
df -PB1 "$docker_root" "$(dirname "$WORK")"
for kind in container network volume; do
  flags=()
  [[ $kind != container ]] || flags+=(--all)
  ids=$(docker "$kind" ls "${flags[@]}" -q --filter "label=com.docker.compose.project=$PROJECT")
  [[ -z $ids ]]
done
containers=$(docker container ls --all --format '{{.Names}}')
networks=$(docker network ls --format '{{.Name}}')
volumes=$(docker volume ls --format '{{.Name}}')
collisions=$(printf '%s\n' "$containers" "$networks" "$volumes" |
  awk -v p="$PROJECT" '$0 == p || index($0, p "_") == 1 || index($0, p "-") == 1')
[[ -z $collisions ]]
listeners=$(ss -H -ltn "sport = :$EDGE_PORT")
[[ -z $listeners ]]
# Check Docker mappings too: an Engine NAT rule need not have an ss listener.
container_ids=$(docker container ls --all --quiet)
if [[ -n $container_ids ]]; then
  mapfile -t ids <<< "$container_ids"
  binds=$(docker container inspect --format \
    '{{range .HostConfig.PortBindings}}{{range .}}{{println .HostPort}}{{end}}{{end}}' "${ids[@]}")
  [[ $'\n'$binds$'\n' != *$'\n'"$EDGE_PORT"$'\n'* ]]
fi
```

Compare the effective model to the plan before startup: exactly one TCP
publication (`127.0.0.1:$EDGE_PORT` → `domain-edge:8443`), project-local
network and fresh volumes, and no existing volume names or external/shared
attachments. Use authenticated private forwarding from the tester's TCP
443 to that bind, with both origins' SNI, Host and end-to-end TLS intact.
Require success through the approved path and denial from outside it; keep
public ingress closed. Recheck the actual Engine mappings after startup.
The store review reuses the accepted scan subjects while fresh. The private
scope must address browser-facing/worker peers reaching MongoDB and NATS
application listeners before authentication, plus the monitor bind, exact
broker ACLs and no published store/monitor ports. Name the person who can
stop the project and track remediation. Stop before review expiry. This
scope needs no additional VM unless the host leaves a material risk open.

### Verify, install and check the supported paths

After review, use an independently obtained trusted `ERPCTL` (absolute
path), `TRUST_SHA256` and private-scope policy. Let `BUNDLE`, `STATEMENT`,
`POLICY`, `INPUTS` (static input root), and `RUNNER` (reviewed
`rehearse-alpha-product.py`) be absolute, operator-staged paths. Use
`$EVIDENCE/source` for `INPUTS`. Provide
approved `CERT_CHAIN`, `PRIVATE_KEY` and `CA_BUNDLE` for the two private
origins. `PREPARE_WORK` is a second new path under the private directory.
The runner creates both work directories; do not pre-create them.

```bash
installer=(python3 -B "$RUNNER" --alpha3-restricted-private --erpctl "$ERPCTL"
  --manifest "$BUNDLE/manifest.json" --signature "$STATEMENT"
  --bundle "$BUNDLE" --inputs "$INPUTS" --trust-policy "$POLICY"
  --trust-sha256 "$TRUST_SHA256" --project "$PROJECT")
"${installer[@]}" --work "$PREPARE_WORK" --prepare-only
# Review the verified topology and keep the sanitized evidence locally.
"${installer[@]}" --work "$WORK" --tls "$CERT_CHAIN" "$PRIVATE_KEY" "$CA_BUNDLE"
compose=(docker compose --env-file /dev/null --project-directory "$WORK"
  -f "$WORK/verified.compose.json" -p "$PROJECT")
"${compose[@]}" ps --all
curl -q --fail --silent --show-error --noproxy '*' --cacert "$CA_BUNDLE" \
  --connect-to "$WORKSPACE_HOST:443:127.0.0.1:$EDGE_PORT" "https://$WORKSPACE_HOST/healthz"
curl -q --fail --silent --show-error --noproxy '*' --cacert "$CA_BUNDLE" \
  --connect-to "$IDENTITY_HOST:443:127.0.0.1:$EDGE_PORT" \
  "https://$IDENTITY_HOST/realms/erp4us-alpha3-demo/.well-known/openid-configuration"
```

Run the install in a private terminal. When the runner prompts, sign in
interactively as `bom-author` through the approved private forwarding using
the generated account in `WORK/scoped-identity/credentials.json`. The
Workspace shell and callback are available at that point. Obtain the
short-lived access token from that session's authenticated `/v1/session`
request in the browser's network inspector and enter it without the `Bearer`
prefix at the hidden terminal prompt within ten minutes and before review expiry. Do not copy it
to a command, file, log or report. The runner verifies the subject with
Master Data, creates and reads back the exact BOM directly on the project's
private Manufacturing bridge address, then runs the signed price job.
This needs a native Linux Engine whose local bridge is reachable by the
operator process. No BOM mutation or owner port is exposed by the edge.
End the BOM author session before testing as Demo. Share no Demo access
until initializers, seed jobs and service checks have passed.

Confirm the exact issuer in discovery. Record observed
cache state, statement/manifest and installed snapshot hashes, digest-only
pulls, verified image/config identities and clean job exits. The runner
checks the local image identities before starting without builds or implicit
pulls. `--prepare-only` generates fresh synthetic secret slots, so do not
expect its rendered bytes to equal the installed snapshot; verify the latter
for resume using the installed `operator.json`. Keep both files private.

Check HTTPS/OIDC, actual Demo actor and scope, seeded owner reads,
Administration views, and the non-binding draft and readbacks above.
The standard v1 workers and seeds remain, but this profile does not bind
the separate standard purchase actors or issuance policy.
Show manual logout and independent sign-in without carryover. Check
foreign tenant/organization, permission and direct owner denials for
business execution, administrative mutation and secret access from the
operator-controlled project network with the Demo actor's own token. Probe edge
denials separately. Report automatic clean-browser login and full joined
execution as gaps until supported and demonstrated. The source shipment
lane does not fill them.

### Retain and resume

Before stop, record the installed service/container IDs and volume identity
(including labels/creation evidence). Confirm the signed service inventory:
each long-running service is running/healthy, and every initializer/seed is
present and exited successfully. Use the preceding `compose` array and same
work directory. Derive `RETAINED_APPS` from the signed snapshot's completion
dependencies and compare it against the running baseline.

```bash
CHECK=$(mktemp -d "$TMPDIR/alpha3-resume.XXXXXXXX")
apps=$(jq -er '
  [.services[] | (.depends_on // {}) | to_entries[]
    | select(.value.condition == "service_completed_successfully") | .key] as $jobs
  | .services | keys[] | select(. as $s | $s != "mongo" and $s != "nats" and ($jobs | index($s) | not))
' "$WORK/verified.compose.json")
mapfile -t RETAINED_APPS <<< "$apps"
"${compose[@]}" ps --all --quiet | sort > "$CHECK/installed"
test -s "$CHECK/installed"
"${compose[@]}" stop

# Immediately before resuming, including after any extended stop:
"$ERPCTL" release verify-bundle --alpha3-restricted-private \
  --manifest "$BUNDLE/manifest.json" --signature "$STATEMENT" --bundle "$BUNDLE" \
  --trust-policy "$POLICY" --trust-sha256 "$TRUST_SHA256" \
  --operator-config "$WORK/operator.json" --compose-output "$CHECK/compose.json"
cmp -s "$CHECK/compose.json" "$WORK/verified.compose.json"
"${compose[@]}" ps --all --quiet | sort > "$CHECK/retained"
cmp -s "$CHECK/installed" "$CHECK/retained"
test "${#RETAINED_APPS[@]}" -gt 0
resume=("${compose[@]}" up -d --no-deps --no-recreate --no-build --pull never --wait --wait-timeout 180)
"${resume[@]}" mongo nats
"${resume[@]}" "${RETAINED_APPS[@]}"
```

Abort on any failed command or missing container; on a failed or partial
start stop only the isolated project. After resume recheck identities,
volumes, completed jobs, HTTPS/OIDC and persisted Demo records, and
compare the Alpha.2 fingerprints. Keep signed inputs and data for retained
stop/start. Use `down --volumes` only for an explicitly disposable project
after evidence collection. Post sanitized results and remaining gaps to #167.
No product upgrade, rollback or exposure is authorized by this plan.
