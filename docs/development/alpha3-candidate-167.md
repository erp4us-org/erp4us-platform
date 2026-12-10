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

## What is missing before signing

| Input | Exact next handoff |
|---|---|
| Workspace | [UI #209](https://github.com/erp4us-org/erp4us-ui/pull/209) merged the [reviewed promotion inputs](https://github.com/erp4us-org/erp4us-ui/blob/ac18ad52510d6c211b5920a1cd6a2a12dae40fed/runtime/promotion-review.json) for UI `f4d96a54b381d2876a61596b48c191b614f020cd` and the selected Backend. Protected [UI #81 publication](https://github.com/erp4us-org/erp4us-ui/issues/81) is pending. The first required ZIP expires **2026-12-12 21:44:23 UTC**. The expected pair below is a comparison target until the actual receipt and registry readback agree. |
| Installed Automation | The [standard runtime build action](https://github.com/erp4us-org/erp4us/blob/4112be9042d7c22f4c669965d150d5b07f636cfd/.github/actions/runtime-image/action.yml) does not enable proof build arguments. The [separate CI build steps](https://github.com/erp4us-org/erp4us/blob/4112be9042d7c22f4c669965d150d5b07f636cfd/.github/workflows/ci.yml#L428-L464) build Inventory with `ERP4US_INVENTORY_RECEIVING_PROOF_BUILD=1` and `ERP4US_EXECUTION_PROOF_BUILD=1`, and Manufacturing and Sales with `ERP4US_EXECUTION_PROOF_BUILD=1`. Environment flags cannot add features to the standard binaries. [Backend #476](https://github.com/erp4us-org/erp4us/issues/476) owns the exact-image capability disposition and any targeted qualification; proof builds are source evidence only. Keep the standard pins and scope operator acceptance to the reviewed supported paths. |
| Exact install model | Translate the pinned NovaMotion v2 seed and receipt, production and dispatch opt-ins into the reviewed pull-only model. Bind image-backed initializers, receipt/completion/dispatch relays and workers, per-role NATS subjects and ACLs, actor bindings, seed bytes/version, and owner-derived schema/API/event versions. Record fresh initialization and `upgrade_paths: []`. The base model and `owner_inputs` in the [evidence collector](../../scripts/restricted-alpha-evidence.py) cover the default v1 seed and metadata; use them as a starting point and derive the Automation additions from the exact owner inputs. |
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

The separately authorized Infra operator runs this sequence once the inputs
above are complete. Record acceptance on [#167](https://github.com/erp4us-org/erp4us-platform/issues/167).

1. **Freeze on the review workstation.** Reuse the
   [planner](domain-alpha.md#prepare-and-sign), review proposal, independently
   trusted verifier and existing statement/signing process. The domain
   planner currently fixes Alpha.2 publication/version, the renderer and
   verifier fix host `127.0.0.1:443`, and the installer targets the ordinary
   Preview realm and base service list. Adapt those existing bindings
   together to the reviewed Alpha.3 model before producing a manifest.
   The same checks must cover the selected loopback port, effective Compose,
   edge, OIDC/seed/bootstrap inputs and exact image/config pairs. Stage the
   separately approved private-scope trust policy and verify/render first
   with `--prepare-only`; keep the rendered hash for install and resume.
   Assign a new RC number if frozen bytes change.
2. **Verify the boundary before startup.** Use the dedicated Linux amd64
   Docker host with named authorized host/Docker operators and testers,
   separate Compose project, private work directory, fresh named volumes and
   a project-only network. Baseline Alpha.2 resource/config fingerprints and
   verify actual project ownership, disk headroom, egress and listener
   reachability. If Alpha.2 occupies `127.0.0.1:443`, select and approve a
   free **loopback-only** host port for the new edge (for example 18443, only
   after confirming it is free); forward the tester's private TCP 443 to
   that bind over authenticated access. Preserve both origins, SNI, Host
   and certificate verification. Check access from an authorized client
   and denial outside that path. No public routers, external/shared networks,
   reused volumes, direct owner ports, Keycloak admin/management, store or
   broker port may be attached. Keep Alpha.2 config, ports, users and data
   untouched. The VPS and existing evidence cover this scope without an
   additional VM.
3. **Clean install the exact candidate.** Follow the
   [private install procedure](domain-alpha.md#private-install-status-stop-and-start)
   with the finalized Alpha.3 bundle and operator-generated local synthetic
   identity/TLS inputs. Record the statement/manifest and rendered hashes,
   exact installed Linux amd64 image/config identities and observed cache
   state. Pull missing images by digest and verify all local identities
   before `up -d --no-build --pull never`. Verify initializers and seeds
   completed successfully on fresh project volumes, readiness and real OIDC
   discovery over the intended access path.
4. **Execute and observe.** Adapt the [existing real-OIDC Automation probes](../../scripts/rehearsal/README.md#scoped-automation-receiving-production-and-dispatch-over-v1-with-real-oidc)
   to the installed stack; reuse their business assertions without running
   the source build harness. Use distinct authorized Sales, purchase
   issuance, receipt, production release/completion and dispatch actors.
   Follow the synthetic order through procurement issuance, partial/final
   receipt and reconciled remaining quantities, production and a finished
   stock hold, single posted Inventory dispatch and Sales reconciliation.
   Assert stable order/line and posting references, exact quantities and
   replay without duplicate movements. Check valid wrong-role, wrong-tenant
   and wrong-organization requests at the owners and unchanged state.
   Posted dispatch is the endpoint; no carrier delivery is asserted.
5. **Verify Demo separately.** Use the agreed Demo profile on a disposable
   isolated project with the same qualified capability set and synthetic
   records. In a clean browser show automatic synthetic `demo` login through
   real TLS/OIDC and the verified `/v1/session` actor/scope. Check manual
   logout and role switching with separate authorized accounts and no grant
   carryover; do not broaden default grants or stage browser credentials
   as public config. As Demo, read the business and Administration views,
   save/replay the permitted non-binding Sales draft, and show that it has
   no confirmation or execution effect. Check positive health/runtime reads
   and direct owner-side authorization denials for admin mutations, secret
   access and disallowed business operations with the valid Demo session.
   Verify scope denials and unchanged state. Separately test prohibited
   routes and methods at the edge; an edge denial alone is insufficient.
   Keep Registry and provider inference disabled; any AI exercise has
   separate evidence.
6. **Retain, stop and report.** Record the Compose project and volume identity
   before stop. Reverify the signature, review expiry and rendered snapshot
   before resuming the same installed long-running containers (`--no-deps
   --no-recreate --no-build --pull never`); start stores first and do not
   rerun completed initializers/seeds. Recheck TLS/OIDC, shipment,
   reconciliation and persisted Demo draft/readback; confirm the volumes and
   Alpha.2 fingerprints were unchanged. On failure stop the isolated project;
   use `down --volumes` only after evidence collection and only for the
   explicitly disposable project. Post sanitized hashes, test outcomes,
   denials, retention and any gaps to #167. No supported product upgrade or
   rollback is claimed; deployment and exposure are separate decisions.
