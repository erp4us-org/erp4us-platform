# Alpha.3 pull-only candidate intake

Refs [Platform #167](https://github.com/erp4us-org/erp4us-platform/issues/167) and
[Backend #387](https://github.com/erp4us-org/erp4us/issues/387).

**Clean install first.** The [coordination decision on #167](https://github.com/erp4us-org/erp4us-platform/issues/167#issuecomment-7596234594)
sets first acceptance to clean installation and retained stop/start.
`0.1.0-alpha.3-rc.1` remains a draft identifier until matching owner
publications and configuration are reviewed. The current published baseline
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

## Exact partial intake (Platform #169)

The [review packet](../../infrastructure/alpha/alpha3-intake-169.json) binds
Backend `4112be9042d7c22f4c669965d150d5b07f636cfd`, its SDK and lockfile, seven
standard owner image pairs, and the unchanged Keycloak pair. Reuse the
[verified qualification, anonymous readback and sandbox pulls on #167](https://github.com/erp4us-org/erp4us-platform/issues/167#issuecomment-7600818195)
and the [operator's Backend pre-pull](https://github.com/erp4us-org/erp4us-platform/issues/167#issuecomment-7600935048).
Optional Registry/AI stays out. The base Compose, store review, Backend
bootstrap inputs, Demo principal and Automation source references are hashed.
The nine Mongo/NATS bootstrap files match the earlier inputs; stage the
**changed** `preview-identity.py` bytes from the selected Backend.

To review the inputs offline, stage the public receipt ZIP as `backend.zip`
and the hash-listed files from the exact Backend revision under `source/`
in an evidence directory. Preserve their repository-relative paths. Include
the lockfile, Keycloak pin and scoped principal in addition to the two
source file maps in the packet:

```sh
python3 -B scripts/review-alpha-intake.py --alpha3 --evidence-dir "$EVIDENCE"
```

This prints the checked base service bindings and unresolved Workspace/edge
roles. It verifies the receipt and source files without scans, pulls,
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
over. Workspace and edge still have no selected installation image.

## What is missing before signing

| Input | Exact next handoff |
|---|---|
| Workspace | [UI #209](https://github.com/erp4us-org/erp4us-ui/pull/209) merged the [reviewed promotion inputs](https://github.com/erp4us-org/erp4us-ui/blob/ac18ad52510d6c211b5920a1cd6a2a12dae40fed/runtime/promotion-review.json) for UI `f4d96a54b381d2876a61596b48c191b614f020cd` and the selected Backend. Protected [UI #81 publication](https://github.com/erp4us-org/erp4us-ui/issues/81) is pending. The first required ZIP expires **2026-12-12 21:44:23 UTC**. The expected pair below is a comparison target until the actual receipt and registry readback agree. |
| Installed Automation | The [standard runtime build action](https://github.com/erp4us-org/erp4us/blob/4112be9042d7c22f4c669965d150d5b07f636cfd/.github/actions/runtime-image/action.yml) does not enable proof build arguments. The [separate CI build steps](https://github.com/erp4us-org/erp4us/blob/4112be9042d7c22f4c669965d150d5b07f636cfd/.github/workflows/ci.yml#L428-L464) build Inventory with `ERP4US_INVENTORY_RECEIVING_PROOF_BUILD=1` and `ERP4US_EXECUTION_PROOF_BUILD=1`, and Manufacturing and Sales with `ERP4US_EXECUTION_PROOF_BUILD=1`. Environment flags cannot add features to the standard binaries. [Backend #476](https://github.com/erp4us-org/erp4us/issues/476) owns the exact-image capability disposition and any targeted qualification; proof builds are source evidence only. Keep the standard pins and scope operator acceptance to the reviewed supported paths. |
| Exact install model | Use the standard bindings and scoped Demo seed proposal below. The base model and `owner_inputs` in the [evidence collector](../../scripts/restricted-alpha-evidence.py) cover the default v1 seed and owner-derived schema/API/event versions. Pin the v2 inputs that are actually selected and record fresh initialization and `upgrade_paths: []`. Receipt/completion/dispatch jobs and privileges remain excluded from the standard plan pending the owner disposition. |
| Store disposition | The [Mongo and NATS rehearsal dispositions](restricted-development-alpha.md#store-risk-review) match the candidate pins and expire **2026-12-14 00:00 UTC**. The material difference is reachability from browser-facing/worker containers and the Automation broker model, including pre-authentication traffic and monitor reachability from peers. Reuse the digest-bound reports where fresh; get a scoped decision on those call paths, listeners, ACLs, no published store/monitor ports, and the named operator/remediation before signing. Stop before the approved expiry; refresh review and evidence as applicable before resume. An expired or materially mismatched review cannot be reused as approval. |
| Private ingress and Demo | Agree on the two private browser-visible HTTPS origins and the free loopback bind (see below). Bind the [exact Demo principal and route/grant contract](https://github.com/erp4us-org/erp4us/blob/4112be9042d7c22f4c669965d150d5b07f636cfd/docs/development/alpha3-scoped-demo.md) to the final issuer, JWKS and verified subject. Confirm the actual Workspace login/role-switch behavior and signed edge route matrix, including classification, the non-binding Sales draft and only the permitted administration reads. The existing route fixture uses the Preview realm and an Article write; it is not the installed Demo configuration. Filtered logs and observation data are outside the base Demo contract. |

### Workspace receipt comparison

The expected direct Linux amd64 manifest is
`sha256:8e68c9dc6962d3c4f8323eab2ad831d4233400f66e299f1a11ffd1a90a1e6d9b`;
its config is
`sha256:5550bde8ff4397277633e5cc0cab58efbd28183f28b2303ab462ba43985bf778`.
The reviewed UI CI and pinned compatibility are `48654562055/1` and
`48654562009/1`, with candidate `16460326980`, runtime `16458669089`
and scan `16460750826` (original archive hashes in the promotion inputs).

After publication, obtain the successful protected `main` run/attempt,
publication evidence ZIP ID and GitHub SHA-256, and check `publication.json`
and its hash-bound `preflight.json`. Match the selected UI and Backend
revisions, producer attempts, artifact IDs/hashes and digest-bound
provenance, SBOM and scan to the reviewed inputs. Independently read the
direct digest from `ghcr.io/erp4us-org/workspace-ui` and verify the manifest
and config bytes, linkage, platform, OCI revision and nginx routing/health
contract. Only an actual matching receipt plus readback can fill Workspace
and edge; the frozen #169 packet leaves both unresolved.

### Standard flow and scoped Demo configuration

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
| Execution gap | Standard Inventory lacks the `preview-receiving-proof` receipt relay and `preview-execution-proof` production/dispatch roles; Manufacturing completion relay and Sales dispatch proof paths also require the latter capability. The contract's production release/completion, execution readiness/allocation and dispatch readbacks have capability prerequisites too. Procurement receipt-status projections cannot prove receipt posting without the matching owner/event flow. Do not display joined source proof or synthetic history as installed activity. [Backend #476](https://github.com/erp4us-org/erp4us/issues/476) tracks any narrower supported projection or exact-image follow-up. |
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

## Infra operator handoff for restricted VPS acceptance

Record acceptance on [#167](https://github.com/erp4us-org/erp4us-platform/issues/167).
The command templates below use the existing private installer and verifier
interfaces. **There is no runnable Alpha.3 bundle at this revision.** The
current planner fixes Alpha.2 publication/version, the renderer and verifier
fix `127.0.0.1:443`, and the installer provisions the ordinary Preview realm
and base services. After the Workspace receipt and scope decisions, adapt
these bindings together using the [existing review and signing process](domain-alpha.md#prepare-and-sign).
Bind the selected host port, exact edge and effective Compose, OIDC/bootstrap,
ordered seed inputs, owner-derived schema/API/event versions, and all
Linux amd64 image/config pairs. Do not patch a verified snapshot or install
through raw Compose to bypass that review. Assign a new RC number if frozen
candidate bytes change.

### Read-only preflight on the approved host

Choose `PROJECT` for the acceptance project (a different unused one per
profile), `EDGE_PORT` for the reviewed loopback port, `WORK` as an absolute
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
`rehearse-alpha-product.py`) be absolute, operator-staged paths. Provide
approved `CERT_CHAIN`, `PRIVATE_KEY` and `CA_BUNDLE` for the two private
origins. `PREPARE_WORK` is a second new path under the private directory.
The runner creates both work directories; do not pre-create them.

```bash
installer=(python3 -B "$RUNNER" --domain-alpha-private --erpctl "$ERPCTL"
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

The discovery example is for the scoped Demo realm; use the signed realm for
the standard profile. Confirm the exact issuer in discovery. Record observed
cache state, statement/manifest and installed snapshot hashes, digest-only
pulls, verified image/config identities and clean job exits. The runner
checks the local image identities before starting without builds or implicit
pulls. `--prepare-only` generates fresh synthetic secret slots, so do not
expect its rendered bytes to equal the installed snapshot; verify the latter
for resume using the installed `operator.json`. Keep both files private.

Use the standard actors for the v1 flow through Procurement proposal; check
issuance only if the reviewed bundle includes its policy and actor bindings.
In the separate Demo project, check HTTPS/OIDC, actual actor and scope,
business and Administration views, and the draft and readbacks above.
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
present and exited successfully. `RETAINED_APPS` below is the Bash array
of reviewed long-running service names other than `mongo` and `nats`, checked
against that running baseline; it excludes all one-shots. The [existing
private procedure](domain-alpha.md#private-install-status-stop-and-start) lists
the standard names. Use the preceding `compose` array and same work directory.

```bash
CHECK=$(mktemp -d "$TMPDIR/alpha3-resume.XXXXXXXX")
"${compose[@]}" ps --all --quiet | sort > "$CHECK/installed"
test -s "$CHECK/installed"
"${compose[@]}" stop

# Immediately before resuming, including after any extended stop:
"$ERPCTL" release verify-bundle --domain-alpha-private \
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
volumes, completed jobs, HTTPS/OIDC and persisted v1 or Demo records, and
compare the Alpha.2 fingerprints. Keep signed inputs and data for retained
stop/start. Use `down --volumes` only for an explicitly disposable project
after evidence collection. Post sanitized results and remaining gaps to #167.
No product upgrade, rollback or exposure is authorized by this plan.
