# Alpha.2 HTTPS Workspace candidate — restricted VPS operator handoff

Platform [#110](https://github.com/erp4us-org/erp4us-platform/issues/110) assembles the
pull-only Linux amd64 candidate for `https://demo.erp4us.cloud` and
`https://auth.erp4us.cloud`. This is a clean-install, synthetic-only review
packet. Keep external routers disabled pending the separate public-exposure
decision in the [Alpha stage policy](https://github.com/erp4us-org/erp4us/blob/7e7a9087/docs/engineering/release-stages.md).

For [#114](https://github.com/erp4us-org/erp4us-platform/issues/114), use
the existing `domain-alpha-private` profile on an operator-approved,
dedicated Linux amd64 VPS. Keep both public routers disabled and admit
only authorized testers through authenticated private access. The actual
VPS can supply restricted acceptance evidence; an additional KVM
rehearsal needs a concrete risk that the actual host and existing
evidence do not cover. The standalone isolated rehearsal retains its own
isolation requirements.

## What to review

- [Workspace intake](../../infrastructure/alpha/workspace-intake-110.json) records
  the verified [publication run](https://github.com/erp4us-org/erp4us-ui/actions/runs/48054591270/attempts/1),
  [receipt ZIP](https://github.com/erp4us-org/erp4us-ui/actions/runs/48054591270/artifacts/16165266427)
  and evidence hashes. The publication receipt, preflight, source, scan and
  provenance/SBOM subjects bind the replacement image to UI `d5d37e9`
  and compatible Backend `ca5dd67`. The Workspace amd64 manifest and config
  matched raw anonymous registry readback and a digest-only anonymous Docker
  pull. The pinned Workspace image serves the app and runs the edge.
- Keep the seven Backend roles, Preview Keycloak, MongoDB and NATS from
  alpha.1. The ten unchanged manifest/config pairs are read from the pinned
  [publication index](../../infrastructure/alpha/product-intake-94.json) and
  [store record](../../infrastructure/alpha/restricted-development-alpha.json).
  Anonymous manifest/config readback matched all eleven roles. There are no
  build steps, floating tags, Registry or AI roles. The alpha.1 release and
  its pins retain their original scope.

## Assemble and stage

Use the reviewed Platform checkout containing [#109’s merged public ingress](https://github.com/erp4us-org/erp4us-platform/pull/109).
That change supplies the renderer and operator acceptance procedure. Render
locally without starting anything, then record the checkout SHA and file hashes:

```bash
WORK=$(mktemp -d "$TMPDIR/alpha2.XXXXXXXX")
git rev-parse HEAD
python3 -B scripts/assemble-alpha2-candidate.py --out "$WORK/candidate"
(cd "$WORK/candidate" && sha256sum compose.json inventory.json demo-oidc.json edge.conf)
```

Expected output for the merged candidate, independently
[verified on #105](https://github.com/erp4us-org/erp4us-platform/issues/105)
at `07d771f673fc7f6eccd2c2478db603074c4ac114`:

```text
71fafb1321b2831f5ab44ec7981f7aa4e0ee26666c629ca329eca8afeebbed74  compose.json
d730c550630513fed8eb59a2b5a3ad79e4b969d65d02b10fe7ba5023e97b4a3f  inventory.json
c0dd59f206b707ff0bbd74cbbf052a25d000d0b769188b0f5d1f604bbcb55e65  demo-oidc.json
dd6cb4eb3a340e838f45147d02e1d66f4275fe5bf8554fbdea8cf23afc07c1d9  edge.conf
```

`inventory.json` has the full image and config digests and static input
hashes. `compose.json` is the canonical domain model with exact image
references and the existing unresolved operator secret bindings. `edge.conf`
is the public edge rendered by #109. `demo-oidc.json` is the only public
configuration file: the exact Workspace origin, the issuer
`https://auth.erp4us.cloud/realms/erp4us-preview`, and client
`erp4us-workspace`. The existing realm preparer sets S256 PKCE, the exact
`/auth/callback` and `/local-access` return URIs, and the one Workspace
web origin. Owners use the matching issuer and staged JWKS.

Use the [existing domain planner and staging procedure](domain-alpha.md#prepare-and-sign)
for a scoped installation rehearsal. Copy the `workspace` section from
the intake into the domain review, choose the approved origins for that
scope (use `.test` for a disposable rehearsal), and stage the receipt’s
`runtime/provenance.intoto.json`, `runtime/sbom.spdx.intoto.json` and
`scan/trivy.json` under their bare SHA-256 filenames in the evidence directory,
together with the verified registry blobs. The historical store record
supplies pins and scan references; it does not supply a current risk approval.
Retain the hash-checked static inputs, fresh scoped review, signed manifest
and independent trust-policy check already required by that workflow.
The installer pulls by digest, checks the local config identity, and
starts Compose with `--no-build --pull never`.

The review packet has no operator secrets or signature. The existing
installer accepts only its isolated or private scopes and their matching
edge. A separately approved public operator procedure must bind the actual
verified Compose snapshot, public `edge.conf`, read-only runtime JSON,
static inputs, and exact image/config set before activation. Do not replace
the verified edge in-place in a signed private install.

## Public acceptance and stop

Use #109’s `docs/development/public-synthetic-demo.md` for the
Traefik-to-loopback TLS contract, route and request limits, store findings
and the acceptance checklist. Public traffic reaches nginx, Preview
Keycloak’s login/token/session endpoints and the selected Workspace owner
routes, including before authentication. Workspace’s receipt scan showed
no HIGH/CRITICAL findings at qualification. The matching Keycloak scan
records an unfixed HIGH in Java’s outbound CA trust: confirm restricted
egress and no visitor-selected TLS peers, federation or mail. Both stores
have outstanding exact-image findings. They have no public listeners,
but their protocol sockets are reachable by co-resident containers and
owners persist visitor inputs. Review the reachable paths for these
exact images and this ingress. Remove materially exposed paths or replace
the affected digest before opening ingress. A rate limit does not cap disk
growth: verify the hard byte/inode limits for the actual volume and log
backing, and keep administrator and bootstrap secrets separate from demo
accounts.

Still required: passing required CI for the integrated revision, reviewed
public scope and a current exact-image risk decision,
and an operator rehearsal of TLS/Host, no direct owner/store/admin access,
quotas and limits, real OIDC login/logout, synthetic Article registration
and readback, Manufacturing read, and owner role/tenant/organization
denials. UI compatibility CI and the #109 stub fixture cover parts of
this, but do not prove the clean exact-set public installation.

Name the operator and stop time before admission. To stop, disable both
Traefik routers first, verify closure, and use `docker compose stop` from
the verified work directory with the same project and daemon. Keep the
volumes and work directory. Follow the [retained Compose start procedure](domain-alpha.md#private-install-status-stop-and-start)
with ingress closed, stores first and no seed rerun; verify login and
Article readback from retained state and recheck approval before reopening.
If acceptance or recovery fails, leave ingress closed. `docker compose down
--volumes` is for disposable qualification only. Public activation,
official tagging and release each require separate maintainer authorization.
