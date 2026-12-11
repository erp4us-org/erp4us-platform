# Alpha.3 RC.2 operator handoff

Refs [#195](https://github.com/erp4us-org/erp4us-platform/issues/195) and
[acceptance tracker #167](https://github.com/erp4us-org/erp4us-platform/issues/167).
`0.1.0-alpha.3-rc.2` is a private, Linux amd64, clean-install candidate with
retained stop/start. The [RC.1 intake](alpha3-candidate-167.md) remains frozen.
The [RC.2 selection](../../infrastructure/alpha/alpha3-intake-195.json) replaces
only the Keycloak manifest/config pair and Demo principal. It retains the
published Backend, Workspace, and store bytes. The two v2 seed jobs and
separate BOM author supply the six-company catalog and Automation priced
product without enabling receipt, production or dispatch proof, Registry
or AI.

The [Keycloak publisher](https://github.com/erp4us-org/erp4us/actions/runs/48836438645)
and [owner exact-image OIDC job and scan](https://github.com/erp4us-org/erp4us/actions/runs/48843277641/job/150191957038)
qualify the new pin; the scan passed its gate with one HIGH OpenJDK finding
marked `will_not_fix`. This evidence does not establish the installed Demo
authorization or approve exposure. RC.2 keeps the original trusted Demo
subject and adds five read-only scopes from the same v2 seed catalog. The
edge exposes the selected Inventory and Procurement GET routes; the owner
still verifies tenant, organization and permission. Administration is
limited to health and runtime reads; runtime can be `unavailable` without
the observer.

## Stage and verify the public inputs

Use the reviewed Platform checkout containing RC.2 and a trusted Linux amd64
`erpctl` built from that revision (`cargo build --locked -p erpctl`). Set
`ERPCTL` to its absolute path and `REVIEWED_SHA` to the independently reviewed
Platform commit. Use a private work directory and the existing public
producer evidence. The reusable store evidence expires at **2026-12-14 00:00
UTC** at the latest; after expiry the planner refuses it. An updated
digest-bound store review is needed through the existing process if it expires.

```bash
set -euo pipefail
umask 077
test "$(git rev-parse HEAD)" = "$REVIEWED_SHA"
test -z "$(git status --porcelain --untracked-files=no)"
EVIDENCE=$(mktemp -d "$TMPDIR/alpha3-rc2.XXXXXXXX")
export EVIDENCE
gh api repos/erp4us-org/erp4us/actions/artifacts/16457760726/zip > "$EVIDENCE/backend.zip"
gh api repos/erp4us-org/erp4us-ui/actions/artifacts/16490012296/zip > "$EVIDENCE/ui-publication.zip"
gh api repos/erp4us-org/erp4us-platform/actions/artifacts/16477991465/zip > "$EVIDENCE/stores.zip"
PYTHONPATH=scripts python3 -B - <<'PY'
import hashlib
import os
from pathlib import Path
import runpy
from urllib.request import urlopen
from zipfile import ZipFile

import alpha3_candidate as alpha3

root = Path(os.environ["EVIDENCE"])
intake, store_review, components = alpha3.frozen_inputs(alpha3.RC2)
paths = {*intake["static_inputs"], *intake["automation_source_references"],
         *alpha3.SEED["source_sha256"], "Cargo.lock", alpha3.PRINCIPAL}

def fetch(revision, path, target):
    target.parent.mkdir(parents=True, exist_ok=True)
    with urlopen(f"https://raw.githubusercontent.com/erp4us-org/erp4us/{revision}/{path}",
                 timeout=30) as source:
        target.write_bytes(source.read())

for path in sorted(paths):
    fetch(intake["backend"]["revision"], path, root / "source" / path)
fetch(intake["identity"]["qualification"]["owner_revision"],
      "infrastructure/preview-identity-image.json", root / alpha3.QUALIFIED_PIN)
registry_pair = runpy.run_path("scripts/restricted-alpha-evidence.py")["registry_pair"]
for role in ("workspace-ui", "preview-identity"):
    component = components[role]
    registry_pair(root, component["image"], component["config_digest"])
with (root / "stores.zip").open("rb") as stream:
    if hashlib.file_digest(stream, "sha256").hexdigest() != (
        "4ff2825977bf66351e7cb5584e3b2892039764f027af339bfff2194973cb6fda"
    ):
        raise SystemExit("Unexpected store evidence ZIP")
with ZipFile(root / "stores.zip") as archive:
    for role, pin in store_review["stores"].items():
        for path in (f"{role}.json", pin["image"].split("@sha256:")[1], pin["config_digest"][7:]):
            (root / path).write_bytes(archive.read(path))
PY
python3 -B scripts/review-alpha-intake.py --alpha3 --candidate-version 0.1.0-alpha.3-rc.2 \
  --evidence-dir "$EVIDENCE" > "$EVIDENCE/intake.json"
```

## Render the proposal and prepare signing

The Infra operator supplies two approved private HTTPS origins
(`WORKSPACE_HOST`, `IDENTITY_HOST`), an unused IPv4 loopback `EDGE_PORT`,
forwarding and authorized tester access, a named `STOP_OWNER`, a private
access decision, and actual MongoDB/NATS reachability decisions and expiry.
Set `MINIMUM_FREE_BYTES` from the host capacity review. Use the
[existing decision JSON command](alpha3-candidate-167.md#render-the-restricted-candidate-review-only)
to write `DECISION` with these inputs. Use new private directories `PROPOSAL`
and `BUNDLE`, and a separate `APPROVAL` path.

```bash
planner=(python3 -B scripts/plan-alpha-candidate.py --alpha3-restricted-private
  --candidate-version 0.1.0-alpha.3-rc.2 --platform-sha "$REVIEWED_SHA"
  --evidence-dir "$EVIDENCE" --erpctl "$ERPCTL" --minimum-free-bytes "$MINIMUM_FREE_BYTES")
"${planner[@]}" --review "$DECISION" --review-sha256 "$(sha256sum "$DECISION" | cut -d' ' -f1)" \
  --propose-domain-review --output-dir "$PROPOSAL"
sha256sum "$PROPOSAL"/{proposal.json,compose.json,edge.conf,rehearsal.json,multi-company-demo-principal.json}

# After approval of this proposal and the operator's access decision:
jq --arg sha "$APPROVED_PROPOSAL_SHA256" \
  '.decision = "approved-private" | .candidate_sha256 = $sha' "$DECISION" > "$APPROVAL"
"${planner[@]}" --review "$APPROVAL" --review-sha256 "$APPROVED_DECISION_SHA256" \
  --verifier "$ERPCTL" --output-dir "$BUNDLE"
install -m 0755 "$ERPCTL" "$BUNDLE/erpctl"
sha256sum "$BUNDLE/manifest.json"
```

Obtain `APPROVED_PROPOSAL_SHA256` and `APPROVED_DECISION_SHA256` independently
from the approval. Sign the exact `manifest.json` bytes using the approved
private `nightly` signer and workflow, producing the detached JSON
`STATEMENT` in the [existing format](../rfc/platform-release-trust.md#signed-release-statement).
The signed message binds the signer, workflow, channel and raw SHA-256 of
the manifest. The test-key signing script is not this authority. The
manifest binds the approved proposal, image digests, Compose and inventory;
the inventory binds the edge and rehearsal record, which binds the principal,
seed and OIDC metadata. Distribute the bundle and statement privately and
obtain `POLICY` and its `TRUST_SHA256` independently. Neither the committed
selection nor a locally rendered proposal is an authorization.

## Install and collect essential acceptance evidence

Use the existing [host preflight](alpha3-candidate-167.md#read-only-preflight-on-the-approved-host),
[verify/install commands](alpha3-candidate-167.md#verify-install-and-check-the-supported-paths)
and [retained stop/start commands](alpha3-candidate-167.md#retain-and-resume)
from the reviewed RC.2 checkout. Those commands select RC.2 from the **signed
manifest** under the same `--alpha3-restricted-private` profile. Use
`INPUTS="$EVIDENCE/source"`, the RC.2 bundle and verifier, a new project
and work directories, and the operator's TLS chain/key/CA. The installer
copies the authenticated bundle principal into the exact path expected by
the owner identity preparer. Complete the private BOM-author setup before
sharing Demo access. Keep public ingress closed; preserve Alpha.2.

With one interactive `demo` login through the private HTTPS edge:

- Check discovery and `/v1/session` for the expected issuer, subject, six
  tenant/organization grants and only the two platform reads. Select each
  company and use scoped `/v1/articles`, `/v1/partners` and an exact Article
  read to show seeded records. Check a cross-company Article ID with the
  other company's scope, an ungranted organization, a foreign tenant and
  anonymous access. Use [the exact scope IDs](../../infrastructure/alpha/multi-company-demo-principal.json)
  and the Automation scope in the bundle principal.
- Exercise the supported Sales, Manufacturing, Inventory and Procurement
  views through the edge. Report unavailable or empty downstream data as
  observed. In Automation save and re-read the existing non-binding Sales
  draft for `NM2-AUT-CUSTOMER-002` and three `NM2-AUT-00002/A` pieces at
  EUR 1290 each (EUR 3870 total); replay it without confirmation. Verify
  that Demo cannot save a draft in any of the other five companies and
  cannot confirm it. Exercise edge and direct owner denials separately
  with synthetic data.
- Open Administration and read `GET /v1/admin/application-health` and
  `GET /v1/admin/runtime`. Check edge denials for other methods and
  admin paths, including logs, restart and secret access. From the
  isolated project network, verify owner denials with the same Demo token
  for diagnostic logs, restart preview/execution and privileged
  configuration or secret access. Sign out and verify no grant carryover
  when switching to the separate synthetic author account.
- Record image digest/config readback, successful seed exits and the sole
  loopback publication, then repeat representative reads and draft
  readback after retained stop/start.

Automatic first login in a clean browser, full order-to-shipment and
retained Alpha.2 upgrade/rollback are outside this candidate's support.
Before any public cutover, the separately authorized Infra operator must
record the actual security/access review of the public topology, the
essential smoke results, the stop owner and separate exposure approval.
The private signature and installation do not attest the public topology.
