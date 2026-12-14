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

## Populated classified catalog with scoped OIDC

The existing `rehearsal` job covers the
[joined catalog filter](https://github.com/erp4us-org/erp4us-platform/pull/178),
[Article assignment with historical readback](https://github.com/erp4us-org/erp4us-platform/pull/180),
[exact numeric and boolean facets](https://github.com/erp4us-org/erp4us-platform/issues/187),
and [reusable class authoring](https://github.com/erp4us-org/erp4us-platform/issues/189):

```sh
python3 -B scripts/rehearsal/classified_catalog.py
```

Use the pinned Workspace Node version, a fresh assigned Compose project and
unused loopback ports `4200`, `9443` and `18180`. `--check-config` validates
both seed and Preview Compose configurations without starting containers.
The live runner removes its containers and volumes on exit.

The [development source pins](classified_catalog.py) use
[Backend #492](https://github.com/erp4us-org/erp4us/pull/492) at `7269a058bfb1c5b594832034c6e101782b6b02d4`
and [Workspace #228](https://github.com/erp4us-org/erp4us-ui/pull/228) at
`dc737912ee055d4a371c11346b4478b9efd272bb`. The Workspace's pinned Article
owner lane uses the same Backend.
Two passes of the existing v1 Article and classification seeds run against
the same isolated Master Data store. The owner fixture verifies the
definitions, assignments and filters on each pass; Platform compares the
receipts for stable IDs and revisions, including the original `NM-SCREW`.
A second published screw class revision adds optional bounded integer,
bounded decimal, boolean and spare-count slots. The original text/enum
catalog checks still use class revision 1 via the Article's pinned class
link. The same seed publishes a motor inspection class and assigns its
lower-bound, upper-bound and unrecorded inspection examples.

Master Data then switches from the synthetic seed issuer to the qualified
Keycloak image and its disposable Preview realm. The catalog reader has
`master-data.classification.read` and `master-data.article.read` in NovaMotion;
the comparison actor has only Article read in the same scope. The browser
opens the scoped class revision through Workspace and checks the optional
text thread and required material enumeration. Through the same proxy, the
owner catalog returns exactly the two M8 screws; the unknown-thread Article
still matches stainless steel and has no nominal thread in its assignment.
In the browser, `M8` plus `Stainless steel` must render only `NM-SCREW`,
excluding the brass and unknown-thread Articles. The result link opens the
Article detail in the original scope. The combined lookup with ` m8 ` returns
a successful empty page. The class, single-filter and combined reads must
deny a wrong tenant, a wrong organization, and the same-scope Article-only
actor who can still read ordinary Article detail.

The Keycloak reader searches the motor class in Workspace for an exact decimal
and for the conjunction of integer zero, exact mass in G and boolean false.
The decimals `9007199254740993.000001` and `9007199254740993.000002` stay distinct.
The owner queries check both inclusive endpoints and confirm that the optional
unrecorded count and inspection do not match zero or false, even on a motor
with matching mass. The typed combined query is denied for an independent
wrong tenant, wrong organization and the same-scope Article-only actor.

The Keycloak catalog steward has Article read and classification read, assign
and define in NovaMotion. The steward reviews and applies a correction to
`NM-SCREW` with text, enum, integer zero, an exact decimal in G, explicit false
and an omitted optional integer. Review leaves the owner unchanged; Apply
appends one assignment revision. The steward reopens the exact assignment and
finds the corrected fastener through the same typed conjunction. Master Data
rejects an incompatible unit and nominal values outside the inclusive bounds
without appending a revision. The steward also uses the supported Workspace
review and apply flow to publish and reopen a reusable bounded decimal
definition. The bounded definitions constrain assignment authoring; the
catalog filters are exact equalities.

From the signed-in, scoped Article classes catalog, the steward opens the
composer and selects existing bounded integer and decimal definitions. The
test checks the reviewed payload and absence of owner writes until explicit
publication, then opens the exact revision 1. A separate synthetic Article
is assigned to that revision through the owner API using the same real
steward session. From the exact class page the steward composes revision 2:
the integer becomes optional and the optional decimal is replaced with a
required boolean. Scope, payload, immutable history and continued pinning to
revision 1 are checked. The steward cannot publish in a foreign tenant or
organization. Direct authoring links across sign-in are separate acceptance
work tracked by [Workspace #229](https://github.com/erp4us-org/erp4us-ui/issues/229)
and [#230](https://github.com/erp4us-org/erp4us-ui/pull/230).

After restarting Master Data with the same store, the reader signs in at the
original assignment bookmark, sees its original class and values, then
reopens the saved typed revision. The reader has no edit control, and the
owner denies the reader's next-revision write and wrong-scope reads. The
reader also verifies both authored class revisions and follows the exact
revision 1 link from the independent Article's persisted assignment. The
reader has no successor control and cannot publish revision 3. This source
rehearsal uses a loopback Workspace development server, real Keycloak
and the Master Data owner. It does not establish stock or price facts or
acceptance of installed Alpha.3 artifacts.

## NovaMotion dataset and execution profile

The existing real-OIDC `material-allocation` job exercises the NovaMotion
dataset ([Platform #132][scale]) and the joined Workspace Article search
([Platform #134][joined-search]). On its disposable runner:

```sh
python3 scripts/rehearsal/material_allocation.py --qualified-identity \
  --supplier-quote --configured-units --saved-offers \
  --seed-profile scripts/rehearsal/seed-profile-v1.json --article-search
```

Replace `--qualified-identity` with `--check-config` to validate configuration
without starting the stack. For a live run use a fresh, assigned Compose project
and unused loopback ports. The runner removes its project volumes on exit.
Omit `--article-search` to restore the #133 seed and execution rehearsal with
Backend `4a7eb325629614b10dfb9e29c8c8030b67da993a` and UI
`c4f841a433677f33aba4a400e8be2d37067f73e8`. Also omit `--seed-profile` to restore
the previous allocation-only execution coverage. The `runtime.sh` inventory and
the Alpha.2 runtime pins are separate.

The versioned file supplies the owner profile and *expected* counts. NovaMotion v1
has fixed owner commands (`manufacturing-seed`, `master-data-seed`,
`inventory-seed`, `master-data-catalog-seed`) without scale switches. The
profile asserts one observed tenant/organization pair, three customers, four
suppliers, 15 Articles and two sellable products. The owner lists must be complete
within their 50-row page. Two passes in the same project compare the returned
records, IDs, revisions and BOM trees; products and components must resolve
to the seeded Articles by SKU and name. The commission service stays an
Article without a manufacturing workflow. The production actor must receive
`403` when either the tenant or the organization selector is changed. The
observed company count is scoped to the seeded directory; it is not an
installation-wide company enumeration.

The same browser order for the seeded Atlas customer and Vectordrive supplier
continues through reservation/shortages, approvals and local issuance, real
partial receipt and lost-reply recovery, three production runs and one
ship-complete dispatch of ten. The pinned owner walkthroughs drive these
operations, and the pinned owner Inventory reconciliation checks seven receipt
lots, five closed received lines, three production postings, one stock dispatch
and the final balances and holds. These are isolated execution-proof builds
with their own roles; ordinary Preview doesn't expose all these stages. The
transaction is created through the browser, so its IDs are generated by the
owners. The [Backend #311 scenario][order-seed] separately proves same-stack
transaction-seed replay using deterministic command/order IDs. This profile
replays the master-data and opening-stock seeds before the order.

Job logs report elapsed wall time per seed service on each pass (including
Compose/container startup), five exact SKU lookup samples through the loopback
proxy, and a best-effort per-container CPU/memory sample after replay. These are
bounded dataset observations, without thresholds, load or typo-tolerance claims.
The [PR][profile-pr] records which observations were actually executed.

### Joined legacy material-plan bookmark and Workspace Article search

`--article-search` selects the exact owner revisions in `material_allocation.py`
for the joined v1 run. During execution, the existing [UI #180 bookmark
scenario](https://github.com/erp4us-org/erp4us-ui/pull/180) follows **Open saved
material plan** from the reservation for the same confirmed `NM-1000/A` line.
The link and the return from Keycloak after refresh must reopen the same saved
plan with only its scoped Inventory GET. The joined probe compares both
owner responses and checks the `NM-ENDPLATE` row: **20 requested / 8 reserved /
12 uncovered EA** at netting time. Inventory must return an empty `403` when
either the tenant or the organization selector is changed. The snapshot does
not describe current availability. The v2 Automation confirmation and HTTPS
Procurement bookmark run in their separate profile; Automation execution
remains with [Backend #429](https://github.com/erp4us-org/erp4us/issues/429).

After the execution phase, the runner keeps the v1 store and uses the
reviewed ordinary Preview profile for [Backend #395][search-owner] and
[UI #154][search-ui] Article search:
Workspace on `http://127.0.0.1:4200`, real Keycloak OIDC over HTTPS on
`https://127.0.0.1:9443`, and the existing exact same-origin Registry route and
HEAD marker. Only the disposable public metadata enables `workspaceArticleSearch`.
Registry forwards the bearer to real Master Data without a configured model.
The Execution profile deliberately ignores the flag. The pinned UI accepts
only the reviewed HTTP loopback origin for this opt-in; its HTTPS Workspace
metadata rejects preview fields. An end-to-end HTTPS Workspace origin would
need explicit UI-owner support for an isolated HTTPS opt-in with a matching
OIDC redirect and trusted ingress marker.

At the 15-Article checkpoint the test prints five elapsed times from browser
submission to the rendered ordered result: `NM-MOTOR`, `Servo motro` (a
transposition in the actual seeded name `Servo motor`), and `NM-MOT`. It checks
a complete no-match, invalid queries and no fallback to classic lookups. A
second synthetic Preview grant allows scope selection but has no Article
permission. The browser switches scopes with a genuine answer held in transit;
that answer must not render. Separate calls assert `403` for foreign tenant,
foreign organization and missing Article permission at Registry and Master
Data. Finally, 11 separately registered prefix fixtures make the real
10-result bound observable. The exact SKU must rank first and its detail read
must wait for explicit link activation. The extra rows are disposable test
data, excluded from the v1 samples.

These are source-rehearsal samples, not scale or load benchmarks. Use the
existing `material-allocation` job logs for the measured values at the tested
Platform revision. The v1 execution proof stays bound to its original
organization, warehouse and EA quantities and remains ship-complete only.

### NovaMotion v2 development catalogs (#200)

Run from the Platform root on a disposable Linux amd64 host with Docker
Compose, the pinned Rust/Node toolchain and Playwright's Chromium system
dependencies (the runner invokes `playwright install-deps`). Use the assigned
`COMPOSE_PROJECT_NAME` if provided; it must start empty. Set `TMPDIR` to a
writable temporary directory with room for source and build downloads.

```sh
python3 scripts/rehearsal/material_allocation.py --qualified-identity --company-profile quick
python3 scripts/rehearsal/material_allocation.py --qualified-identity --company-profile rich --company-reference
```

| Profile | Companies | Articles | Customers | Suppliers |
|---|---:|---:|---:|---:|
| `quick` | 6 | 48 (8 each) | 24 | 24 |
| `rich` | 6 | 10,000 (1,667 in the first four; 1,666 in the last two) | 300 | 150 |

`quick` reduces seeding and paginated reads; initial image, Registry and
browser setup still runs. Replace `--qualified-identity` with `--check-config`
to verify the Compose models without starting containers. The existing
`v2-catalogs-reference` CI lane runs `rich` with the Automation reference.

Both sizes use the [same development family descriptions](novamotion-development-families.json)
in a temporary checkout of the pinned Backend. Its v2 generator accepts four
Article families per company and creates numbered series; these are catalog
descriptions, with no taxonomy or classification assignments. The overlay
changes only the embedded manifest's family descriptions. The owner generates
the same company scopes, IDs, SKUs and partner codes in both profiles.
Partner names and market profiles are the owner's deterministic synthetic data.
Goods use registered `EA` unit roles; Services has `H` but no stock roles.

The automated journey uses these business keys, which later browser tests
can also reuse:

1. Select **NovaMotion Automation** (scope prefix `feb9ba8d`) and search
   `motor`: `NM2-AUT-00003` is **Motor mit Haltebremse für Hubachsen**.
   In **NovaMotion Components USA** (`e78c408d`), the same query finds
   `NM2-USA-00003`, **Washdown motor with stainless housing**. The pinned
   Workspace selector still shows UUID prefixes; named selection and the
   browse/edit UX depend on [UI #234][development-ui] and [Backend #518][development-owner].
2. Browse customers or suppliers, search by displayed name or code, and
   reopen the scoped profile. For example, `NM2-AUT-CUSTOMER-002` is
   **Alder Bridge Packaging Systems GmbH**. Switching company clears the
   result; a partner ID from another company is unreadable in the new scope.
3. The five goods companies each get four real supplier bindings and
   configured-unit quote drafts. In Automation, `NM2-AUT-Q-00001` links
   `NM2-AUT-00001` to `NM2-AUT-SUPPLIER`; the owner validates the terms and
   saves the calculation. The manual purchase draft bookmark proof creates
   a separate Trading draft through Procurement.
4. With `--company-reference`, Manufacturing authors BOM `NM2-AUT-00002/A`,
   its existing seed sets the price, and Sales saves and confirms a three-unit
   order for `NM2-AUT-CUSTOMER-002`. A requirements preview resolves six
   units of the component. See the [Automation reference](#automation-v2-reference-authored-bom-and-priced-customer-order).

The rehearsal verifies paginated counts and scoped identities, name search
and detail readback, denied scopes, supplier/Article references, and
unchanged catalog and quote receipts after seed replay and owner restart.
Job logs include seed/replay wall time and representative search-to-render
latencies at the actual profile size; these are samples rather than an SLA.
The runner starts with empty project resources and ends with
`docker compose down --volumes`; each full rerun uses fresh stores. Within
a run the same-store replay checks idempotency. Shrinking a seeded profile
does not delete data: reset the disposable volumes to change sizes.

The owner quote path supports specific draft IDs and supplier references;
bulk quotes, price tiers and issued purchase documents are outside that path.
The pinned Automation path ends at requirements preview: the Inventory
execution fixture does not provide a warehouse or available stock in this
scope, so no saved plan, reservation, receipt, dispatch, delivery, invoice or
transaction history is seeded. [Backend #152][owner-scale] tracks the wider
scenario. These are development source fixtures.

### Six-company v2 catalog, Workspace browsing and saved quote sample

On a disposable Linux amd64 host with Docker bind mounts and the same toolchain
as the v1 run, opt in to a fresh catalog-only project:

```sh
python3 scripts/rehearsal/material_allocation.py --qualified-identity --company-catalogs
python3 scripts/rehearsal/material_allocation.py --qualified-identity --company-catalogs 10000
```

The default is **120 v2 Articles** (20 per company). The second command requests
**10,000 v2 Articles** (1,667 in each of the first four companies, 1,666 in
each of the last two). Both commands request **500 customers** and **250
suppliers** across six companies using [the owner's seed options][seed-v2-owner].
The owner quote driver seeds **20 supplier bindings and 20 saved configured-unit
drafts** (four per goods company; fewer if the request has under 24 Articles).
`--check-config` in place of `--qualified-identity` validates the synthetic,
loopback OIDC and HTTPS identity Compose models without starting services. Use the assigned
`COMPOSE_PROJECT_NAME` if provided; it must start empty, and ports 4200, 9443,
14201, 18180 and 18194 must be free on loopback.

The development and original catalog runs use the same source pair, pinned
in [`novamotion_v2.py`](novamotion_v2.py): [Backend #422 main CI][v2-backend-ci]
and [UI #176][v2-ui] with [main UI CI][partner-ui-ci] and
[main pinned backend compatibility][partner-ui-compatibility]. The local Master Data image supplies
both the API and the catalog seed binary. The pinned Backend quote driver
imports supplier bindings and previews, saves and reads the sample through
Master Data and Procurement under temporary synthetic write grants. It checks
the expected keys are absent initially, then compares per-company quote and
binding counts and receipt digests on replay in the same store. These counts
cover the sampled keys; there is no general quote-draft list for this path.

Both owners are then recreated with the real local Keycloak issuer and the same
Mongo volume. The disposable Keycloak production subject receives catalog
reads in all six manifest organizations and quote-draft reads in goods
companies. The pinned UI displays `tenant prefix /
organization prefix` for these memberships; the [scope label implementation][scope-label]
only names the legacy NovaMotion scope. The test maps names to those verified
choices using the pinned owner manifest, without changing UI runtime code.

The browser uses real OIDC and paginates Master Data in all six verified
scopes. The test compares catalog contents and IDs after a same-store replay,
then exercises the existing Article search and opens the last seeded SKU in
each company. Workspace's **Browse customers** and **Browse suppliers** actions
still send owner role and cursor parameters. For each role, the test identifies
a partner absent from the first browse page. Both **Find customer/supplier** in
Workspace and **Search partners** in the classic catalog send the verified
scope, role and bounded query to Master Data's `POST /v1/partners:search`.
They return the same owner summary and open the same scope-bound profile.
Catalog and profile links carry the tenant, organization and role. Browser
Back and the profile breadcrumb restore the first browse page for that role
without replaying the search or reusing its pagination cursor. The browser
opens catalog and profile bookmarks directly and reloads the profile through
Keycloak SSO. A link targeting a different granted scope issues no partner
owner request until the operator explicitly selects that scope.
The model-off Registry endpoint independently returns the same owner evidence.
The test checks bounded prefix results, explicit no match for the wrong role,
clearing the old query and results after a company switch, and no match on a
fresh search from the new company. The known partner ID returns `404` there,
and search returns `403` for a foreign tenant or ungranted organization. The OIDC bearer
also reads one saved draft per goods company from Procurement, with `404` in
another granted goods company and `403` in Services.

The Article checks still cover cross-company isolation, foreign tenant and
ungranted organization denial, and clearing old results on scope change.
NovaMotion Services uses the seeded `H` unit and has no stock-unit roles on
its sampled Article. No Inventory, warehouse, broker or worker runs. Registry
serves model-off Article search through the HTTP loopback Workspace origin;
Keycloak uses local HTTPS.

The same project then runs the [manual draft bookmark proof][manual-bookmark].
It retains the owner stores and uses a separate disposable Keycloak realm and
an HTTPS Workspace at loopback-only `.localhost` names. The HTTPS Workspace
uses port 14201 so the earlier HTTP listener on 4200 cannot block its startup.
This runs the UI's HTTPS OIDC profile with its exact callback, independently
of the loopback-only search flags. The browser accepts the local fixture
certificate; this is not production certificate or ingress qualification.
The Trading buyer uses the supported Procurement command to save one manual
draft at revision 1. The 20 configured-unit supplier quote drafts use a
different owner record type and cannot back `/purchase-drafts/:id`; their
checks still run first.

The browser opens the scoped URL directly and reloads it. Each navigation
returns through Keycloak to the exact bookmark, stays in the default scope,
and makes no Procurement request until Trading is selected. Each resulting
GET returns the exact saved owner receipt and renders the draft. Selecting
Timber clears the result; a Timber-scoped bookmark is rejected before a
browser owner call, and a direct Procurement GET under that scope returns
`403`. The browser request log allows only the two expected Procurement GETs
and the final owner read confirms the revision and contents did not change.
The runner tears down the project and volumes. The v1 rehearsal retains its
own pins, identity, data and checks; exact workers remain a separate proof.

Job logs record the exact input pins, observed per-company counts and catalog
and quote receipt digests, measured seed/replay timings, Article and partner
search-to-render samples and best-effort running-container CPU/memory. Partner
samples measure submit to rendered results for each entry point on the same
synthetic dataset; they do not establish a latency target. The expanded result is
joined evidence only when the exact Platform rehearsal passes. The previous
[Platform Article-only scale lane][previous-scale], the [Backend native
10,000-Article run][seed-v2], the [Backend expanded partner and quote
proof][seed-v2-owner], the [UI partner proof][seed-v2-ui] and the v1 reference
execution establish separate scopes. The sample does not cover bulk quotes,
issued documents, stock or multi-company transaction history
([erp4us#152][owner-scale]).

### Automation v2 reference: authored BOM and priced customer order

```sh
python3 scripts/rehearsal/material_allocation.py --qualified-identity --company-catalogs --company-reference
```

This opt-in extends the same v2 seed, replay and OIDC checks. It requires at
least seven Articles (two in Automation) and two additional free loopback ports,
18190 and 18192. It starts Manufacturing and Sales after the transition to
Keycloak. The disposable `production` account receives BOM create, planning
read and Sales draft create/read/confirm grants only in **NovaMotion Automation**.

The test uses the seeded EA Article `NM2-AUT-00002` as output and the seeded EA
Article `NM2-AUT-00001` as a component. The earlier Procurement read checks
that the saved sample `NM2-AUT-Q-00001` links that component to the seeded
supplier `NM2-AUT-SUPPLIER`. The Sales probe uses `NM2-AUT-CUSTOMER-002`,
which has a seeded EUR customer profile. No BOM is seeded for v2. The test
authors revision `A` through `POST /v1/manufacturing/bom-revisions`, checks
that a repeated create conflicts and the stored revision is unchanged, and
verifies that three lifts require six actuators through
`POST /v1/manufacturing/requirements:preview`. The same bearer has catalog
access in Timber but is denied the reference commands there.

BOM authoring alone still leaves the Manufacturing product list empty: Sales
rejects the unpriced line with `422` and a read of its order ID returns `404`.
The runner then invokes Manufacturing's opt-in
`seed-preview-automation-product` command in the existing Compose project. The
owner registers `NM2-AUT-00002/A` from the saved BOM at EUR 1,290.00 per EA.
Using the real OIDC bearer, Sales saves and reads back the same customer
profile, quantity of 3 EA and EUR 3,870.00 total. The rehearsal replays the
price command and draft request in the same store and checks the unchanged
BOM, price and order; a changed command for the same order ID returns `409`.

The test confirms revision 1 explicitly and checks the persisted revision-2
receipt, confirmation event ID and unchanged commercial snapshot. An exact
confirmation replay returns the same receipt, a different command conflicts,
and the scoped list contains one order. Timber denies the price read, BOM
operations, Sales create/read/confirm and requirements preview. The Sales
proof uses real owner HTTP with the browser's Keycloak bearer. [UI #178][sales-bookmark-ui]
is outside these checks because its [exact main compatibility run][sales-bookmark-compatibility]
reported a failed job; the selected UI pin retains the manual purchase draft bookmark.

Manufacturing previews six EA of the component using the confirmed line's
SKU, revision and quantity. The first downstream gap is Inventory admitting
that confirmation for reservation in Automation: the pinned
[execution warehouse check][v2-inventory-scope] only accepts the legacy
NovaMotion organization and warehouse. The preview is a calculation; it
does not reserve stock, persist a material plan or establish event delivery.
The existing v1 reference still exercises downstream stages in the legacy
scope. The v2 rehearsal does not activate the internal exact path.

#### Optional linked histories (#202)

Run on the same disposable local daemon and isolated Compose project as the
catalog rehearsal. The launcher tears down the project and volumes on exit.
Start with the small profile before trying the rich profile:

```sh
python3 -B scripts/rehearsal/material_allocation.py --qualified-identity --company-history
python3 -B scripts/rehearsal/material_allocation.py --qualified-identity --company-history rich
```

`--company-history` adds the Automation reference and defaults to the quick
catalog: 2 confirmed Sales orders and 2 single-line purchase **drafts** in
Automation, and 5 authored BOMs (one in each goods company). The rich history
uses the rich catalog: 1,000 confirmed Sales orders, 1,000 manual drafts and
500 BOMs (100 per goods company). The Service company keeps its catalog but
has no BOM history. `--company-profile rich --company-history quick` combines
the large catalog with the small workflow in the existing v2 CI lane.
`--check-config --company-history [rich]` renders Compose without starting it.
The catalog-only and original `--company-reference` commands remain available.
For hosted repeat measurements, manually dispatch **Pinned runtime rehearsal**
on a ref containing this option. With default inputs it runs the rich history
and warehouse extension in the existing matrix; it does not cancel the
required pull request run, which keeps its quick history and original v1 proof.

The browser signs in with the disposable Preview realm and uses that bearer
with explicit tenant and organization selectors for owner HTTP requests:

1. Read the scoped catalog, supplier directory and configured-unit quote
   sample. Use the first component SKU (`…-00001`) and every fourth output
   starting at `…-00002`, so each output is a series from the same Article
   family. Author and read revision `A`; preview one output unit to reconcile
   each stored BOM to 2 EA of the scoped component.
2. In Automation, save and confirm orders for the one priced product. Cycle
   through the seeded EUR customers and quantities 3–7 EA, checking the line,
   EUR 1,290.00 unit price, totals and unique confirmation events. Preview the
   confirmed line to calculate its exact gross requirement (6–14 component EA).
3. Use that result to save a **non-binding** Procurement manual draft in
   Automation. The order and line IDs and BOM pin are included in its
   description; the owner snapshots the scoped supplier already verified by
   the quote sample. The draft does not copy quote prices or imply that stock
   was checked. Read the draft by ID and reconcile its quantity and unit.
4. Replay the same commands and compare receipts; try a changed draft command
   with the same ID and require a conflict. With authorized read access in
   Timber, verify that Automation IDs are absent, and verify an unauthorized
   tenant selector is denied. Restart the three owners and read the same BOMs,
   Sales orders and drafts; preview the same quantities again. Sales pagination
   must contain exactly the expected confirmed orders.

Order, confirmation, purchase-draft and draft-command UUIDs are derived from
the company UUID and `novamotion-history-v1:<kind>:<ordinal>` (UUIDv5).
Owner-generated line/event IDs and times are checked for retention within
the same store. Each phase logs observed counts, reconciled EA totals and
elapsed time; restart time is separate. Draft and BOM counts come from reads
by their expected keys because those owner routes have no list endpoint.

The [hosted rich run on `6f7daeb`][rich-history-evidence] observed 500 BOMs
in five companies and 1,000 confirmed Sales orders with 1,000 lines and 1,000
manual purchase drafts in Automation. It reconciled 5,000 ordered finished
EA and 10,000 component EA requested and drafted. Seed took 28.84 s, replay
19.89 s, owner restart 23.05 s and the unchanged post-restart readback
10.63 s. The rich run recorded zero issued purchases, production orders and
stock movements; its manual drafts do not count toward the 2,000-purchase
target.

##### Owner boundaries

The v2 business source is `9b29b9c91b46829f8bb5290bfe1bcfa93af58235`.
Manufacturing can author and read scoped BOM revisions and calculate gross
requirements from company Articles. Sales can persist and confirm single-line
orders, but its [customer snapshot][history-sales] requires EUR, and Manufacturing's
only [v2 priced-product seed][history-price] is restricted to Automation's `NM2-AUT-00002/A`. An
authored BOM in a second company does not make that product orderable.

The configured-unit quote samples bind a real supplier to the component
Article. A Procurement manual draft can preserve a supplier and requested
quantity, but its owner has no Sales, BOM or plan foreign key and no path
into [planned purchase issuance][history-purchasing]. A manually requested gross quantity is not
an Inventory shortage. The [pinned Inventory gate][v2-inventory-scope] still
prevents the v2 catalog project from handing a confirmed order to a saved
stock plan. Scaling that path needs an Inventory owner contract for scoped
warehouse and plan admission, followed by Procurement issuance against the
saved shortage and receipt, then Manufacturing release/completion and
Inventory posting against the same plan. See [Inventory #24][history-inventory]
and [Procurement #23][history-purchasing]. No v2 purchase issue, receipt,
production run or stock movement follows from the manual drafts.

For the narrower downstream reference, run
[`automation_receiving.py --qualified-identity`](#scoped-automation-receiving-production-and-dispatch-over-v1-with-real-oidc).
It exercises actual plan, purchase, receipt, manufacturing and dispatch
owners on `15d8f1a6f2807fc3da84693fff93729c76da95ec` in a separate,
exclusive proof project. Its admitted Automation order and warehouse
fixture are fixed; its owner receipts are not part of the v2 catalog history
or evidence of scaled multi-company processing.

##### Warehouse adoption and Inventory journal after scoped Automation execution

```sh
python3 -B scripts/rehearsal/automation_receiving.py --check-config --warehouse-history
python3 -B scripts/rehearsal/automation_receiving.py --qualified-identity --warehouse-history
```

This development-only option uses the [Backend #529 merge][warehouse-source]
with the same qualified Keycloak and Workspace sources as the v1 run. It
provisions the additional layout indexes through `inventory provision-warehouse`
and runs the existing broker-backed Automation journey: the confirmed
3 EA Sales line needs 6 EA of the component; the real stock plan holds
2 EA from opening stock and leaves 4 EA uncovered. The plan-backed purchase
is issued and received in lots of 1 and 3 EA. Manufacturing consumes 6 EA
and posts 3 EA for the original line; dispatch clears that finished hold.
The owner fixture checks command and message replay. The launcher reports
observed counts and timing for the single Automation order.

Read the saved material plan at
`GET /v1/inventory/reservations/{order_id}/{line_id}/material-plan` with the
scoped allocator. Its ID, order and line must match the dispatch callback;
its warehouse UUID must match the production posting and the admitted
fixture warehouse. The explicit co-serving boundary is then
`GET /v1/inventory/warehouses/a295097f-937a-4fcb-99c8-6bf86ca3ad98/stock?sku=NM2-AUT-00001`:
the Automation proof role returns `404` because [its router omits the
warehouse API][warehouse-routing]. After the proof restores normal Inventory
against the same store, the Automation allocator adopts that same warehouse
as `NM2-AUT-EXECUTION`. Follow the public `stock-movements` cursor and
reconcile the six recorded postings: one opening, two receipts tied to the
plan and posted receipt IDs, two production rows tied to the plan and
production posting, and one dispatch tied to the saved Sales posting.
Both pool balances reconcile to zero; `GENERAL` has no observed stock.
Duplicate creation (`409`) and restart leave the layout, journal and stock
readback unchanged. Wrong company and tenant are denied.

The Automation order consumes and ships all its stock. To demonstrate a
transfer without inventing inventory, the separate legacy organization uses
2 EA from its existing `NM-2000/A` free pool. It adopts the legacy warehouse
as `NM-LEGACY-EXECUTION`, puts stock away into `GENERAL`, transfers it to
`TRANSFER`, reverses that transfer and returns the stock to the pool. The
four location postings use UUIDv5 command keys derived from the warehouse
and `NM-LEGACY-TRANSFER`. The owner journal must preserve endpoints, actor,
business reference and reversal linkage, with zero warehouse delta. Exact
replay and a changed-intent conflict must preserve balances; the transfer
and reversal also replay unchanged after restart. These four legacy
postings are separate from the six Automation journal entries.

The opt-in warehouse run reads the confirmed Sales line, its saved plan,
the issued Procurement batch and final receipt status, Manufacturing's
completion and Sales' shipped dispatch together. It verifies the plan and
order/line identifiers, that both received lots close the same purchase
line at 4 EA, and that those 4 EA plus 2 opening EA reconcile with the
6 EA consumed to make the 3 EA shipped. The four owner APIs restart
against the same stores; the linked records, balances and scoped journals
must read back identically. The driver reports actual counts and wall time
for this bounded posted sample. It uses the existing qualified owner
journey independently of the located source Workspace.

Adoption reads and labels the warehouse selected by the saved plan. Scaling
issued purchases, production orders and stock movements beyond this
reference needs settlement and receipt routing for the general located
admissions described below. The legacy execution proof still uses its
[fixed warehouse][warehouse-admission] and [product pin][warehouse-product].
The two profiles use separate disposable stores. The execution
proof replays its saved order and command IDs in the same store; the
upstream driver generates new execution IDs in a fresh store. The warehouse
adoption keeps the fixed Automation warehouse UUID and stable code.
This option does not change the default v1 or v2 pins.

For the numbered Procurement → receipts → stock journal journey on the
reviewed source candidates, run:

```sh
python3 -B scripts/rehearsal/automation_receiving.py --qualified-identity \
  --warehouse-history --numbered-purchase
```

In the existing manual **Pinned runtime rehearsal**, select
`numbered_purchase=true` by itself to run this variant of the receiving lane.
The run follows one Automation purchase for 4 EA. The receipt observation is
unknown at issue. After the first lot, look up the same `PO-…` in **Purchase
orders**, open the numbered result, and follow **Order provenance → Open
issued batch** to the receipt checkpoint (1 EA received, 3 EA open).
The signed-in browser repeats the lookup and checks the same link at full
receipt (4 EA received, 0 EA open). Procurement reads by UUID and exact number
must agree at all three checkpoints. Wrong tenant, wrong organization and a
receiver without the required read grants are denied.

The warehouse API becomes available again when the fixture restores standard
Inventory. The runner reads the scoped, paginated journal for the warehouse
selected by the saved plan. It joins each lot to one `purchase-receipt` row by
the owner's **plan ID and receipt ID**, reconciling +1 and +3 EA in sequence.
The journal does not store a PO number; the issued batch and receipt command
responses provide that link. Journal reads also deny the foreign tenant,
foreign organization and ungranted receiver. After receipt redelivery and
restart of the four owners, the same SO number, PO number, frozen order,
receipt projection, stock and journal must read back unchanged.

The `NovaMotion numbered purchase and stock history:` log line contains the
owner references, scoped journal path, receipt statuses and journal rows,
observed counts, and restart/readback time. It is emitted only after the joined
checks pass. This run cleans up its project on exit. It uses the existing
unlocated Automation fixture in a separate store from the quick and rich
Workspace profiles below; it does not post receipts for located quotation
lines.

#### Source-development Workspace: quick start and rich rehearsal

One command starts a disposable stack, rehearses global search, BOM Explorer
and the quick linked history through real Preview Keycloak, and leaves the
Workspace open for development. This source-only profile uses Backend
[`a91b68f61fd427b12da7fd1ae2ac487b7236c6af`][source-workspace-backend] and UI
[`def04d94541590db4ea13f2b89af123d0371f9d0`][source-workspace-ui]
([Extended Search][extended-search-ui], [BOM Explorer][bom-explorer-ui]).
The existing Backend pin retains the quotation and located admission owners.
Its Manufacturing v1.1 contract is identical to the contract at the
[BOM Explorer owner check's pin][bom-explorer-backend]. Its Master Data
owner serves the paged Article search and combined catalog filter.

```sh
python3 -B scripts/rehearsal/material_allocation.py --qualified-identity \
  --source-workspace "$PWD/.sortie/novamotion-workspace" --serve
```

Run on an isolated local Docker daemon with Node and Chromium system
dependencies available. The launcher uses the current `COMPOSE_PROJECT_NAME`
when supplied, refuses an existing project, and requires the Workspace
(`4200`), Keycloak (`9443`) and owner loopback ports (`18180`, `18190`,
`18192`, `18193`, `18194`) to be free. It uses `$TMPDIR` for source checkouts and npm
and Chromium downloads. For Compose-only validation, omit `--serve` and
substitute `--check-config` for `--qualified-identity`. After readback `--serve`
starts the source Workspace at
`http://127.0.0.1:4200/local-access` and prints the path to the disposable
Preview login file. Use the `production` account from that fixture.
Ctrl-C stops the local session and removes the project volumes. Re-running the
command starts a fresh fixture; the seed already checks same-store replay and
owner restart before serving.

| Source profile | v2 Articles / customers / suppliers | v2 BOMs | Automation confirmed orders / manual drafts | Located admissions |
| --- | ---: | ---: | ---: | ---: |
| Quick (default) | 48 / 24 / 24 | 5 | 3 / 3 | 3 Automation + 3 legacy |
| Rich (`--company-history rich`) | 10,000 / 300 / 150 | 500 | 1,000 / 1,000 | 100 Automation + 3 legacy |

These are fixture expectations; the run prints the observed counts, quantities
and elapsed times for seed, replay and restart readback. A cold start builds
the same pinned owners in both profiles. Omit `--serve` for a run that cleans up
after verification, or add `--company-history rich` to load the larger fixture.

**Search → BOM Explorer.** Select the legacy NovaMotion company (scope
prefix `3e793fb5`; use the verified `Scope N` label printed by the run when
names are absent). In the single global field, enter `motor`, open **Show all
results → Articles**, apply **Lifecycle: Active**, and open `MOTOR` (**Servo
motor**). Follow **Where used** to the released `MACHINE-A/A`, open **Gross
structure**, and calculate for 10 pieces: 20 EA of `MOTOR` and 360 EA of
`SCREW-M8`. Expand `DRIVE/A`, inspect `SCREW-M8`, and open its **Where used**
view. **Top level** shows 36 EA in `MACHINE-A/A` across three paths and 24 EA
in `MACHINE-B/A` across two paths. The pinned Backend's
[`machine_structures` fixture][bom-design-fixture] creates seven Articles
and five released designs through the real owners in the existing legacy
scope during synthetic seeding. Both owners are recreated with real Keycloak
identity before browser reads. This is gross design demand; it does not
deduct stock or report actual consumption.

The test checks the matching bookmark loses its evidence when switching to
Automation, where the revision is absent and the motor usage list is empty.
The Article-only `auditor` can still open `MOTOR` in the same legacy scope;
the BOM link is absent and Manufacturing returns `403` for revision and
where-used reads. Screenshots `10-extended-motor-search.png`,
`11-machine-a-gross.png` and `12-screw-where-used.png` are captured after login.

**Linked history.** Select the verified Automation scope to look up the
printed sample `SO-…` in **Sales orders**.
The source run reads the [Sales order directory][sales-directory]
by technical ID and reconciles each result with the frozen confirmed Sales
snapshot. The retrieved `SO-…` number links each manual draft description
to its Sales line; owner commands still take technical IDs. The test checks
exact number lookup, foreign scopes, uniqueness within each issuing
organization, and unchanged directory results after replay and restart.
By default, two of those orders start as real Sales quotations. Use
`--quotation-history rich` to select the rich profile and use the quotation
lifecycle for all 999 eligible orders. The first order is the existing directly
confirmed reference. Quotation
IDs, conversion commands and Sales order IDs are company-scoped UUIDv5 business
keys. The owner issues the `SQ-…` number, records the customer decision and
converts the accepted snapshot into a draft with a distinct order line. Sales
confirms it and assigns the `SO-…` number through its existing command.
The [owner's priced fixture][priced-product-seed] is scoped to Automation
`NM2-AUT-00002/A`; the other goods companies retain their existing BOM history.
The required commercial evidence is the original customer, SKU/revision,
quantity, EUR price and total, plus the frozen quotation reference on the
confirmed Sales snapshot. The exact conversion command returns the original
draft; stale acceptance and changed conversion conflict. Sales and Procurement
readback must agree across replay and restart. The manual purchase draft's
description records the SQ, SO and Sales line references, and the draft
quantity matches the owner BOM preview. The issued purchase directory must
remain empty in this profile. The run log reports observed conversions, order
lines, draft counts, quantities and phase durations. The signed-in browser
looks up the converted order by its SO number, captures `09-converted-sales-order.png`
and checks that the same number is absent in the neighboring company.

In a fresh session the test also compares every name-sorted `motor` result
page in Extended Search against the seeded Automation catalog, opens the
last result, renames that Article and verifies the saved revision through
Master Data readback. The Article is outside the authored BOM and order
sample. The test opens a customer and a supplier from the real directory,
checks wrong-company record visibility and foreign-tenant read/write denial,
and saves PNGs of the authenticated screens. Traces and login screenshots
are disabled.

For hosted evidence, use the existing optional **Pinned runtime rehearsal**
dispatch on the reviewed ref. For example, on the #219 branch:

```sh
gh workflow run runtime-rehearsal.yml --ref sortie/issue-219 \
  -f source_workspace=true -f source_history=quick
```

Set `source_history=rich` to opt in to the larger history. The workflow
uses the launcher's exact owner pins and uploads
`novamotion-source-workspace-<attempt>`.

##### Editable mock routing in the quick Workspace (#221)

Add `--model-routing` to the quick source launch. It selects Backend
[`2f374404ce21b405cd0099e9145c2f76b3d0694e`][editable-registry-owner]
and Workspace [`58acde2884bb214c53b1c18dc54457132759931f`][editable-routing-ui]
for this run only. The command runs the same quick catalog and linked history,
then switches the same Compose project to private owners and static HTTPS using
the seeded volumes. The HTTPS phase needs free loopback ports `14201` and
`9443`. The standard source launch remains AI-off.

```sh
python3 -B scripts/rehearsal/material_allocation.py --qualified-identity \
  --source-workspace "$PWD/.sortie/novamotion-routing" --model-routing --serve
```

In the HTTPS phase, sign in at `https://workspace.novamotion.localhost:14201/local-access`
using the printed fixture paths. Trust the printed disposable certificate in
the test browser only. Select the legacy NovaMotion scope as `production`
and open **Administration → AI & Models**. The host fixture pre-provisions
`local-assistant` and `local-reasoning` on literal `127.0.0.1`; there is no
provider credential or upstream. The initial policy is disabled. Read the
saved and active selections and the host-managed EUR 20 budget, enable routing,
choose both profiles, and save. `auditor` can inspect the policy in this
scope but cannot write it. The model-policy endpoint is exposed only by this
synthetic HTTPS overlay and the Registry peer has no external network route.

The browser proof uses the real policy and status endpoints. It races a stale
edit against a committed change and checks `409` plus explicit reread, then
confirms a save by reopening the page. It checks reader write and neighboring
scope denials. After Registry recreation without reseeding, the policy,
effective profiles and ledger must agree. Each selected mock is contacted once
by an explicit connection test. The browser then disables routing, follows
global `motor` search to the `MACHINE-A/A` BOM, and verifies gross requirements
and where-used with no model request. `--serve` leaves this disabled policy
available for manual edits; Ctrl-C removes the fixture volumes.

For Compose-only validation, substitute `--check-config` for
`--qualified-identity` and omit `--serve`. For the live proof with automatic
teardown, omit only `--serve`. Use the existing opt-in hosted rehearsal on the
reviewed ref:

```sh
gh workflow run runtime-rehearsal.yml --ref sortie/issue-221 \
  -f source_model_routing=true -f source_history=quick
```

The run captures signed-in `model-routing-{initial,stale,reopened,reader,restarted,disabled}.png`,
the classic search/BOM screenshots under `model-routing/`, and
`model-routing-images.json` in `novamotion-source-workspace-<attempt>`. No
screenshots or live results are produced by `--check-config`.

[editable-registry-owner]: https://github.com/erp4us-org/erp4us/pull/586
[editable-routing-ui]: https://github.com/erp4us-org/erp4us-ui/pull/269

##### Article documents in the quick Workspace (#223)

```sh
python3 -B scripts/rehearsal/material_allocation.py --qualified-identity \
  --source-workspace "$PWD/.sortie/novamotion-documents" --article-documents --serve
```

This opt-in retains the quick catalog, search, BOM and linked history, then
reuses the seeded stores behind the static Workspace over local HTTPS. It
selects Backend [`fd469c7bcea20c73bd3a9ba13e7d77727e682234`][source-documents-backend]
(including the [Article attach decision][source-documents-attach], commercial
references and supplier mail and text-PDF review) and Workspace
[`bb333663d0e280d786908181f21d963aaac91754`][source-documents-ui] for
this run only. The ordinary Backend root Docker context includes Documents
via [Backend #595][source-documents-build-fix]. Default source and frozen
release pins stay in place. Model routing and assistance are off.

The HTTPS phase adds loopback port `14201` and uses the existing Keycloak
port `9443`. Open `https://workspace.novamotion.localhost:14201/local-access`
with the printed fixture certificate and sign-in file in a disposable browser.
Select the legacy NovaMotion scope as `production`. In central search enter
`Find article named "Servo motor"` and open **MOTOR — Servo motor**.
Under **Linked documents**, add a synthetic PDF, explicitly publish it, then
add and publish a successor. Copy the document's scoped bookmark. Sign out
and reopen it as `auditor` to download both immutable versions; the reader has
no publication action. Automated proof already creates a synthetic two-version
sample before `--serve` begins. Ctrl-C removes the project and volumes.

The HTTPS edge routes only the [Workspace Documents methods and paths][source-documents-routes],
including scoped list queries and same-origin download redemption. It passes
the owner's checksum header and bytes. The raw PUT is capped at 10 MiB at the
edge, matching the owner's upload and download byte limit. All internal owner
attach decisions are reachable only from the private owner network. Documents
uses a database-local `readWrite` account on its own `documents` database in
the disposable replica set; only Documents and Garage join the internal object
network. The scoped Garage key has read/write on one private bucket, with no
S3 listener or URL exposed to Workspace.

Omit `--serve` for automatic teardown after verification, or switch to
`--check-config` as in the other source profiles. The browser checks two real
Keycloak sessions, original and successor publication, foreign tenant and
organization denial, and the raw PUT limit. After restarting Documents,
Mongo and Garage with the same volumes, it opens the bookmark with a fresh
reader, compares both downloaded files byte-for-byte, and checks server-side
write denial. Signed-in screenshots are saved under `article-documents/`.

The existing optional hosted rehearsal covers the joined HTTPS routes and
roles that the [pinned UI browser lane][source-documents-ui-proof] and
[Backend owner CI][source-documents-owner-proof] exercise separately:

```sh
gh workflow run runtime-rehearsal.yml --ref sortie/issue-223 \
  -f source_article_documents=true -f source_history=quick
```

The ordinary pull request workflow keeps its existing required jobs.
To roll back the source opt-in, end the disposable session and omit
`--article-documents` on the next launch. In this fixture, released metadata
and object bytes are retained together until teardown. Restart readback
does not qualify backup/restore or a released or deployed runtime.

[source-documents-backend]: https://github.com/erp4us-org/erp4us/commit/fd469c7bcea20c73bd3a9ba13e7d77727e682234
[source-documents-attach]: https://github.com/erp4us-org/erp4us/pull/591
[source-documents-ui]: https://github.com/erp4us-org/erp4us-ui/pull/271
[source-documents-routes]: https://github.com/erp4us-org/erp4us-ui/blob/bb333663d0e280d786908181f21d963aaac91754/README.md#article-documents
[source-documents-ui-proof]: https://github.com/erp4us-org/erp4us-ui/actions/runs/49156772535/job/151216206982
[source-documents-owner-proof]: https://github.com/erp4us-org/erp4us/actions/runs/49155402496/job/151211901891

##### Search, BOM, Article documents and AI & Models in one quick Workspace (#225, #227)

```sh
python3 -B scripts/rehearsal/material_allocation.py --qualified-identity \
  --source-workspace "$PWD/.sortie/novamotion-joined" --article-documents --model-routing --serve
```

Use the isolated daemon, free ports and local dependencies above (Node
`24.22.3` for this UI pin). Both flags select one source pair: the
[Documents Backend pin][source-documents-backend] and UI
[`bb333663d0e280d786908181f21d963aaac91754`][source-documents-ui].
Both are descendants of the standalone editable-routing pins. The launcher
seeds the quick catalog and linked history once, then reuses those volumes
with one scoped Keycloak realm and one Workspace build. The initial seed and
catalog checks use the existing temporary loopback ports; the served Workspace
publishes only HTTPS on `127.0.0.1:14201` and Keycloak HTTPS on
`127.0.0.1:9443`. MongoDB and Garage have no host port. Garage is attached
only to the internal Documents object network; the Documents and Registry Mongo
accounts retain separate database grants. Registry and its credential-free
model mock share an internal network namespace, with no external model route.

Open `https://workspace.novamotion.localhost:14201/local-access` using the
printed certificate and disposable login file. The supervised run leaves the
following data available:

1. As `production`, pick the legacy NovaMotion scope (organization prefix
   `3e793fb5`, see the verified scope label printed by the run). Enter `motor`
   in central search. HTTPS opens **Extended Search** directly. Select
   **Articles**, apply **Lifecycle: Active**, and open **MOTOR**.
2. Follow **Where used → MACHINE-A/A · Machine A → Gross structure**; enter
   `10` pieces and calculate. The owner returns 20 EA of `MOTOR` and 360 EA of
   `SCREW-M8`. Inspect `SCREW-M8` and use its **Where used** top-level view
   to see both machine revisions.
3. Enter `Find article named "Servo motor"` in central search and open
   **MOTOR — Servo motor**. Under **Linked documents**, open
   **Servo motor PDF datasheet** and its two-version history.
   The proof publishes both synthetic PDFs before serving. A signed-in
   `auditor` in the same scope can reopen the document bookmark and download
   versions 1 and 2, but cannot publish. `production` can add a successor.
4. In that scope, open **Administration → AI & Models**. The saved policy is
   disabled after the proof and no profiles are active. As `production`, you
   can explicitly enable routing, select `local-assistant` and
   `local-reasoning`, save, reopen the page and test the mock connections.
   `auditor` can inspect the policy and shared budget without changing them.
   Classic search needs no AI; the joined browser has no assistant panel.

The browser proof runs both journeys on the same HTTPS stack. It checks
publication and hashed bytes, role and scope denials, stale model policy
writes and the exact two explicit loopback model probes. It restarts MongoDB,
Garage and Documents with their existing state, recreates Registry without
reprovisioning its ledger, verifies both readbacks and confirms the saved
disabled routing policy with a fresh GET before the final classic search/BOM
check. The image receipt
`source-workspace-images.json` records Platform/Backend/UI revisions and the
running image IDs, platforms and available digests alongside the authenticated
browser screenshots. Ctrl-C (or omitting `--serve` for proof only) tears down
the project and volumes. Omit either flag for its standalone counterpart, or
both for the standard source Workspace.

Every Documents profile uses the ordinary `services/documents/Dockerfile`
and the root context from the [reviewed Backend pin][source-documents-backend],
including the [context allowlist fix][source-documents-build-fix].
To verify just that image on a machine with headroom, use a clean checkout of
that Backend revision and run from its root:

```sh
docker build --platform linux/amd64 -f services/documents/Dockerfile .
```

For static validation, replace `--qualified-identity` with `--check-config`
and omit `--serve`. For cross-owner live evidence on the reviewed ref, select
both options in the existing optional **Pinned runtime rehearsal**:

```sh
gh workflow run runtime-rehearsal.yml --ref sortie/issue-227 \
  -f source_article_documents=true -f source_model_routing=true -f source_history=quick
```

Download `novamotion-source-workspace-<attempt>` and match the image receipt
to the tested SHA. The regular PR workflow does not run this optional joined
browser proof.

###### Commercial Documents and supplier mail review (#248)

From the reviewed Platform checkout, run on the disposable local daemon:

```sh
python3 -B scripts/rehearsal/material_allocation.py --qualified-identity \
  --source-workspace "$PWD/.sortie/novamotion-mail" --company-history quick \
  --article-documents --model-routing --bounded-build --serve
```

In the printed HTTPS Workspace, sign in as `auditor`, select legacy
NovaMotion (organization prefix `3e793fb5`), open **Purchase orders**, and
search for **PO-00000001**. The first order in the disposable series is a real
local Procurement issuance for 2 EA of `MOTOR` from `SUP-VECTORDRIVE`.
The fixture preloads one synthetic material-plan input; Procurement writes
the terms, approves with the separate fixture approver and issues with
the separate fixture issuer. No dispatch or email service is involved.
Omit `--serve` to run the same checks and tear down automatically.

The proof uses the real Documents API over Workspace HTTPS to upload and
publish `supplier-confirmation.eml`, linked to the saved purchase order and
its saved supplier. It reopens version 1 and compares the authorized
download byte-for-byte. The read-only MIME extraction and typed preview
compare requested `2027-03-12`, previous confirmation absent, and proposed
`2027-03-17`. Only the explicit, revision-checked Procurement v1 API command
records the date and source. After restarting Procurement, Documents, MongoDB
and Garage, the reader reopens the original and the confirmed date. See
`supplier-mail/purchase-mail.json`, the synthetic original and the reader
screenshots in the output directory from a completed run.

The same rehearsal publishes a separate synthetic text PDF linked to the
issued order. Its read-only `pdf-evidence` response identifies the immutable
version, digest, one-based page and excerpt. The API probe checks that the
PDF read is scoped, rejects other methods and query parameters, and returns
the same evidence after restart. The explicit date write in this rehearsal
continues to use the original EML.

**Workspace contract and capabilities.** `--article-documents` activates this
API along with Article PDFs. The current Workspace pins already show Article
**Linked documents**, the scoped numbered purchase detail, and
`/supplier-confirmations` for paste/direct review. Paste the five lines from
the extracted excerpt into **Source excerpt**, enter the receipt's plan ID,
and choose **Preview evidence**. As `auditor` this shows the persisted dates
with no apply action. There is no commercial document panel, EML attachment
picker or source-backed apply action in these UI pins, and no mail or PDF
evidence flag in `demo-oidc.json`. The existing `workspaceAssistant` flag is
for standalone model routing only; `workspaceNotifications` is set only by
`--shortage-inbox`.
The joined model remains a credential-free mock with routing disabled at
handoff.

For the local UI checkout, use the [Backend owner table and mail
contract][source-documents-mail-contract]. Resolve `{kind,id}` from the open
owner record and always send its verified scope:

| Same-origin API | Capability |
| --- | --- |
| `GET /v1/documents?entity_kind=…&entity_id=…`, document and immutable version GETs | `documents.document.read` and current owner read for every link |
| Stage, PUT bytes, finalize, or create/redeem an original download grant | `documents.upload` and the owner's attach grant for publication; `documents.version.read` and owner read for download |
| `GET /v1/documents/{id}/versions/{n}/purchase-orders/{order}/mail-evidence` | Pinned original linked to that order, `documents.version.read` and current owner reads |
| `GET /v1/documents/{id}/versions/{n}/purchase-orders/{order}/pdf-evidence` | Same read authorization and order link; bounded text PDF with version, digest and one-based page when text is available |
| `POST /v2/procurement/proposals/by-plan/{plan}/purchase-orders/confirmation-preview` and v2 line confirmation GET | `procurement.purchase-order.read`; preview is read-only |
| `POST /v1/procurement/proposals/by-plan/{plan}/purchase-orders/{order}/lines/{line}/supplier-confirmation` | `procurement.purchase-order.confirmation.write`; explicit action with revision, command ID and at most one exact source (`mail_source` or `pdf_source`) |

Render extraction as plain text; keep the version, SHA-256 and MIME part from
the same EML response, or the one-based page from the same PDF response.
Require matched order, supplier, line and quantity before
offering confirmation. If the owner reports unsupported/ambiguous evidence,
offer the existing manual review without either source field. An access denial or
owner outage is a distinct outcome. Native MSG can be retained as original
bytes for the supported `IPM.Note` subset (up to 4 MiB); mail extraction is
for supported EML only (up to 256 KiB). The separate [Backend PDF
contract][source-documents-pdf-contract] covers the supported text subset and
limits. Scans, encrypted PDFs and ambiguous layouts keep their original
download and manual review paths.

The private owner mapping covers Article, partner, v1 Sales quotation/order,
standard and configured supplier quotation drafts separately, v1 issued
purchase orders, and standalone stock-run completions. No v2 exact purchase
or partial Sales IDs are used as fallback references. The legacy fixture
`production` receives the exact owner attach actions and confirmation write;
`auditor` receives only reads for the configured kinds. No Documents grant is
added to other scopes. The Procurement authority is the private
`documents:8100` listener. Only same-origin Documents and reviewed Procurement
routes are extended; attach decisions are blocked at the edge, with the
8 KiB preview/command and existing 10 MiB upload bounds. No store ports are
published.

Normal PR CI does not run the joined proof. For this issue a maintainer can
run the existing nonpublishing workflow on the reviewed PR head, leaving all
other inputs at their defaults:

```sh
gh workflow run runtime-rehearsal.yml --ref sortie/issue-248 \
  -f source_article_documents=true -f source_model_routing=true -f source_history=quick
```

Match `novamotion-source-workspace-<attempt>/source-workspace-images.json`
to the Platform head and Backend pin, and review the seed, image build and
evidence readback in the same attempt. Omit `--article-documents` (and its
dependent joined options) at the next local launch to turn off Documents.

[source-documents-mail-contract]: https://github.com/erp4us-org/erp4us/blob/fd469c7bcea20c73bd3a9ba13e7d77727e682234/docs/development/documents.md#business-references-and-ui-handoff
[source-documents-pdf-contract]: https://github.com/erp4us-org/erp4us/blob/fd469c7bcea20c73bd3a9ba13e7d77727e682234/docs/development/documents.md#review-a-linked-supplier-text-pdf-625

###### Find seeded orders by number in the joined Workspace (#229, #233)

```sh
python3 -B scripts/rehearsal/material_allocation.py --qualified-identity \
  --source-workspace "$PWD/.sortie/novamotion-partial" --company-history quick \
  --article-documents --model-routing --partial-fulfillment --serve
```

The extra option retains the [Documents Backend pin][source-documents-backend]
and selects [Workspace
`c3c9b4a754ef67aee4f32b7b3a49f4ce2d3928e6`](https://github.com/erp4us-org/erp4us-ui/commit/c3c9b4a754ef67aee4f32b7b3a49f4ce2d3928e6)
([UI #277](https://github.com/erp4us-org/erp4us-ui/pull/277)). It uses the same
private owner stores and HTTPS edge. The order and opening stock commands
have stable fixture identities; Sales assigns both order numbers from its
normal scoped series. Inventory's existing opening seed
supplies physical stock. The operator adopts three separate warehouses and
places 6, 4 and 3 EA of `NM-2000 / A` in their respective bins. Inventory
admits the order's 10 EA and 3 EA lines against `PF-SHIPPING` and `PF-SECOND`;
`PF-SOURCE` has 4 EA in its bin for replenishment. The source and second-line
warehouses have additional unplaced opening stock that does not count towards
these commitments.

Open the printed Workspace `/local-access` URL, sign in as `production`, and
select the legacy NovaMotion scope (organization prefix `3e793fb5`). Use the
two `SO-` numbers printed by the launcher or read them from the run's receipt:

```sh
jq -r '.ordinary_order.order_number, .order_number' .sortie/novamotion-partial/partial-order.json
```

In the global **What do you want to do?** field, paste either number and
press Enter. Or open **Sales orders**, select **Order number**, enter the
number in **Exact reference**, and choose **Find orders**. Open the numbered
row. The ordinary order opens its saved Sales detail; the partial order opens
**Partial delivery**. Browser Back restores the exact number filter in the
same scope. The receipt also contains both scoped bookmarks. A lookup in
another company cannot open these records; Sales numbers can repeat across
companies. The `auditor` can read the order, fulfillment and journal in the
legacy NovaMotion scope but cannot dispatch. With `--serve` the first line has
6 EA held, 4 EA backordered and 0 EA dispatched; the second line still holds 3 EA.

To walk through the order, sign in as `production`, select the **10 EA** row,
review and post 6 EA, and observe 4 EA backordered. On the same row, review
an internal receipt of 4 EA from `PF-SOURCE`, bin `A`, to `PF-SHIPPING`, bin
`A`. Return to the line, review the backorder allocation, then review and
post the last 4 EA. The 3 EA line remains held. The other joined browser
checks run unchanged. Omitting `--serve` runs the disposable posting proof
via the actual owner APIs over HTTPS, verifies journal readback and stock
balances, and captures the Workspace states before dispatch, after dispatch
of 6 EA, and after dispatch of the final 4 EA.

Run the browser and posting proof through the existing optional **Pinned
runtime rehearsal**, with the exact source-pair/image receipt and both order
references in `novamotion-source-workspace-<attempt>`:

```sh
gh workflow run runtime-rehearsal.yml --ref REVIEWED_BRANCH \
  -f source_article_documents=true -f source_model_routing=true \
  -f source_partial_fulfillment=true -f source_history=quick
```

The standard PR run does not exercise this opt-in. The original joined proof
at #227 uses its original flags and source pins. To roll back the numbered
partial-order fixture, stop the stack and omit `--partial-fulfillment`.

###### Verified company names and shortage inbox in the joined Workspace (#231)

```sh
python3 -B scripts/rehearsal/material_allocation.py --qualified-identity \
  --source-workspace "$PWD/.sortie/novamotion-joined-inbox" --company-history quick \
  --article-documents --model-routing --partial-fulfillment --shortage-inbox --serve
```

`--shortage-inbox` requires the quick joined Documents and mock model-routing
profile. It uses the same Backend and Workspace source pins as partial delivery
above; omit `--partial-fulfillment` to leave the numbered partial order disabled.
Master Data labels the six v2 companies in verified sessions using its pinned
read-only mapping. The legacy scope used by the partial order keeps its numbered
label. The inbox is served by the same private Registry as model routing. Its
separate JetStream broker has a dedicated publisher and pull durable; the
one-shot Inventory seed uses a database-scoped fixture principal.

Sign in as `production` or `auditor`, select **NovaMotion / NovaMotion
Automation**, and open **Notifications**. The pinned Inventory fixture freezes
one plan with 12 EA of `NM-ENDPLATE` uncovered. It uses a scoped sample input;
it creates no Sales or Manufacturing transaction for the alert. The auditor
gets only the two evidence read permissions in Automation. Both users can
change their own inbox state. For `production`, switching to **NovaMotion /
NovaMotion Timber** shows a denied inbox. The alert stays unread in `--serve`
until the operator changes it. Ctrl-C tears down the disposable project and its
volumes.

For static validation, replace `--qualified-identity` with `--check-config`
and omit `--serve`. For live proof, omit `--serve` to verify the two OIDC
actors, exact frozen Inventory evidence, company and tenant denials, and
personal state across broker restart, replay and Registry recreation:

```sh
gh workflow run runtime-rehearsal.yml --ref REVIEWED_BRANCH \
  -f source_article_documents=true -f source_model_routing=true \
  -f source_partial_fulfillment=true -f source_shortage_inbox=true -f source_history=quick
```

Match `source-workspace-images.json`, `partial-order.json` and `shortage-evidence.json` from
`novamotion-source-workspace-<attempt>` to the tested checkout. The normal PR
workflow does not exercise these opt-ins. The [separate shortage profile](#workspace-company-names-and-shortage-inbox-over-https-215)
retains its own pins and manual entry point. The original signed source is
preserved in [#216 at `87bc71d`][shortage-original].

###### Managed Kanban in the joined Workspace (#237)

```sh
python3 -B scripts/rehearsal/material_allocation.py --qualified-identity \
  --source-workspace "$PWD/.sortie/novamotion-kanban" --company-history quick \
  --article-documents --model-routing --managed-kanban --serve
```

`--managed-kanban` uses the [Documents Backend pin][source-documents-backend]
(includes [Inventory #582])
and selects Workspace `dc079c44b64431b0a62d62c1ac529181e3017d5e` ([UI #279])
for this opt-in only. It can be combined with `--partial-fulfillment` and
`--shortage-inbox`. Model routing stays on the loopback mock; the fixture
uses the existing disposable Inventory store and warehouse provisioning.

Sign in as `production` and select the legacy NovaMotion scope (organization
prefix `3e793fb5`). Open **Warehouses → Kanban replenishment** and open the
outstanding `NM-2000 · A` request, or use the scoped bookmark printed by the
launcher. The fixture names this point **NovaMotion assembly line
replenishment** in its receipt. Inventory #582 identifies points by UUID and
frozen terms; it has no point-name field. The owner records the named warehouse
`KB-REPLENISH` (*Kanban replenishment*) and its named `BULK` (*Central stock*)
and `LINE` (*Assembly line*) bins. Warehouse, point, signal, putaway and hold
keys are stable. Bin IDs are allocated by Inventory and reused by code within
the fixture's warehouse.

On a fresh run, the source contains **6 EA physical / 2 EA held / 4 EA free**.
The line bin has no recorded balance. The empty-container request freezes a
**4 EA** refill and moves no stock. Choose **Review current bin snapshots**,
select both snapshots, choose **Review refill**, then **Post reviewed refill**.
The line now has **4 EA physical / 0 EA held / 4 EA free** and the source has
**2 EA physical / 2 EA held / 0 EA free**. Inventory records one location
transfer with zero warehouse-wide delta and `kanban:<request-id>` as its
business reference. The auditor can read the request; only `production` can
post the refill in this scope. Ctrl-C tears down the disposable volumes.

Omit `--serve` to run the explicit browser post, scope and stale-stock
denials, exact replay, journal/balance reconciliation and Inventory restart
readback. `kanban-evidence.json` records the owner facts and bookmark alongside
the exact source/image receipt. Replace `--qualified-identity` with
`--check-config` to validate the models only. A maintainer can run the
live proof on the reviewed ref using the existing optional workflow:

```sh
gh workflow run runtime-rehearsal.yml --ref REVIEWED_BRANCH \
  -f source_article_documents=true -f source_model_routing=true \
  -f source_managed_kanban=true -f source_history=quick
```

The standard PR run does not exercise this option. Joined HTTPS/OIDC
acceptance remains tracked in [#225]. To revert the fixture locally, stop the
stack and omit `--managed-kanban`.

[Inventory #582]: https://github.com/erp4us-org/erp4us/pull/582
[UI #279]: https://github.com/erp4us-org/erp4us-ui/pull/279
[#225]: https://github.com/erp4us-org/erp4us-platform/issues/225

###### Joined rehearsal in the isolated Sortie sandbox (#239)

With all three extensions (`--partial-fulfillment --shortage-inbox
--managed-kanban`), the full joined profile selects the
[Documents Backend pin][source-documents-backend]
and the [Workspace #291 merge][joined-documents-ui]
(`ca5b3e2501dbb8a7a64701c4a5103533431c2d60`).
The narrower profiles above retain their documented pins.

On the assigned checkout's per-agent Docker daemon, use the preset disposable
`COMPOSE_PROJECT_NAME` and a runner with Chromium's system libraries already
installed. The sandbox mode installs the pinned Playwright browser without
attempting a system package install. Run from the Platform checkout:

```sh
python3 -B scripts/rehearsal/material_allocation.py --qualified-identity --isolated-sandbox \
  --source-workspace "$PWD/.sortie/novamotion-joined" --company-history quick \
  --article-documents --model-routing --partial-fulfillment --shortage-inbox --managed-kanban
```

The sandbox mode stages each fixture file or directory into a subpath of a
disposable named volume. It preserves read-only mounts and the service users'
access to public fixtures even when the checkout uses a private umask. Registry
uses a writable subpath for its durable ledger. The launcher copies the JWKS
after Keycloak supplies it and allows a bounded startup window for cold Preview.
All Compose networks are internal, with no Docker-published ports. The launcher
forwards the original runner-loopback endpoints over the assigned daemon's exec
stream to Compose DNS names and container ports. The browser continues to use the
same certificate, OIDC issuer, callback and scope checks. Compose removes the
containers and volumes on exit. Omit `--isolated-sandbox` to use the ordinary
loopback-published, bind-mounting development model.

Replace `--qualified-identity` with `--check-config` to render the synthetic
seed, Keycloak catalog/history and joined HTTPS models without contacting the
daemon. The report lists any host mounts by container destination and access
mode, plus the services that retain their security options. Run it with and
without `--isolated-sandbox` to compare models.

The #235 runner could not apply `no-new-privileges`; the #239 sandbox supports
it, while [host bind mounts remain unavailable][order-runner-proof]. Manual
run [49218840076](https://github.com/erp4us-org/erp4us-platform/actions/runs/49218840076)
failed earlier, at Compose validation: the assistant overlay imported
Manufacturing's catalog seed a second time and duplicated its security option.
The standalone assistant still loads that seed; the joined model already has
it. A maintainer can use the existing optional **Pinned runtime rehearsal** on
the reviewed ref. Standard PR CI does not run the joined flags or sandbox mode.

###### Full joined local developer handoff (#241)

Use the reviewed Platform checkout and a disposable local Linux amd64 Docker
daemon. The launcher fetches the two exact owner revisions named above and uses
the qualified Preview identity image
`ghcr.io/erp4us-org/preview-keycloak@sha256:0c3228b94be8606029b13584b1ac0c1d860b2fc6118ffb7eea6bafb601430370`.
Use the UI's pinned Node `24.22.3`, Git, Python 3, OpenSSL, Docker Compose v2 with
the Compose tags used by this checkout, and Playwright's Chromium libraries and
fonts. Use `$TMPDIR` on a disk with room for source, npm and browser downloads.
The host ports listed in [the quick start](#source-development-workspace-quick-start-and-rich-rehearsal)
and HTTPS Workspace port `14201` must be free on loopback.

```sh
python3 -B scripts/rehearsal/material_allocation.py --qualified-identity \
  --source-workspace "$PWD/.sortie/novamotion-joined" --company-history quick \
  --article-documents --model-routing --partial-fulfillment --shortage-inbox \
  --managed-kanban --bounded-build --serve
```

Keep the assigned `COMPOSE_PROJECT_NAME` if provided; otherwise the launcher
chooses one. Add `--isolated-sandbox` on the assigned Sortie daemon. In that mode
the runner must already have the browser libraries and fonts. `--bounded-build`
limits Cargo, Angular and the Node worker pools to one worker in the build
recipes copied into the temporary checkouts. It builds each early owner before
starting the stores and Keycloak. Both modes use the ordinary pinned source,
build features and browser checks, and can reuse layers in the same disposable
Docker build cache. A cold build may still exceed a runner's available memory
or time; `quick` limits fixture size, not Rust or Angular build size. Leave
`--bounded-build` out on an adequately provisioned host if faster parallel
compilation within a service is preferred.

To update in a local developer checkout, stop the old session with Ctrl-C,
then select the next reviewed Platform SHA:

```sh
git fetch origin
git switch --detach REVIEWED_PLATFORM_SHA
```

Rerun the same launch command against the same disposable daemon.
Each run recreates the fixture stores and picks up the new checkout's exact
pins; screenshots and receipts are kept under the supplied output directory.
Use a new output directory to keep the previous evidence. This updates a local
development fixture; there is no data migration or supported upgrade of an
installed environment.

When the launcher prints the URL, open
`https://workspace.novamotion.localhost:14201/local-access` and trust the printed
fixture certificate in the disposable browser only. Use the generated Preview
login file printed by the launcher.

1. Sign in as `production`. The header should show **Demo Production** from
   the verified session. Select **NovaMotion / NovaMotion Automation** and
   enter `motor` in the global field. Open **Extended Search → Articles** and
   follow `NM2-AUT-00003` to its scoped Article. For the legacy design proof,
   select the legacy scope (organization prefix `3e793fb5`, the last option
   for this fixture), search `motor` and open **MOTOR → Servo motor →
   Where used → MACHINE-A/A**. The calculated gross quantities and the
   document flow are described [above](#source-development-workspace-quick-start-and-rich-rehearsal).
2. Switch back to **NovaMotion / NovaMotion Automation**. In **Sales orders**,
   enter the `SO-…` for a converted quotation printed by the launcher. Open the
   result and confirm it is the existing confirmed order with its quotation
   reference. In the legacy scope, use `partial-order.json` in the output
   directory to find the separate partial-delivery order by number. Its first
   10 EA line has 6 EA held and 4 EA backordered in `--serve` mode.
3. Use a fresh browser session as `auditor`; the header should show **Demo
   Auditor**. Select the legacy scope (the second option for this actor), then
   **Administration → AI & Models**. The status shows disabled routing and
   the fixture budget with zero spend; the auditor can read but cannot save
   routing. **NovaMotion / NovaMotion Automation** has the separate scoped
   shortage inbox. The [Keycloak presentation proposal in UI #283](https://github.com/erp4us-org/erp4us-ui/blob/22dd1d3c0ccfff792e8fcb43c007813f4189043a/docs/design/keycloak-sign-in.md)
   can be reviewed alongside the [opt-in Platform #41 candidate](../../infrastructure/keycloak/README.md).
   This walkthrough uses the unchanged qualified provider and realm; adopting
   the optional theme in the provider remains with the Backend owner.
4. As `auditor` in the legacy scope, open **Documents** in module navigation.
   The overview lists **Servo motor PDF datasheet** (current file `motor-B.pdf`)
   and the original EML and synthetic PDF for `PO-00000001`. Use the header
   search on this page to filter by `motor-B`. Open the datasheet to download
   version 1 (`motor-A.pdf`) or 2 (`motor-B.pdf`), or follow the linked
   **MOTOR · Servo motor** Article and open its **Documents** tab. These
   samples are populated by the existing author and purchasing phases before
   the launcher prints the URL. The automated reader proof repeats the
   download after the retained owner stores restart and checks the exact
   bytes, digest and attachment response.

The overview needs both `documents.document.read` and
`documents.directory.read`. The latter is added only for `production` and
`auditor` in the legacy NovaMotion scope of the full joined fixture. The
owner still checks readable business links for every result. The edge now
allows `GET /v1/documents/categories` alongside the existing list, linked
list, upload, version and attachment routes. Category creation, metadata
`PATCH`, link `POST`/`DELETE` and audit `GET` are outside this fixture's
allowlist; their owner permissions are also absent. The joined upload limit is
still 10 MiB.

The issued v1 purchase order has a linked Documents panel. Workspace offers
downloads for EML and PDF and the existing pasted supplier excerpt review.
Neither linked EML/PDF extraction nor applying a confirmation with that
immutable provenance is a Workspace action at this pin. The rehearsal
exercises the scoped `mail-evidence` and `pdf-evidence` reads, the read-only
Procurement preview, an explicit EML-backed confirmation, and persisted
readback via the [owner APIs](#commercial-documents-and-supplier-mail-review-248).
There is no owner mapping for partial Sales orders, exact-v2 purchase orders
or measured stock runs; manufacturing orders, delivery notes, invoices and
service orders have no Documents reference kind. Saved Sales quotations and
configured supplier quotations can be references but have no record panel at
this UI revision.

Omit `--serve` for an automated run with teardown. The smallest hosted
follow-up is one dispatch of the existing **Pinned runtime rehearsal** from
the reviewed Platform branch, with all five source options together:

```sh
gh workflow run runtime-rehearsal.yml --ref REVIEWED_BRANCH \
  -f source_article_documents=true -f source_model_routing=true \
  -f source_partial_fulfillment=true -f source_shortage_inbox=true \
  -f source_managed_kanban=true -f source_history=quick
```

Read `source-workspace-images.json` and the signed-in screenshots from
`novamotion-source-workspace-<attempt>` alongside the run result. Image receipts
are written before browser assertions; they identify the candidate and do not
on their own establish a pass.

[order-runner-proof]: https://github.com/erp4us-org/erp4us-platform/pull/234
[shortage-original]: https://github.com/erp4us-org/erp4us-platform/tree/87bc71d7865eab7b00b86eaeb6fb8b784df387c7
[joined-documents-ui]: https://github.com/erp4us-org/erp4us-ui/pull/291
[source-documents-build-fix]: https://github.com/erp4us-org/erp4us/pull/595

##### Company selection and located history

**Company selection:** the browser test compares authenticated `GET /v1/session`
grants against the exact fixture scopes and checks the corresponding selector
values and scope IDs independently of display labels. The initial local
catalog/history phase shows numbered scopes. The optional joined HTTPS
`--shortage-inbox` phase additionally verifies the mapped names and selects
the company by its verified label.

**Located admission and stock.** The source-only Compose model runs standard
Inventory `serve` with the pinned `sales:8092` peer for [Backend #533][located-admission].
It leaves the automatic Inventory worker and Sales relay stopped, so this
command owns each line's admission before any legacy reservation can win.
The owner's scoped fixture commands seed the opening stock. The legacy
seed uses the receiving-capable Inventory build for physical balances; the
receiving routes are disabled. The rehearsal adopts both owner warehouse
IDs by stable codes under the real OIDC actor and creates two picking bins
in the stocked legacy warehouse. No balance is written directly.

- **Automation:** `PUT /v1/inventory/order-admissions/{order_id}/{line_id}` with
  the owner warehouse ID and both reviewed revisions admits all three quick
  lines (12 EA) or the first 100 rich lines (500 EA) for `NM2-AUT-00002/A`.
  All of those quantities are shortage; the 2 EA of opening component stock
  are for a different SKU.
- **Legacy NovaMotion:** the first two confirmed `NM-2000/A` sample orders
  request 4 EA each. The two bin placements move 5 of the 6 opening EA into bins.
  In a fresh OIDC browser session the operator opens the first line from
  Sales orders, picks the named warehouse, reviews and submits the actual
  scoped command, and reads 2 EA held in each bin. The test captures the
  review and original commitments. The second order holds the remaining
  1 EA in bin B and reports 3 EA short. At admission the warehouse has
  6 physical EA, 5 held EA and 1 free EA in the unlocated pool.

**Terminal settlement.** The scoped `GET .../order-admissions/{order_id}/{line_id}/settlement`
returns the immutable admission, current layout revision and terminal decision
(null before settlement). The real OIDC operator opens the saved commitment
with [UI #245][source-workspace-ui] and reviews consumption before submitting.
The browser sends the reviewed revisions, confirmation event and exact
bin commitments to [Inventory][located-settlement]. The test drops the
browser response after the real commit, then verifies that **Replay exact
decision** returns the same saved result. It reopens the commitment and
checks the terminal read, and captures the review and recorded stock changes.
Consuming the browser-admitted line posts −4 physical and
−4 held EA, with no change to free EA. Releasing the second line posts −1 held
and +1 free EA without changing physical stock. The test verifies the
intermediate balance of 2 physical / 0 held / 2 free EA. A third, separate
1 EA Sales line then admits and consumes the released bin stock, leaving
1 physical / 0 held / 1 free EA in the unlocated pool. The sampled Automation
lines close via empty release commands with no stock effects. Original
shortages remain visible.

The test expects `201` on first admission and settlement and `200` with
identical receipts on exact replay, including after Sales and Inventory
restart. It also checks mismatched commitments, changed terminal intent,
forbidden scope and the unchanged legacy movement list. The run log reports
admissions, shortages, quantity effects, warehouse movement rows, distinct
terminal facts and elapsed times for admission, settlement, replay and restart.
The settlement endpoint is the journal read for these terminal facts; zero
releases are closures and do not count as physical movements.

**Downstream gaps.** `GET /v1/inventory/reservations/{order_id}/{line_id}/material-plan`
returns HTTP `404` for the scoped located line. For a converted quotation line,
the rehearsal also checks `POST` to the same route with no body and a verified
material-plan create grant: the legacy plan owner returns `404` because there
is no corresponding legacy reservation. Use
`GET /v1/inventory/order-admissions/{order_id}/{line_id}` (HTTP `200`) for the
original commitment. As documented by
[Backend #535][located-settlement], Sales ship-complete still needs a located
commitment reference and durable posting result; Manufacturing needs verified
run and per-bin input references; Procurement issuance and Inventory receipt
still target the unlocated pool, pending explicit bin destination and shortage
routing. This source run does not issue purchases, release production or
dispatch shipments. The separate warehouse rehearsal above covers one
posted execution in its own fixture. Its pinned Automation proof relies on
the fixed warehouse/product, reviewed supplier quote and exact 4 EA purchase
on that plan. Scaling posted examples needs generalized owner routing and
issuance beyond those fixture constraints. The numbered purchase variant
above checks actual issued and posted evidence only for that separate
execution; it does not imply any purchase, production or dispatch from a
located quotation line. The [quotation owner][sales-quotation] does not
accept shipment terms when converting an offer.

[source-workspace-backend]: https://github.com/erp4us-org/erp4us/commit/a91b68f61fd427b12da7fd1ae2ac487b7236c6af
[source-workspace-ui]: https://github.com/erp4us-org/erp4us-ui/commit/def04d94541590db4ea13f2b89af123d0371f9d0
[extended-search-ui]: https://github.com/erp4us-org/erp4us-ui/pull/266
[bom-explorer-ui]: https://github.com/erp4us-org/erp4us-ui/pull/267
[bom-explorer-backend]: https://github.com/erp4us-org/erp4us/blob/8890831f0a4a3b1782ae67bc2c815f46d878780c/contracts/openapi/manufacturing-v1.yaml
[bom-design-fixture]: https://github.com/erp4us-org/erp4us/blob/a91b68f61fd427b12da7fd1ae2ac487b7236c6af/tests/integration/bom_structure.py
[sales-directory]: https://github.com/erp4us-org/erp4us/blob/0936a48a2cb0768558880343340fa1006be3b109/contracts/sales-order-directory-v1.md
[sales-quotation]: https://github.com/erp4us-org/erp4us/blob/a91b68f61fd427b12da7fd1ae2ac487b7236c6af/contracts/sales-quotation-v1.md
[priced-product-seed]: https://github.com/erp4us-org/erp4us/blob/a91b68f61fd427b12da7fd1ae2ac487b7236c6af/services/manufacturing/src/priced_product_seed.rs
[located-admission]: https://github.com/erp4us-org/erp4us/pull/533
[located-settlement]: https://github.com/erp4us-org/erp4us/pull/535

#### Article PIM in the install-like Workspace

Build the real Master Data owner at
[`429dc7a0f373a97023bf438a94647bad9e1c77c7`](https://github.com/erp4us-org/erp4us/pull/539)
and the static Workspace at
[`c494cea8b2f5e5a92ae76eb5d3d1df9a5836c72b`](https://github.com/erp4us-org/erp4us-ui/pull/251).
The launcher reports the running image IDs, platforms, source labels and
registry digests (where applicable). The source builds are local to the
disposable daemon. A release or static product installation needs its own
matching qualified artifacts; these builds do not qualify any published image.

Run on an isolated local Docker daemon with Compose, OpenSSL and Node
`24.22.3`. The browser mode also needs Playwright's Chromium system
dependencies (the launcher uses the existing installer). Set `TMPDIR` to
disposable storage for the pinned checkouts, generated identity and downloads.
Only Workspace and Keycloak bind to loopback (`14201` and `9443`); the owner
API, MongoDB and private Garage bucket have no host ports. Append
`--qualified-identity` to use the existing digest-pinned Preview Keycloak
rehearsal image instead of the pinned Backend's development build recipe.

```sh
# Inspect the combined Compose model without starting containers:
python3 -B scripts/rehearsal/article_pim.py --check-config

# Run the joined browser proof and retain screenshots in a new directory:
python3 -B scripts/rehearsal/article_pim.py --artifacts "$PWD/.sortie/article-pim"

# Or launch a fresh interactive profile with the same seed and no browser runner:
python3 -B scripts/rehearsal/article_pim.py --serve
```

In serve mode, use the printed Workspace URL and generated fixture login file.
Trust the printed disposable TLS certificate only in the local test profile.
`production` is an Article steward in NovaMotion and a reader in the other
company; `auditor` is an Article reader in both. The owner seed loads the
legacy NovaMotion catalog and a quick v2 catalog. Stopping the launcher
removes the selected project's volumes and source images. Rerun the same
command to reseed. The launcher honors `COMPOSE_PROJECT_NAME` and refuses to
reuse existing project resources.

The browser proof uses real Keycloak sign-in. It checks reviewed policy,
replacement and image edits, a 5 MiB upload through both HTTPS and static
Workspace proxies, rejection above the owner limit, and original and thumbnail
readback. It restarts Master Data and Garage with their existing state and
checks the same metadata and image hashes as a reader, then switches company
and checks role, company and tenant denials. Login screens, traces and videos
are excluded from evidence. The opt-in **Pinned runtime rehearsal** dispatch
with `article_pim=true` runs this proof and uploads the screenshots:

```sh
gh workflow run runtime-rehearsal.yml --ref REVIEWED_BRANCH -f article_pim=true
```

The profile covers the Article PIM owner and Workspace only. External object
stores, public ingress, backup/restore and downstream Sales, Inventory,
Procurement or Manufacturing enforcement of Article lifecycle are outside this
proof. The existing quick, rich and located history commands retain their pins.

#### Workspace company names and shortage inbox over HTTPS (#215)

Use this explicit source profile from a disposable Linux amd64 host with
Docker Compose (including `!reset` support), OpenSSL and Node `24.22.3`.
Use a fresh disposable `COMPOSE_PROJECT_NAME`, writable `$TMPDIR`, and unused loopback
ports `14201` and `9443`. The browser mode also needs Playwright Chromium
dependencies. The launcher fetches the exact public [Backend source][shortage-backend]
and [Workspace source][shortage-ui], and generates the disposable realm,
certificate, user bindings and storage credentials. `--qualified-identity`
selects the existing qualified Preview Keycloak digest.

```sh
python3 -B scripts/rehearsal/workspace_shortage.py --check-config
python3 -B scripts/rehearsal/workspace_shortage.py --qualified-identity \
  --artifacts "$PWD/.sortie/workspace-shortage"
python3 -B scripts/rehearsal/workspace_shortage.py --serve
```

In serve mode, use the printed `/local-access` URL, TLS certificate and
disposable login file. Select **NovaMotion / NovaMotion Automation** and
open **Notifications**. The `production` and `auditor` accounts each start
with one unread alert. Opening the evidence shows `NM-ENDPLATE`, with 12 EA
uncovered in the saved plan. Mark as read or acknowledge to change the current
actor's state. Switch to **NovaMotion / NovaMotion Timber** to see a denied
inbox and clear the previous evidence. The test-only `platform-monitor`
account holds one of the two evidence permissions, without platform roles.

Master Data uses the Backend's read-only six-company
[`MASTER_DATA_SESSION_SCOPE_NAMES` mapping][shortage-names]; only the two
explicitly granted companies appear in these sessions. The profile reuses the
bounded quick NovaMotion catalog seed. The seed image uses the pinned
Inventory owner's ignored fixture with its synthetic Sales input scoped to
Automation. Inventory itself freezes and replays the plan, commits its
notification outbox entry and publishes via the normal shortage relay. This
fixture does not run a live Sales or Manufacturing transaction.

Only the Workspace and Keycloak publish loopback ports. Inventory, Master
Data, Registry, MongoDB and the dedicated JetStream broker stay private.
Registry and Inventory have their own database principals. Two separate
broker principals get only the [documented publisher and durable receiver
permissions][shortage-owner]. The HTTPS ingress passes through the bearer,
both scope headers and the list query on the exact inbox and frozen evidence
routes. The opt-in sets `workspaceNotifications` in this profile's public
configuration; sessions and owner permissions still decide authorization.
Ctrl-C tears down the project and volumes. The default profile and all
release pins are unchanged.

The joined Chromium proof verifies the real OIDC session labels, badge and
list, exact frozen plan, personal read and acknowledgment, company/tenant
and missing-permission denials, and the disabled UI flag. It checks actor
state after restarting JetStream, replaying the original message with a
fresh broker deduplication key and recreating Registry with retained MongoDB
data. The evidence JSON records the source revisions, image identities,
tested synthetic scope, frozen IDs and acknowledged sequences. This is a
source-development rehearsal; it does not qualify coordinated restore,
release artifacts or exposure.

If local bind mounts or loopback are unavailable, select **Pinned runtime
rehearsal** on the reviewed ref and set only `workspace_shortage=true`.
No operator keys or other workflow inputs are required. Download
`workspace-shortage-<attempt>` from the resulting run.

```sh
gh workflow run runtime-rehearsal.yml --ref REVIEWED_BRANCH -f workspace_shortage=true
```

[shortage-backend]: https://github.com/erp4us-org/erp4us/commit/ef5ea2acb43925ca3f4ca595749cb5cd1b4c6aa5
[shortage-ui]: https://github.com/erp4us-org/erp4us-ui/commit/15213f6668ae38c6289002ebe3985d814e0d0809
[shortage-names]: https://github.com/erp4us-org/erp4us/blob/ef5ea2acb43925ca3f4ca595749cb5cd1b4c6aa5/contracts/examples/identity/novamotion-session-scope-names.json
[shortage-owner]: https://github.com/erp4us-org/erp4us/blob/ef5ea2acb43925ca3f4ca595749cb5cd1b4c6aa5/docs/development/workspace-shortage-inbox.md

#### Workspace assistant and AI & Models over HTTPS (#211)

Use the isolated static Workspace profile on a disposable Linux amd64 host
with Docker Compose, OpenSSL and Node `24.22.3`. Use the assigned
`COMPOSE_PROJECT_NAME` (the project must be empty), writable `$TMPDIR`, and
unused loopback ports `14201` and `9443`. The browser mode also needs
Playwright's Chromium dependencies. These are development source builds of
[Backend `151c6af6b83309039ddabef34b4cb0245cc50cf9`][assistant-backend] and
[UI `f6c86c8cc4cc468e672574901f5ec4eeec7e4820`][assistant-ui]. Add
`--qualified-identity` to select the independently pinned Preview Keycloak
image instead of building the Backend's development recipe.

```sh
python3 -B scripts/rehearsal/workspace_assistant.py --check-config
python3 -B scripts/rehearsal/workspace_assistant.py --qualified-identity \
  --artifacts "$PWD/.sortie/workspace-assistant"
python3 -B scripts/rehearsal/workspace_assistant.py --serve
```

In serve mode, use the printed Workspace URL, disposable TLS certificate and
fixture login file. `production` holds the explicit model administration
grant in both fixture companies; Registry has a model configured only for
legacy NovaMotion. `auditor` has Article read in both companies. The existing
owner seed provides `NM-MOTOR` (`Servo motor`) and the quick v2 catalog
provides a separate Automation result. To try the mock, open **Workspace
conversation**, ask `Which parts mention Servo motor?`, and follow the linked
Master Data record. Model status and the explicit connection test are under
**Administration → AI & Models**. Ctrl-C tears down the project and volumes.

Only the fixture Workspace and Keycloak bind on host loopback. Registry, the
mock and all stores have no host ports. Registry and its fixed loopback
bridges share a namespace on the internal network; the mock has no upstream
and accepts no bearer or scope headers. The HTTPS ingress forwards only the
exact goals and model administration routes to Registry. It serves the
assistant HEAD marker without forwarding the request. The public metadata
enables only `workspaceAssistant`; it supplies neither destinations nor
permissions. Public source, image and browser dependencies are fetched during
setup; the model has no credential, paid route, fallback or external egress.

The browser proof covers classic search, grounded chat with a scoped owner
link, company switching and loss of old evidence, a disabled model scope, an
unavailable mock, and classic search with the assistant flag removed.
It reads model status and runs the operator-only connection test through the
reviewed screen backed by Registry's real API. Both operations are denied for
the Article-only reader and for a foreign tenant. Registry also denies a
foreign-tenant chat request and denies model status in the second company
despite its administration grant.
The runner provisions the file ledger once, recreates Registry against the
same file, then verifies its digest and the unchanged operator status, including
exact zero spend/reservation and the configured EUR cap. This proves retained
status for a free mock, not paid accounting or disaster recovery.

The browser run writes authenticated screenshots and image IDs/platforms,
source labels and registry digests where available. It excludes traces, video
and login screenshots. Run the same opt-in proof on the existing **Pinned
runtime rehearsal** workflow and download `workspace-assistant-<attempt>`:

```sh
gh workflow run runtime-rehearsal.yml --ref REVIEWED_BRANCH -f workspace_assistant=true
```

The standard PR lanes and frozen release inputs retain their existing scope.

[assistant-backend]: https://github.com/erp4us-org/erp4us/commit/151c6af6b83309039ddabef34b4cb0245cc50cf9
[assistant-ui]: https://github.com/erp4us-org/erp4us-ui/pull/257

[general-admission]: https://github.com/erp4us-org/erp4us/issues/532
[rich-history-evidence]: https://github.com/erp4us-org/erp4us-platform/actions/runs/48920458580/job/150458126901
[warehouse-source]: https://github.com/erp4us-org/erp4us/pull/529
[warehouse-routing]: https://github.com/erp4us-org/erp4us/blob/6278a4a7e58f1a879a009664f3e78fd2c6cc7de8/services/inventory/src/query.rs#L226-L233
[warehouse-admission]: https://github.com/erp4us-org/erp4us/blob/6278a4a7e58f1a879a009664f3e78fd2c6cc7de8/services/inventory/src/preview.rs#L94-L111
[warehouse-product]: https://github.com/erp4us-org/erp4us/blob/6278a4a7e58f1a879a009664f3e78fd2c6cc7de8/services/inventory/src/preview.rs#L247-L251
[scale]: https://github.com/erp4us-org/erp4us-platform/issues/132
[development-owner]: https://github.com/erp4us-org/erp4us/issues/518
[development-ui]: https://github.com/erp4us-org/erp4us-ui/issues/234
[profile-pr]: https://github.com/erp4us-org/erp4us-platform/pull/133
[owner-scale]: https://github.com/erp4us-org/erp4us/issues/152
[order-seed]: https://github.com/erp4us-org/erp4us/pull/311
[joined-search]: https://github.com/erp4us-org/erp4us-platform/issues/134
[search-owner]: https://github.com/erp4us-org/erp4us/pull/395
[search-ui]: https://github.com/erp4us-org/erp4us-ui/pull/154
[seed-v2]: https://github.com/erp4us-org/erp4us/issues/396
[seed-v2-owner]: https://github.com/erp4us-org/erp4us/pull/399
[seed-v2-ui]: https://github.com/erp4us-org/erp4us-ui/pull/158
[previous-scale]: https://github.com/erp4us-org/erp4us-platform/pull/137
[scope-label]: https://github.com/erp4us-org/erp4us-ui/blob/3ab59827e028290dc971cafc67523889e771ad36/src/article-api.ts#L250-L255
[v2-backend-ci]: https://github.com/erp4us-org/erp4us/actions/runs/48431454105
[v2-inventory-scope]: https://github.com/erp4us-org/erp4us/blob/9b29b9c91b46829f8bb5290bfe1bcfa93af58235/services/inventory/src/preview.rs#L48-L82
[history-sales]: https://github.com/erp4us-org/erp4us/blob/9b29b9c91b46829f8bb5290bfe1bcfa93af58235/services/sales/src/domain.rs#L115-L129
[history-price]: https://github.com/erp4us-org/erp4us/blob/9b29b9c91b46829f8bb5290bfe1bcfa93af58235/services/manufacturing/src/priced_product_seed.rs
[history-inventory]: https://github.com/erp4us-org/erp4us/issues/24
[history-purchasing]: https://github.com/erp4us-org/erp4us/issues/23
[v2-ui]: https://github.com/erp4us-org/erp4us-ui/pull/176
[manual-bookmark]: https://github.com/erp4us-org/erp4us-platform/issues/148
[partner-ui-ci]: https://github.com/erp4us-org/erp4us-ui/actions/runs/48439597914
[partner-ui-compatibility]: https://github.com/erp4us-org/erp4us-ui/actions/runs/48439597962
[sales-bookmark-ui]: https://github.com/erp4us-org/erp4us-ui/pull/178
[sales-bookmark-compatibility]: https://github.com/erp4us-org/erp4us-ui/actions/runs/48448035009/job/148817242838

### Scoped Automation receiving, production and dispatch over v1 with real OIDC

The existing `material-allocation` job extends the disposable Automation
receiving project ([Platform #163](https://github.com/erp4us-org/erp4us-platform/issues/163)).
It uses [Backend #461 at `15d8f1a6`](https://github.com/erp4us-org/erp4us/pull/461)
and the [shared qualified Preview Keycloak image](#preview-identity-source-and-artifact-checks). The
[Backend CI](https://github.com/erp4us-org/erp4us/actions/runs/48553782613)
proved the combined Automation flow with synthetic tokens. The Platform
runner uses synthetic tokens to stage the legacy reference and catalog/quote
fixtures, then recreates the APIs with only the local Keycloak issuer and
JWKS. Its isolated realm maps the pinned fixture grants to distinct Keycloak
subjects. The Automation owner commands use real TLS-verified Authorization
Code + PKCE access tokens for the purchase issuer, receipt poster, production
releaser, production completer and dispatcher, each with its own scoped grants.

The pinned Backend assertions follow the issued `NM2-AUT-00001` line
through Inventory intent and posting, two stock movements (1 and 3 EA),
Procurement's partial 1 received / 3 open and final 4 received / 0 open, and
receipt event replay after restart. They check role, tenant, organization
and line denials, unchanged free stock, and preservation of the legacy order
and separate 12 EA quote draft. The same three-piece `NM2-AUT-00002/A`
order carries frozen ship-complete terms. The owner fixture verifies consumption
of 6 EA from the original plan, a 3 EA finished hold on the original Sales
line, and a single −3 EA dispatch movement. It checks pending intent after
restart, a cleared hold, and Sales reconciliation after replay of the exact
dispatch command and result. The fixture also exercises role and scope denials.
`shipped` here means Inventory posted the stock movement and Sales reconciled
it. Carrier delivery, proof of delivery, installed Alpha.3 and exact-v2
activation are outside this source rehearsal.

```sh
python3 -B scripts/rehearsal/automation_receiving.py --check-config
python3 -B scripts/rehearsal/automation_receiving.py --qualified-identity
```

The second command requires an empty disposable Compose project on a local
daemon, free loopback ports (including Workspace on 4200 and 14200 and
Keycloak on 9443 and 19443), Node/npm for the
existing Chromium harness, and anonymous access to the qualified image.
Only the Automation phase enables the Backend receipt, production and
dispatch runtime opt-ins. The runner tears down the project and checks that
no project volumes remain. To restore the receiving-only lane, revert the
Platform #163 change together with its Backend pin and adapter changes.

[Platform #161](https://github.com/erp4us-org/erp4us-platform/issues/161)
adds a Workspace check in that same project. At each observed lot the
runner passes the actual scoped plan, batch, purchase order and line IDs to a
fresh browser. The existing Automation proposal reader serves as the
read-only buyer (`procurement.purchase-order.read`); the Inventory receiver
has no such grant. The browser test opens the saved purchase bookmark via
Keycloak, verifies the live Procurement response and displayed 4/1/3 and
4/4/0 EA with their projection sequence and time, and checks receiver,
wrong-tenant and wrong-organization denial.

[Platform #165](https://github.com/erp4us-org/erp4us-platform/issues/165)
uses the [reviewed UI #197 merge at `4402f470`](https://github.com/erp4us-org/erp4us-ui/tree/4402f4703e3ef4d61cddd5aa49635e28ed3b5878)
for both receipt checkpoints and saved dispatch. After the pinned dispatch
replay assertions, the runner reads the actual shipped Sales record in the
original scope. It switches the same qualified Keycloak service, Master Data
session endpoint, Sales API, and temporary Workspace config to the UI's
reviewed loopback execution profile; the same Compose project retains the
original order, dispatch and databases. The two Keycloak realms use separate
disposable volumes because their fixture subject IDs overlap.

The browser signs in as the distinct Automation confirmer with Sales read,
uses global Workspace search with the owner order and line IDs, and opens
the exact dispatch link. It checks 3 EA posted and the owner posting ID and
UTC time, reopens the exact bookmark after sign-in in a fresh context, and
checks wrong tenant, wrong organization and receiver-without-Sales-read
denials. Both browser phases run in the existing `material-allocation` job.
The saved production review still excludes the Automation SKU; this does not
qualify an installed environment, carrier delivery or proof of delivery.

## Base runtime coverage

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
development recipe from the publisher inputs. Hosted rehearsals check out
[Backend #508](https://github.com/erp4us-org/erp4us/pull/508) at the
development identity revision in [`qualified_identity.py`](qualified_identity.py).
That checkout's `identity-image-pin.py` matches the publisher inputs before
the runner anonymously pulls the exact Linux amd64 digest. The historical
business Backend and UI pins still supply Compose and the realm fixtures:
the shared `compose.preview-identity.yaml` is identical at those Backend
revisions, and the replacement keeps the Keycloak version, entrypoint and
realm mounts. Existing real-OIDC jobs exercise their own realm and owner flows.
An input mismatch, failed pull, digest mismatch or wrong platform fails the job.

| Lane | Identity path |
| --- | --- |
| `material-allocation` lanes (execution/quotes/search, v2/HTTPS catalogs, and scoped Automation receiving), classified catalog OIDC | Each lane's Compose override removes the identity build and runs the digest with `pull_policy: never`. |
| `reset-reseed`, `operator-entry` | Tag the exact image locally on the dedicated runner and start it with `--no-build --pull never` in a temporary copy of `demo-start.sh`. This preserves the byte-pinned Compose file list in ownership labels. Both verify the running image ID against the pulled digest. The owner build, configuration, seed, reset and browser assertions still run in their respective lanes. |
| Base `runtime.sh` step, `exact-plan-grants`, `alpha-bundle`, Platform CI syntax, diagnostics and public-edge fixtures | No Keycloak/Maven build: synthetic identity data, broker- or registry-only checks, inactive services, or fixture images. |
| Local source launcher, explicit source material allocation, optional `keycloak-theme` | Source evidence for the development recipe or theme inputs. The development recipe retains its checksum-verified Maven transport fallback. Backend `compose-oidc` still exercises changed identity source, and its independent advisory workflow builds and scans the development recipe. |

Operator entry reports the qualified image pull and verification separately
from the cold owner build and seed so they can be compared with the
[passing #151 source baseline](https://github.com/erp4us-org/erp4us-platform/actions/runs/48449232129/job/148820961802)
(26:41 job duration). Compare both phases together for cold startup, and keep
browser setup and total job time separate. On launcher failure, operator
entry reports only recognized stages and whether HTTP 429 was observed in
the last 32 KiB; the disposable launcher output is discarded.

### Nightly advisories and candidate updates

[Qualified Preview identity advisories](../../.github/workflows/qualified-identity-scan.yml)
runs daily at 03:27 UTC on the default branch, on demand, and on PRs that
change its inputs. To detect newly disclosed vulnerabilities without
rebuilding unchanged bytes, it selects the same qualified pin as the hosted
lanes above, verifies the Backend publisher's
attestation against the producer commit on `main`, and pulls the exact
Linux amd64 digest. It runs the pinned Backend scanner with freshly downloaded
advisory databases and the existing fixable HIGH/CRITICAL failure policy.
The workflow uses read-only GitHub access for attestation verification and
anonymous GHCR pulls. Check failed-run notifications in GitHub Actions;
investigate infrastructure failures and handle findings via [SECURITY.md](../../SECURITY.md).

The [owner requalification task](https://github.com/erp4us-org/erp4us/issues/444)
tracks the post-publication step: reviewed identity source/dependency/base
or builder pin updates (including applicable fixes) trigger the existing
owner publisher, which verifies the Java/Maven builder and uses its scoped
cache. A new digest requires matching source and platform, verified provenance,
a current passing exact-image scan and real OIDC on that exact digest before
reviewed adoption. Keep the prior pin and its source revision for rollback;
rescan it before restoring it. Nightly failures do not update a pin or dispatch
a build. This CI evidence is for synthetic Preview, separate from release,
pull-only installation and public exposure acceptance.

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

## Exact v2 material-plan broker rehearsal

[Stage 01](https://github.com/erp4us-org/erp4us-platform/issues/146) uses a
separate broker with no published ports so the exact publisher binding can be tested
without changing the existing v1 or six-company lanes. On a disposable
Docker host run:

```sh
python3 -B scripts/rehearsal/exact_plan_grants.py
```

The `exact-plan-grants` job in **Pinned runtime rehearsal** runs the same
command. The script respects `COMPOSE_PROJECT_NAME`, refuses an existing
project, and removes its broker, volume and local fixture image on exit.
Credentials are generated for each run. The broker has no imports and only
Inventory can publish the fixture tenant's `netted.v2` subject. The
provisioner can create the one stream and filtered durable. Procurement can
inspect and pull that durable, and ACK its deliveries; replay uses retained
unacknowledged deliveries rather than a stream read, reset or republish grant.
Each identity can subscribe only within its own reply inbox.

The test publishes the Backend-authored example as an opaque payload, checks
publication, consumption and reply-inbox denials, pulls one delivery without
ACK, restarts the broker with the volume retained, and checks redelivery of
the same bytes and a durable ACK. The example is pinned to Backend
`6aa1fdfe4fdb1cd5608896b4fd23eef504223178`. At that revision the
[main CI Rust job](https://github.com/erp4us-org/erp4us/actions/runs/48409812084)
passed the joined owner fixture in its Procurement replica-set check. See the
[exact broker binding](https://github.com/erp4us-org/erp4us/blob/6aa1fdfe4fdb1cd5608896b4fd23eef504223178/contracts/proposals/exact-planned-purchasing.md#exact-broker-binding-417).
This establishes broker behavior. In the Backend owner's Rust test,
`exports_saved_exact_handoff_and_buy_evidence` prepares the outbox and
immediately exercises the relay in-process; Procurement's corresponding test
calls the consume loop in-process. The missing entry point is an externally
runnable Inventory fixture that commits a pending exact handoff, leaves it
pending, and lets `inventory relay-exact-plans` and
`procurement consume-exact-plans` process it independently. This rehearsal
does not start those workers or demonstrate a Procurement admission. The
Automation order flow still requires the scoped priced product identified
in [#145](https://github.com/erp4us-org/erp4us-platform/pull/145).

## Current material allocation source rehearsal

On a disposable Linux host with local Docker, Buildx, Compose v2, Node
`24.22.3`, Git, OpenSSL and Python 3, run:

```sh
python3 scripts/rehearsal/material_allocation.py
```

The script uses a fresh project name unless `COMPOSE_PROJECT_NAME` is set;
an explicitly selected project must have no existing resources.

The **Pinned runtime rehearsal** workflow runs three real-OIDC lanes in
parallel: `execution-quotes-search`, `v2-catalogs-reference`, and
`v1-automation-receiving`. Each uses a separate GitHub-hosted runner with its
own Compose project and loopback ports. The `material-allocation` check
requires all three lanes to pass. The execution lane runs
`--qualified-identity --supplier-quote --configured-units --saved-offers`
with the v1 seed profile and Article search. Without `--supplier-quote` the
script shares the Backend and UI pins with the `rehearsal`, `reset-reseed`,
and `operator-entry` jobs.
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
