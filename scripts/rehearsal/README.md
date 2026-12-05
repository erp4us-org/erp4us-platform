# Pinned runtime rehearsal

On a disposable Linux host with local Docker, Buildx, Compose v2, Git, OpenSSL and Python 3, run:

```sh
bash scripts/rehearsal/runtime.sh
```

The runner fetches backend candidate `25f09bbabdee0be0c43333c34c549696082c9e05`
and checks that its Sales draft fixture matches Platform's imported #188 fixture.
It builds seven local owner images from that checkout and runs the **Platform**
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

The observer and live diagnostic browser checks use UI candidate
`76824c7552bf8956f318e6b4f42a4c6dce64c537`. After shutting down the
cross-service stack, the runner reuses the pinned Master Data build for a
separate `erpctl` signed installation proof with disposable keys.

The runner uses a unique project, temporary synthetic credentials, available
loopback ports and project-specific local image tags. The ports are selected
before Compose starts, so a concurrent process can still take one; retry if
Docker reports a port conflict. The exit trap removes project containers,
networks, volumes, tagged owner images and temporary files. The pinned Master
Data restore test cleans up its own separate project. Do not run this against
a shared or production daemon.

For static validation without container startup, use
`bash scripts/rehearsal/runtime.sh --check-config`. It verifies the backend
source pin, fixture parity and Compose models, and can use standalone Compose v2
(`docker-compose`) when the Docker CLI is absent.

The GitHub workflow runs the live rehearsal on a disposable hosted runner.
The candidate pins require a passing Platform rehearsal. This source-build
lane does not qualify published artifacts, production trust or OIDC sign-in.
