# Pinned runtime rehearsal

On a disposable Linux host with local Docker, Buildx, Compose v2, Git, OpenSSL and Python 3, run:

```sh
bash scripts/rehearsal/runtime.sh
```

[`scenario-v1.json`](scenario-v1.json) records the exact public Backend, its
locked SDK and standalone UI commits, plus synthetic fixtures, seed commands
and owner test entry points. The
runner checks both fetched commits against the inventory, checks that the
referenced source files exist and verifies that the pinned Sales draft fixture
matches Platform's imported #188 fixture. Before building, it runs the pinned
Backend's `scripts/quality/check-nats-envelope.sh`. The gate checks both SDK
crate entries in `Cargo.toml` and `Cargo.lock`, fetches the exact SDK commit and
verifies byte equality with the Backend's vendored envelope. Update the
inventory and the runner together when changing a pin or the exercised scope.

The runner builds seven local owner images from that checkout and runs the **Platform**
Compose files with those images. The upstream integration tests run unchanged,
including the synthetic seed order, supplier-only rejection, Master Data
restart and restore, broker outage, Sales-to-Inventory reservation and replay,
and the synthetic material-plan-to-Procurement handoff, terms, budget approval
and explicit purchase issuance. The budget policy fixture is taken from the
same pinned public backend revision.

The material-plan test with `ERP4US_PURCHASE_TERMS_E2E=1` also runs the pinned
upstream `procurement_manual_drafts.py` and `procurement_manual_preview.py`
suites. Against real Master Data and Procurement, they verify that preview
leaves no draft, posting the reviewed command separately saves a non-binding
draft, and the same draft reloads after a Procurement restart. They cover
permission and scope denials and verify that a manual draft has no planned
proposal or purchase order, even after an explicit issuance attempt.

After those owner checks, the runner executes the pinned UI's unchanged
`tests/manual-purchase-live.spec.ts` against the same Master Data and
Procurement services. The synthetic user previews English and German requests
and checks that neither preview writes a draft, then explicitly saves a
non-binding draft, verifies that a read from another organization is denied,
and reopens it in the workspace. The owner checks above supply the separate
permission and no-issuance evidence. The UI checkout sits inside the
temporary backend checkout so the test can find its relative identity
fixture; the Angular proxy uses the rehearsal's loopback owner ports.

With the budget approval and purchase issuance flags enabled, the same
`material_plan.py` run reaches `procurement_issuance.py` through
`procurement_handoff.py` and `procurement_terms.py`. The terms test records a
buyer-requested date, checks that the date-only edit requires reapproval and
that omission retains the original request. The issuance test verifies the
date, actor and source terms revision in both the exact issued line and its
approved terms snapshot ([Backend #273](https://github.com/erp4us-org/erp4us/pull/273)).
After explicit issuance, the same test and `procurement_supplier_confirmation.py`
exercise the [Procurement v2 contract](https://github.com/erp4us-org/erp4us/blob/8a4e0c15dfb205e547fd6530769a40a1453aed0b/contracts/openapi/procurement-v2.yaml)
against the real owner. The scoped GET and read-only paste preview return the
requested date, recording actor and source terms revision from the approved
snapshot. The fixture compares 12 March with the proposed 17 March 2027 (five
calendar days later), checks unknown on a neighboring line, and verifies that
a date claimed in the excerpt cannot override owner evidence. GET and preview
both return `503` when the disposable issued snapshot disagrees with its
approved terms. The fixture restores that snapshot before continuing. v1
keeps its null requested date. The initial preview leaves the confirmation at
revision zero with no confirmed date.

The same issuance test then calls `apply_dates` from the owner suite. It
explicitly applies the reviewed date to one issued line with unchanged EA
quantity and checks permission and tenant/organization denials, mismatched
evidence, stale revisions and concurrent retries and updates. After restarting
Procurement, it verifies that the latest confirmed date and original requested
evidence are returned by v2, v1 replay still returns the original result, and
the neighboring line, issued batch and stored approval snapshot are unchanged.

The [pinned UI main workflow](https://github.com/erp4us-org/erp4us-ui/actions/runs/47685266961)
checks the draft-date editor, direct entry and paste with browser fixtures.
The [pinned UI main compatibility workflow](https://github.com/erp4us-org/erp4us-ui/actions/runs/47685267009)
uses the same Backend revision. The [Platform material-allocation lane](#current-material-allocation-source-rehearsal)
also verifies the browser's v2 draft-date readback and issued-line comparison
against that owner.

The observer and live diagnostic browser checks use the pinned UI. After
shutting down the cross-service stack, the runner reuses the pinned Master Data
build for a separate `erpctl` signed installation proof with disposable keys.

The inventory's `exercised` status describes what a successful live run tests;
the runner prints the stage report only after the live checks pass. An
`unsupported` stage is outside this rehearsal's coverage. Article event delivery
through JetStream is tested, but customer shipment, purchase receipts (including
partial receipts), production execution and quality inspection are outside the
rehearsal. This does not complete the order-to-delivery acceptance in
[erp4us#152](https://github.com/erp4us-org/erp4us/issues/152). A future public
demo depends on the visitor isolation and server-side policies in
[erp4us#150](https://github.com/erp4us-org/erp4us/issues/150).

The runner uses a unique project, temporary synthetic credentials, available
loopback ports and project-specific local image tags. The ports are selected
before Compose starts, so a concurrent process can still take one; retry if
Docker reports a port conflict. The exit trap removes project containers,
networks, volumes, tagged owner images and temporary files. The pinned Master
Data restore test cleans up its own separate project. Do not run this against
a shared or production daemon.

For static validation without container startup, use
`bash scripts/rehearsal/runtime.sh --check-config`. It fetches both pinned
checkouts, validates the inventory, fixture parity and SDK bundle, and renders
the Compose models without starting containers or installing UI dependencies. It can use
standalone Compose v2 (`docker-compose`) when the Docker CLI is absent.
Run the validator's positive and negative checks with
`python3 -m unittest discover -s tests/integration -p test_rehearsal_scenario.py`.

The GitHub workflow runs the live rehearsal on a disposable hosted runner.
Changes require a passing hosted live rehearsal before merge. This source-build
lane does not qualify published artifacts, production trust or OIDC sign-in.

## Preview identity source and artifact checks

[Backend #279](https://github.com/erp4us-org/erp4us/pull/279) separates the
development recipe from the publisher inputs. Hosted `material-allocation`
and `reset-reseed` verify the publisher input blobs using the exact Backend
checkout's `identity-image-pin.py`, then anonymously pull its qualified
Linux amd64 digest from [the Backend publisher][keycloak-publisher]. Material
allocation uses a Compose override to remove the identity build and run the
digest with `pull_policy: never`. Reset/reseed gives the pulled image the
pinned Compose service's local tag on its dedicated runner. A temporary copy
of `demo-start.sh` starts identity without building or pulling, preserving the
exact Compose file list in the container's ownership labels. Both cycles
check the running identity image ID against the pulled digest's local image
ID and run the byte-pinned ownership preflight and upstream reset command.
An input mismatch, failed pull or wrong platform fails the job.

`operator-entry` keeps the ordinary cold source launcher because it measures
that operator journey, including build and seed. Local material allocation
also defaults to the development recipe. This preserves source evidence for
that recipe, including its bounded Maven transport fallback and checksum
verification. Backend's separate provenance and scan gates still qualify the
published bytes. The theme rehearsal still builds its own changed theme inputs.
On launcher failure, operator entry reports the recognized failure stage and
whether an HTTP 429 was observed in the last 32 KiB of output, using fixed
labels. Raw output is discarded. An early build failure with HTTP 429 permits
one retry within the original startup budget, only before public OIDC metadata
exists and after verifying the fixture is still empty. The cold-start timing
includes both attempts if retried. An observed status alone does not establish
why the launcher exited.

## Build reuse and baseline

The PR workflow builds locked `erpctl` once for `rehearsal` and `alpha-bundle`.
Both test the same GitHub merge commit and download by artifact ID from the
successful producer in their own workflow run. Actions checks the artifact
digest; consumers check the recorded source against their checkout and the
tested SHA before execution. A missing or failed producer fails the required
`rehearsal` check. The seven-day artifact is disposable test evidence. Local
`runtime.sh` still builds its own CLI by default.

The successful [#111 baseline][baseline] used the same Backend and UI pins.
Job durations omit time before runner start:

| Job | Baseline | Build work |
| --- | ---: | --- |
| `rehearsal` | 26:35 | Seven default owner images; reused Master Data for signed install; built `erpctl` |
| `material-allocation` | 26:05 | Keycloak and six owner images; Inventory, Sales and Manufacturing have proof-only build args |
| `reset-reseed` | 26:24 | Default owner and identity builds on a separate runner; 1,491 s first cycle, 58 s second cycle including warm build |
| `operator-entry` | 20:12 | Default owner and identity builds on a separate runner; cold launcher build and seed took 1,121.6 s |
| `alpha-bundle` | 11:23 | `erpctl` build step took 22 s; separate Registry owner build and intentionally distinct signed OCI fixtures |

This removes two independent cold Keycloak builds and one `erpctl` build per
PR. The baseline [allocation log][allocation-baseline] spent 229.5 s from
BuildKit start to Keycloak image completion, including 188.2 s in its Maven
build step. The [rehearsal log][runtime-baseline] reported 11.86 s in Cargo for
its separate CLI build. These are measurements of work removed, before pull,
artifact transfer and runner scheduling overhead; they are not a measured
change in PR wall time. Compare the candidate jobs on the same pins and sum
job durations separately from elapsed time. The pull helper reports its own
duration, including the architecture check.

In the [#112 candidate run][candidate], material allocation took 19:32
(6:33 less) and reset/reseed took 22:23 (4:01 less), with both reset cycles
passing. Alpha bundle took 10:59, the shared CLI producer took 0:32, and
rehearsal took 31:33. The sum for these successful jobs fell from 90:27 to
84:59 (5:28 less in this sample). Operator entry failed during its cold
source launch, so the comparison excludes that job and does not establish
an end-to-end speedup or a saving attributable to sharing the CLI alone.

The [complete #113 comparison][reuse-pr] uses the successful
[#111 baseline][baseline] and [#113 candidate][complete-candidate], both on
attempt 1 with the same `scenario-v1.json` (Backend, UI and locked SDK pins).

| Job | Baseline | Candidate | Difference |
| --- | ---: | ---: | ---: |
| `rehearsal` | 26:35 | 39:37 | +13:02 |
| `material-allocation` | 26:05 | 24:01 | −2:04 |
| `reset-reseed` | 26:24 | 16:24 | −10:00 |
| `operator-entry` | 20:12 | 20:14 | +0:02 |
| `alpha-bundle` | 11:23 | 11:14 | −0:09 |
| `erpctl-build` | — | 0:37 | +0:37 |
| Sum of job durations | 110:39 | 112:07 | +1:28 |
| Workflow elapsed (run start to completion) | 26:55 | 40:22 | +13:27 |

Build reuse removed duplicate work. In the complete sample, the longer
`rehearsal` outweighed the gains: both total runner time and workflow elapsed
increased. The comparison does not isolate the effect of sharing `erpctl`.

Owner images still build from the exact selected source. Alpha.2's Backend
candidate uses a different revision; the material-allocation proof builds
also have a different feature set from the default services. The same default
owner builds repeat across runners. Sharing those large outputs would put
image production and transfer ahead of the parallel assertions; this change
does not add that dependency or a cross-PR cache. The existing per-runner
BuildKit cache still serves the second reset/reseed cycle.

To roll back, revert the #112 commits together to restore the three identity
source builds and independent CLI builds. The source and release pins remain
unchanged.

### WP1 supplier quote with real OIDC

The [material-allocation source rehearsal](#current-material-allocation-source-rehearsal)
has a synthetic `--supplier-quote` profile for [WP1][work-packages]
([step 01][step-01]). Append `--supplier-quote` to the local live or
config-only command below to opt in. The additional loopback ports are `4200`
(Workspace) and `9443` (Keycloak).

After allocation, the same project, image builds and seeded stores serve the
quote. Keycloak switches from the execution realm to the supported Preview
origin/realm with a fresh disposable data volume, and the Master Data and
Procurement HTTP owners restart with its issuer and keys. Only the disposable UI checkout receives
`supplierQuoteDrafts: true`. The Backend's existing synthetic Preview grants
provide the buyer and catalog steward. Compose removes the project and volumes
on exit. Release, scenario inventory and other rehearsal pins are unchanged.

To reproduce the realm switch alone on a disposable Linux amd64 Docker host
that supports bind mounts, run:

```sh
python3 scripts/rehearsal/material_allocation.py \
  --qualified-identity --supplier-quote --identity-transition-only
```

This uses the same Compose models and checks readiness for both issuers
without building the owners, installing Chromium or running a browser.

The buyer opens the Workspace quote action, previews with real scope and no
draft POST, explicitly saves a non-binding draft, and reads back its original
evidence after the steward changes the pack rule from 12 to 10 EA per CASE.
Real tokens verify read and write denials for the steward as a quote caller, a
foreign tenant, and a foreign organization. PR #366 covers the wider owner
authorization and replay cases; UI PR #130 covers the lost acknowledgement UI
path. This source rehearsal joins browser and real identity and does not
repeat those suites.

The test takes the expected rounding policy, revision and amounts from the
pinned owner/UI fixture: v1 half-even is historical evidence (EUR 0.108 exact
and EUR 0.11 rounded). Select explicitly reviewed fixtures when qualifying
a new policy; preserve the v1 proof. The separate model-assisted phase is
described below.

#### Reviewed half-up save (Platform #120)

After the legacy proof, the existing job enables `supplierQuoteReviewedSave`
in the disposable Workspace configuration and recreates only Procurement.
The reviewed Preview overlay generates a 32-byte review key on Procurement's
container tmpfs at startup with owner-only permissions; it is discarded with
the container. `--check-config --supplier-quote` validates both quote models.
The legacy and default execution phases do not load the review overlay.

The buyer uses the real Workspace controls to review EUR 1.005 → EUR 1.01,
explicitly save, and reopen the recorded revision 2 draft after the steward
revises the pack. The same Workspace reader reopens the revision 1 midpoint
counterexample at EUR 1.00. The browser test checks denial for the steward
and foreign selectors and replays the original browser save body with the
buyer's token after the pack change and during a Master Data outage. The
outage stops only `master-data` in the disposable project and restarts it
in `finally`. A new review must return 503 while the identical retry still
returns the original snapshot.

### WP5 reference flow

Extend `runtime.sh` after the existing Sales-to-Inventory proof, using its
isolated ports, issuer and owner stack. Add the public-API scenario in
`tests/integration/` and register its actual stages in `scenario-v1.json`
when the pinned owner contracts support quotation, partial shipment,
backorder and cancellation. Run the same flow with distinct synthetic
tenant/organization grants for NovaMotion and the non-NovaMotion company,
and verify owner readback and cross-company denial. The current assertions
do not establish WP5 acceptance ([erp4us#345][work-packages]).

[keycloak-publisher]: https://github.com/erp4us-org/erp4us/actions/runs/47141478750
[baseline]: https://github.com/erp4us-org/erp4us-platform/actions/runs/48056364106
[allocation-baseline]: https://github.com/erp4us-org/erp4us-platform/actions/runs/48056364106/job/147442950313
[runtime-baseline]: https://github.com/erp4us-org/erp4us-platform/actions/runs/48056364106/job/147442950417
[candidate]: https://github.com/erp4us-org/erp4us-platform/actions/runs/48084165299
[reuse-pr]: https://github.com/erp4us-org/erp4us-platform/pull/113
[complete-candidate]: https://github.com/erp4us-org/erp4us-platform/actions/runs/48106978794
[step-01]: https://github.com/erp4us-org/erp4us/issues/322
[work-packages]: https://github.com/erp4us-org/erp4us/issues/345

## Current material allocation source rehearsal

On a disposable Linux host with local Docker, Buildx, Compose v2, Node
`24.22.3`, Git, OpenSSL and Python 3, run:

```sh
python3 scripts/rehearsal/material_allocation.py
```

The script uses a fresh project name unless `COMPOSE_PROJECT_NAME` is set;
an explicitly selected project must have no existing resources.

The `material-allocation` job in the existing **Pinned runtime rehearsal**
workflow runs `--qualified-identity --supplier-quote --configured-units --saved-offers` on a
separate GitHub-hosted runner. Without `--supplier-quote` the script shares the
Backend and UI pins with the `rehearsal`, `reset-reseed`, and `operator-entry`
jobs.
To render the Compose model, run `python3 scripts/rehearsal/material_allocation.py --check-config`
(append `--supplier-quote --configured-units --saved-offers` to validate the CI quote profile);
standalone Compose v2 or later works without a daemon for this check.

The default profile checks out public Backend `8a4e0c15dfb205e547fd6530769a40a1453aed0b`
and UI `6cf37585e9379ed1472c4e923084235a9bc130ed` by exact commit. The UI
includes the [accessible frozen shortage paths](https://github.com/erp4us-org/erp4us-ui/pull/47).
The allocation probe checks the quantities separately. It uses
the Backend execution-proof Compose overlay and the UI's existing loopback
proxy, which routes `/v1/inventory/**` to the real Inventory process. The
overlay builds Inventory with `preview-execution-proof` and
`preview-receiving-proof` and sets `ERP4US_PREVIEW_EXECUTION=1` and
`ERP4US_INVENTORY_RECEIVING_PROOF=1`. The build stage starts `delivery-init`
to provision the broker. Before starting the workers with `--no-build`, the
runner checks that the worker dependency graph's project-local Inventory,
Procurement and Article Delivery images exist. The planner comes from the
approved `ERP4US_PREVIEW_MATERIAL_EVIDENCE_PROOF=1` fixture
([Backend #258][allocation-policy]). Its existing grants are read-only and
scoped to the synthetic NovaMotion
tenant `ddcae139-c1e8-47d2-8b48-349cb6f30ce5` and organization
`3e793fb5-75a7-45f6-8f66-45a58fcec674`. Inventory uses warehouse
`49e7372b-0b8d-4363-b610-99ce38348825`; use a fresh, single-warehouse
dataset because frozen history is organization-scoped.

In the temporary UI checkout, the runner extends the existing real-Keycloak
browser fixture for ten `NM-1000/A`. Before approvals, the buyer enters
12 March 2027 for `NM-ENDPLATE` in **Draft purchase terms**. The test checks
that entering a date sends no Procurement write and leaves the owner's v2
response unchanged. **Save draft purchase terms** sends the one v1 write;
on reopening the draft, a new v2 response and the rendered row confirm the
date, buyer actor and source revision. The two approvals and issuance remain
separate browser actions. After issuance the buyer opens **Review delivery
dates** from that exact line and sees blank acknowledgment fields; navigation
issues no preview or apply. The v2 preview and verification read show
12 March requested, no current confirmation and 17 March 2027 proposed
(**five days later**). Owner reads assert unchanged revision and date after
navigation and preview. Only **Confirm and apply date** sends the v1
command; v2 then returns revision one, the confirmed date and the unchanged
original requested-date provenance. The confirmation grant is limited to
the production fixture actor in this disposable execution realm.

The allocation probe checks **20 required / 8 held / 12 missing** while the issued
purchase is still unreceived. A separate receiver posts six physical
`NM-ENDPLATE` pieces. The planner then sees **20 required / 14 held / 6
missing** and the same frozen response and **20 requested / 8 reserved / 12
uncovered** on the exact order, line and plan. The probe also expects owner
denials through the same proxy for a missing read grant and for mismatched
tenant and organization selectors.

`currentLeafAllocation` is passed to the disposable browser probe only.
Keep isolated runtime activation pending a successful hosted proof.
`purchaseSupplyEvidence` stays off; the setup uses actual receipt, so an
issued purchase is never evidence of held stock. The observation does not
qualify expected supply, allocation after consumption, build readiness or
published artifacts.

### Supplier quote phases

The standalone `--supplier-quote` profile uses [Backend #374](https://github.com/erp4us-org/erp4us/pull/374)
and [UI #140](https://github.com/erp4us-org/erp4us-ui/pull/140) at the exact
merge commits in `material_allocation.py`. It runs the legacy revision 1 and
reviewed revision 2 OIDC paths before enabling assistance. The final phase
builds the Registry binary with `cargo build --locked` from the same Backend
checkout. Registry uses the disposable Preview issuer and the owners' existing
loopback ports. Its observer store and lifecycle API are outside this scenario.

Only the last browser phase adds the Workspace goal ingress: an exact-path
contract probe followed by a POST to the real Registry. The deterministic
OpenAI-compatible HTTP fixture listens on loopback and has no API key or
upstream. The buyer receives suggested terms with unknown record IDs and
explicitly transfers them. A missing unit for `per 100` blocks review, even
after the buyer supplies exact IDs. With `per 100 pieces`, Procurement returns
24 EA, EUR 0.108 exact and EUR 0.11 rounded in both the unbound and draft-specific
reviews. Only the draft-specific review yields the evidence required for the
buyer's explicit save. The buyer reopens the persisted draft from Procurement.
The same phase checks wrong-role/tenant/organization denials, rejects an
out-of-contract model write instruction and accounts for every model request.
The fixture exercises the real adapter against synthetic outputs;
it provides no external model, published artifact, or deployment evidence.

#### Article configuration and configured quote browser (Platform #126)

`--configured-units` selects the exact source merges from
[Backend #380](https://github.com/erp4us-org/erp4us/pull/380)
(`8f5d836706a5e6142587720154f8870320a10c98`, [main CI](https://github.com/erp4us-org/erp4us/actions/runs/48213173142))
and [UI #144](https://github.com/erp4us-org/erp4us-ui/pull/144)
(`86c368bac538f2bc5294ecbae3eda4c4b5de8cad`, [main CI](https://github.com/erp4us-org/erp4us-ui/actions/runs/48213190049)
and [compatibility](https://github.com/erp4us-org/erp4us-ui/actions/runs/48213190061)).
This is a source-only override for the existing material-allocation job.

The first Preview phase enables `articleUnitRoles` and
`supplierQuoteConfiguredUnits` in the disposable Workspace, keeping model
assistance off. The temporary proxy allows only the configured review, save
and read routes alongside the existing allowlist. The isolated steward and
buyer retain the grants from [Platform #125](https://github.com/erp4us-org/erp4us-platform/pull/125).
The steward uses the Article screen to pin CASE and configure inherited KG;
the buyer can read the configuration but cannot edit it.

The real OIDC buyer reviews, explicitly saves and reopens `2 CASE → 24 EA`
and `0.125 KG` in Workspace. Procurement rejects off-increment terms, altered
save commands and wrong-role or wrong-scope requests. Revising the current
pack leaves the pin unchanged. Re-pinning makes the browser review stale; a
fresh review uses `2 CASE → 20 EA` while the original saved draft still
reopens with its prior pin. The KG test forwards the save to real Procurement,
then drops the successful response at the browser boundary. Explicit retry
uses the same draft ID and command and returns the committed snapshot.

The legacy AI-off, reviewed half-up and legacy model-fixture phases still
run with their original flags. The final phase reuses the real Registry and
its deterministic loopback HTTP fixture: it suggests 12 EA per CASE against
a real 10 EA pin. The buyer must enter the verified pack size and review
again before Save is available; transfer and review create no draft. There
is no external model provider. Omit `--configured-units` to use only the
previous source pair and phases.

Compatible selection and issuance on an actual planned line are covered by
[Backend #380's owner Compose proof](https://github.com/erp4us-org/erp4us/actions/runs/48209920355).
The [planned-line selection UI](https://github.com/erp4us-org/erp4us-ui/issues/145)
has separate scope.

#### Saved offers for an exact planned line (Platform #128 and #130)

The existing material-allocation job enables `--saved-offers` on top of
`--supplier-quote --configured-units`. It selects the source merges for
[Backend #386](https://github.com/erp4us-org/erp4us/pull/386)
(`4a7eb325629614b10dfb9e29c8c8030b67da993a`, [main CI](https://github.com/erp4us-org/erp4us/actions/runs/48236317921))
and [UI #150](https://github.com/erp4us-org/erp4us-ui/pull/150)
(`c4f841a433677f33aba4a400e8be2d37067f73e8`, [PR CI](https://github.com/erp4us-org/erp4us-ui/actions/runs/48238142907)).
Omit `--saved-offers` to use the earlier configured-units pins.

The phase reopens the existing execution plan in the isolated Preview realm,
after issuance. Two saved offers for the plan's end-plate line are compared
between the classic Workspace browser flow and the deterministic Registry goal
using the same verified buyer and scope. The existing proof checks a supplier
filter, an empty match, a missing selection, an unknown planned line, and
wrong tenant, organization and role with no model provider configured.

The buyer also asks the supported English question in the global Workspace
entry, opens the confirmed order's reservation, and selects the exact planned
line. Only an explicit search sends the selected plan, SKU and material
revision to live Registry through the same-origin rehearsal proxy. The
deterministic answer and evidence match the classic Procurement comparison,
and the browser renders the same frozen offers without a fallback GET.

Discovery must leave the entire terms snapshot unchanged. On the issued line the
browser shows no confirmation action, and an explicit selection request still
receives a conflict from Procurement. The existing Backend owner proof covers
successful selection and replay while terms are still editable. This is
development source-rehearsal evidence.

The private temporary workspace and unique Compose project are discarded
on exit, including project volumes and project-tagged images. This fixture
uses the pinned identity/browser ports `19443`/`14200` and owner ports
`18180`, `18190`–`18194` on loopback. The quote phases also require
`9443`/`4200` for Preview OIDC and Workspace; the Registry and model listeners
use ephemeral loopback ports. A live run fails early if any fixed port is in use.

[allocation-policy]: https://github.com/erp4us-org/erp4us/pull/258

## Restricted source reset and reseed

The [operator runbook](../../docs/development/restricted-demonstrator.md#reset-preflight-and-stop)
uses `reset_preflight.py` for read-only inspection. The `reset-reseed` job in
**Pinned runtime rehearsal** uses a fresh GitHub-hosted VM and the same Backend
pin as the material allocation rehearsal. It starts the ordinary Preview with
the upstream launcher and its existing synthetic seed jobs. In each of two
cycles it checks owner readiness, OIDC discovery against the generated public
certificate, and the public browser metadata for the default realm. It adds a
marker to the MongoDB volume, checks that the wrong project and a stopped
foreign container sharing that volume are refused, and confirms the marker
remains. After removing the foreign test container and rechecking ownership,
it runs the pinned Backend reset script. The project containers, networks and
volumes must be gone and the active identity must have been archived. On
reseed, the marker must be absent and the same smoke must pass again.

The VM and private workspace are disposable even on test failure. This job
does not run Angular or the order-to-receipt browser suite; see the material
allocation job above for that evidence. It does not qualify destructive
reset on a retained operator host.

On failure, the hosted reset and SSH operator jobs report the launcher action
and exit status or timeout, public OIDC metadata presence, and a five-second
snapshot of allowlisted Preview container states, including nonzero init exits
and unhealthy running containers. The report omits raw launcher output, Docker
status text and metadata contents. These checkpoints indicate how far startup
got. The socket-free regression runs in Platform CI with `test_reset_preflight.py`.

## Source pin rollback

Use Platform [#63 at `d1678953684084c9f2af96b0529867e614a65363`](https://github.com/erp4us-org/erp4us-platform/tree/d1678953684084c9f2af96b0529867e614a65363)
if the candidate is unqualified or the source rehearsal needs to be rolled
back. The [second #63 runtime attempt](https://github.com/erp4us-org/erp4us-platform/actions/runs/47675555615/attempts/2)
passed all four hosted lanes on a PR tree identical to the #63 merge, with:

- Backend `76cd182b8c3c2760bdacae6dc863237ba7b89e9e`
- UI `b8695b3ddea6e731a251bd56b856bae416bbf0d8`
- SDK `4a70a6cd851de3d85a718b986c188ae4adea794f` from the Backend lock

For an in-progress #63 workspace, keep its existing pins and runbook. For a
new run, start from that Platform revision, using its runbook and a fresh workspace
and disposable stack. Do not mix pins or reuse candidate state. To restore the
pins on a newer branch, restore the scenario, runners and both runbooks
together, keep the SDK bundle gate and rerun all four hosted jobs. #63 proves
the v2 issued-line review; its pinned UI does not edit the draft date.

The earlier #46 source inputs are preserved in Platform
[`9013a037175e89ef9738d0479abc9279e45fb80d`](https://github.com/erp4us-org/erp4us-platform/tree/9013a037175e89ef9738d0479abc9279e45fb80d)
([#46 runtime evidence](https://github.com/erp4us-org/erp4us-platform/actions/runs/47592395190)).

| Lane | Backend | UI | SDK from Backend lock |
| --- | --- | --- | --- |
| Platform Compose rehearsal | `7b3542da1d2e4398f72553a64c78e19e5a080a42` | `27371f5a45aebc9d4c5ad3c9ba711f34f2977ffc` | `22a40011935fa0e6d8b0c04d86812ad3db9c18ae` |
| Material allocation, reset/reseed, operator entry | `771fe4fcf21a73ffab76887ab0de1a40af946d9a` | `c852d99310c256a5273e8166fcef16ce605837f2` | `22a40011935fa0e6d8b0c04d86812ad3db9c18ae` |

Use that Platform revision and a fresh disposable stack to reproduce #46.
Those Backend pins predate the SDK bundle gate, so use the matching Platform
runner from that revision.
