# Alpha.3 pull-only candidate intake

Refs [Platform #167](https://github.com/erp4us-org/erp4us-platform/issues/167) and
[Backend #387](https://github.com/erp4us-org/erp4us/issues/387).

**Freeze blocked.** Reserve `0.1.0-alpha.3-rc.1` as a draft identifier. There
is no installable Alpha.3 manifest or approved predecessor path. The current
published baseline and the newer shipment rehearsal have different runtime
inputs:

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

## What is missing

- **Backend:** The seven owner roles need reviewed immutable publications
  for one compatible revision. Anonymous GHCR tag listings for Sales,
  Inventory, Manufacturing and Procurement showed only the two older
  source revisions. The Alpha.2 Backend predates the Automation
  overlays. The [newer Backend archive](https://github.com/erp4us-org/erp4us/actions/runs/48567457349/artifacts/16417782114)
  supplies a producer input; it is an Actions artifact, not a registry
  image set. Reuse [Backend #301's promotion workflow](https://github.com/erp4us-org/erp4us/issues/301)
  for a reviewed main attempt and digest-preserving publication receipt.
  Bind the Automation opt-ins, workers, initializers, NATS subjects/ACLs,
  synthetic seed, and schema/protocol compatibility to the selected set.
- **Workspace:** The [#197 Workspace OCI artifact](https://github.com/erp4us-org/erp4us/actions/runs/48580335402/artifacts/16421634287)
  is unpublished. That [owner compatibility attempt](https://github.com/erp4us-org/erp4us/actions/runs/48580335402/attempts/1)
  pins Backend `3209652cbfbbbcc7ec560da83f0fae2a3aee682e`, while Platform
  #166 joins the browser to the newer shipment revision in the table.
  Agree on one Backend pin with the UI owner and use the existing
  [Workspace promotion](https://github.com/erp4us-org/erp4us-ui/issues/81)
  with matching static-runtime compatibility evidence. The UI #201
  production review is separate follow-up evidence.
- **Identity and stores:** The Alpha.2 and shipment Backend revisions
  contain the same qualified Keycloak pin (Git blob
  `5f7c52ea306318cb72853c54640726d89ab291b5`). The [Platform scan](https://github.com/erp4us-org/erp4us-platform/actions/runs/48482829303)
  checked the `6516ee25…` digest with zero fixable HIGH/CRITICAL
  findings. The newer published `sha256:1f072b72eb3807ee8c9d4ea41edfc78e2dcce7b3058b9f460278cf12584109bc`
  from [Backend run 47664927610](https://github.com/erp4us-org/erp4us/actions/runs/47664927610)
  (source `cfb16754ef3386bef893c62d5a461387fc51f18f`, raw manifest config
  `sha256:59c561c162a4ed60448ceb27d4519af48d6a6ca4afcc0ffcaa89c41e132262b1`)
  is outside the selected OIDC proof; adoption is tracked in
  [Backend #444](https://github.com/erp4us-org/erp4us/issues/444).
  Retain the qualified pin only if the selected Backend inputs and
  current exact-digest evidence still match. The existing MongoDB and
  NATS digests have [open advisory findings](restricted-development-alpha.md#store-risk-review);
  the isolated review does not cover changed public reachability.
- **Demo:** The [current public edge](public-synthetic-demo.md#what-this-candidate-admits)
  admits a small Article/Manufacturing slice and denies all Diagnostics.
  The private domain edge has some GET-only diagnostics routes; that is
  not proof that one public Demo identity can view every intended admin
  screen or that the owning APIs refuse writes. Obtain the reviewed
  Demo-only realm and per-owner grants for a synthetic tenant/organization,
  explicit admin reads and no admin mutations, secret access or
  infrastructure grants. Keep the standard profile's separately scoped
  actors and routes. Review the intended allowlist with the owners before
  changing the edge.
- **Update and recovery:** The [domain installer](domain-alpha.md#private-install-status-stop-and-start)
  supports clean install and retained stop/start. The existing
  [`erpctl` update and recovery path](erpctl.md#deployment-and-update-strategy)
  is scoped to schema-preserving Master Data development updates; the
  alpha component override rehearses a fixture leaf only. Neither supports
  an Alpha.2 → Alpha.3 product update. Keep `upgrade_paths` empty until the
  owners agree on a supported transition and verify migration, backup and
  recovery with the volume-backed synthetic data. Retain the existing VPS
  realm/client settings, operator config, edge/TLS configuration, volume
  identities and Alpha.2 bundle untouched. Do not copy disposable Preview
  configuration into that installation.

## Sandbox evidence

| Check | Result |
|---|---|
| `python3 -B scripts/assemble-alpha2-candidate.py --out "$WORK/candidate"` and `sha256sum` on its four outputs | All four hashes match the [Alpha.2 operator record](alpha2-operator.md#assemble-and-stage). Direct `compose config` on the unsigned packet rejected the unresolved secret slots, as expected. The packet needs the trusted verifier and private operator config before it is a runnable model. |
| Anonymous `registry_pair` from `scripts/restricted-alpha-evidence.py` for all `inventory.json` components | All 11 manifest/config pairs matched the raw registry bytes, including direct Linux amd64 platform checks. |
| `docker pull --platform linux/amd64 "$image"` with empty `DOCKER_CONFIG`, then `docker image inspect "$image"` per inventory row | All 11 pull requests succeeded; all exact repository digests, config IDs and Linux amd64 metadata matched. The first literal digest-string comparison rejected Docker Hub's shortened `mongo@…` and `nats@…` names; inspection passed using the installer's existing Docker Hub name normalization. All 11 images were already present. The daemon had 32 image rows before the pulls, so this is a warm readback, not a cold-pull timing. |
| Native static checks | `python3 -B -m unittest discover -s tests/integration -p test_alpha_intake.py` (5) and `-p test_restricted_alpha_planner.py` (8) passed, as did `bash -n scripts/restricted-alpha-host.sh`, `node --check scripts/domain-alpha-browser.cjs` and `docker compose --env-file tests/quality/compose.env -f compose.yaml -f compose.delivery.yaml config --quiet`. The documented Platform development image returned `unauthorized` anonymously. |
| Installed product | No project started; verified the assigned project had no containers, volumes or networks. Docker Engine 29.9.2 and Compose v5.6.1 were reachable, but the daemon data root `/sandbox-data/docker` was not accessible from the agent filesystem (`stat` returned `No such file or directory`). `unshare -Ur true` returned `Operation not permitted`, and `ip` is unavailable; the existing isolated-domain driver cannot create its runtime and probe namespaces here. |

CI checks the unchanged Platform code, source rehearsal and signed fixtures.
It does not cover clean Alpha.3 install, installed OIDC/business/restart,
retained update or rollback, or real public-profile owner authorization.

## Infra handoff when producer inputs are ready

1. Select one Backend/SDK and UI combination with the owners. Retain the
   exact source revisions, Linux amd64 manifest/config pairs, reviewed
   producer/promoter attempts and exact-image provenance, SBOM and scan
   evidence. Review the selected Keycloak and stores for that set and
   access scope. Use the existing [manifest planner and trust path](pull-only-alpha.md#prepare-an-unsigned-candidate-plan)
   and [domain profile review](domain-alpha.md#prepare-and-sign). Bind
   the static configuration, approved routes, dataset, migrations and
   compatibility to the signed manifest. Assign a new RC number after
   freezing if any selected bytes change.
2. Use a disposable Linux amd64 host or VM with a local isolated daemon,
   an empty image store, visible image/volume filesystems, and a private
   browser path to loopback HTTPS. If using the current isolated-domain
   driver, provide its runtime and probe network namespaces. Follow
   the [pull-only rehearsal](pull-only-alpha.md#clean-host-rehearsal)
   using verified inputs and `up -d --no-build --pull never` after pulling.
   Record the manifest hash, exact images, cold pull and startup times.
   Run real OIDC and the agreed NovaMotion order-to-shipment probes on the
   installed images: purchase issuance, partial and final receipts, held
   stock, posted dispatch, Sales reconciliation and retained/replayed
   readback. Confirm normal wrong-role, wrong-tenant and wrong-organization
   denials. Verify stop/start with the same project volumes, and use
   `docker compose down --volumes` only for disposable projects after
   collecting evidence. Carrier delivery and proof of delivery are
   separate from posted dispatch.
3. Use a separate isolated project and the agreed Demo profile with
   public routers disabled. Sign in once as Demo; check the intended
   business paths and unprivileged admin views. Against the scoped
   synthetic owners, prove that valid Demo sessions can make the approved
   reads and that direct API attempts to perform admin mutations or read
   secrets receive authorization denial and leave state unchanged. Prove
   the edge separately excludes Keycloak administration/management,
   private store/broker sockets and privileged operations. An edge 404
   or a hidden control alone does not establish server-side authorization.
4. Record upgrade/recovery as unsupported unless the verified predecessor
   and recovery path exist. If they do, rehearse on a copy of the
   predecessor's synthetic data and configuration, check identities and
   retention after update, and prove recovery from interruption before
   proposing that transition. Hand off the immutable bundle and scoped
   evidence for review; a live install or exposure needs a separate decision.
