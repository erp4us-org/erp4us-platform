# Pinned runtime rehearsal

On a disposable Linux host with local Docker, Buildx, Compose v2, Git, OpenSSL and Python 3, run:

```sh
bash scripts/rehearsal/runtime.sh
```

[`scenario-v1.json`](scenario-v1.json) records the exact public backend and UI
commits, synthetic fixtures, seed commands and owner test entry points. The
runner checks both fetched commits against the inventory, checks that the
referenced source files exist and verifies that the pinned Sales draft fixture
matches Platform's imported #188 fixture. Update the inventory and the runner
together when changing a pin or the exercised scope.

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
`procurement_handoff.py` and `procurement_terms.py`. After explicit issuance,
the issuance test calls `procurement_supplier_confirmation.py` with the
synthetic supplier, purchase order and line identifiers from the issued batch.
The owner fixture checks the proposed EA quantity and delivery date, a
quantity difference, permission and scope denials, unmatched references,
ambiguous input and invalid dates or requests. The initial preview leaves
the confirmation at revision zero with no confirmed date.

The same issuance test then calls `apply_dates` from the owner suite. It
explicitly applies the reviewed date to one issued line with unchanged EA
quantity and checks permission and tenant/organization denials, mismatched
evidence, stale revisions and concurrent retries and updates. After restarting
Procurement, it verifies that the latest date persists, replay still returns
the original result, and the neighboring line and issued batch are unchanged.
This proof uses the Procurement HTTP API. The supplier confirmation browser
flow is tracked in [erp4us-ui#21](https://github.com/erp4us-org/erp4us-ui/issues/21).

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
checkouts, validates the inventory and fixture parity, and renders the Compose
models without starting containers or installing UI dependencies. It can use
standalone Compose v2 (`docker-compose`) when the Docker CLI is absent.
Run the validator's positive and negative checks with
`python3 -m unittest discover -s tests/integration -p test_rehearsal_scenario.py`.

The GitHub workflow runs the live rehearsal on a disposable hosted runner.
Changes require a passing hosted live rehearsal before merge. This source-build
lane does not qualify published artifacts, production trust or OIDC sign-in.
