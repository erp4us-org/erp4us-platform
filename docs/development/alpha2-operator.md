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
[verified on #105](https://github.com/erp4us-org/erp4us-platform/issues/105#issuecomment-7518618675)
at `07d771f673fc7f6eccd2c2478db603074c4ac114`:

Run the comparison in the packet directory before using it as the reference:

```bash
(cd "$WORK/candidate" && sha256sum -c <<'HASHES'
71fafb1321b2831f5ab44ec7981f7aa4e0ee26666c629ca329eca8afeebbed74  compose.json
d730c550630513fed8eb59a2b5a3ad79e4b969d65d02b10fe7ba5023e97b4a3f  inventory.json
c0dd59f206b707ff0bbd74cbbf052a25d000d0b769188b0f5d1f604bbcb55e65  demo-oidc.json
dd6cb4eb3a340e838f45147d02e1d66f4275fe5bf8554fbdea8cf23afc07c1d9  edge.conf
HASHES
)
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

## Prepare the restricted bundle

On the review workstation, obtain the original Workspace publication ZIP
linked above (not a re-zipped artifact directory). Build `erpctl` with
`cargo build --locked -p erpctl` at the reviewed Platform SHA. Set `ERPCTL`
to the absolute path of that trusted binary and `RECEIPT` to the ZIP.
From the reviewed checkout:

```bash
set -euo pipefail
python3 -B scripts/restricted-alpha-evidence.py --candidate 2 \
  --platform-sha "$(git rev-parse HEAD)" --alpha2-receipt "$RECEIPT" \
  --out "$WORK/evidence"
```

The collector checks the receipt ZIP and the three Workspace evidence
hashes, reads back the eleven manifest/config pairs anonymously, stages
hash-checked static inputs and derives release metadata. Its store reports
replay the historical pinned scan; reuse them where applicable and refresh
stale findings against the same digests. The historical review and its
expiration dates do not authorize the restricted VPS.

Use the [existing domain review](domain-alpha.md#prepare-and-sign), with
`profile: domain-alpha-private`. Copy `origins`, `publications_sha256` and
`workspace` from the candidate inventory; use the two existing store
image/config pins and current reviewed scan digests, dates and remediation.
Place the actual access and exact-digest findings decision in
`$WORK/evidence/access-review.md`, covering pre-authentication components,
co-resident store protocol access and identity egress. For the proposal,
set `compose_sha256`, `edge_sha256` and `access_review_sha256` to empty
strings in `review-input.json`. Set `MINIMUM_BYTES` to the reviewed
free-space floor for the host. Render the review inputs:

```bash
plan=(python3 -B scripts/plan-alpha-candidate.py --domain-alpha-private --exact-alpha2
  --release "$WORK/evidence/release-metadata.json" --evidence-dir "$WORK/evidence"
  --erpctl "$ERPCTL" --verifier "$ERPCTL" --minimum-free-bytes "$MINIMUM_BYTES")
sha() { sha256sum -- "$1" | cut -d ' ' -f 1; }
"${plan[@]}" --propose-domain-review --review review-input.json \
  --review-sha256 "$(sha review-input.json)" --output-dir "$WORK/proposed"
cmp "$WORK/candidate/compose.json" "$WORK/proposed/compose.json"
```

The Compose model must match the merged packet. The proposed edge is the
private renderer output; review it for the authenticated path and record
its proposed hash, not the public packet edge hash. Complete the proposed
review with the bound access-review digest and approve the whole review.
Use that `REVIEWED_JSON` and obtain its approved `RISK_REVIEW_SHA256`
independently before producing the bundle:

```bash
"${plan[@]}" --review "$REVIEWED_JSON" --review-sha256 "$RISK_REVIEW_SHA256" \
  --output-dir "$WORK/bundle"
cmp "$WORK/candidate/compose.json" "$WORK/bundle/compose.json"
cmp "$WORK/proposed/edge.conf" "$WORK/bundle/edge.conf"
install -m 0755 "$ERPCTL" "$WORK/bundle/erpctl"
sha "$WORK/bundle/manifest.json"
```

Use the approved private-scope signer and
[existing signed statement](../rfc/platform-release-trust.md#signed-release-statement).
The signed bundle binds the Compose model, private edge, access review,
image/config pairs, static inputs and origins. The trusted installer
derives the exact three OIDC fields from those origins and checks the
served JSON at startup. Distribute the bundle, signed statement, static
inputs and reviewed scripts as in the domain runbook. Provision the
trusted verifier, trust-policy pin and expected manifest SHA-256 through
the operator's trusted channel.

## Install, prove and stop on the restricted VPS

1. **Before install:** Approve the dedicated Linux amd64 host, local Docker
   socket and named operator/tester access. Confirm the trusted clock, a
   fresh project with separate network and volumes, and that both public
   routers are disabled. Verify the approved access path can preserve both
   names with TLS/Host validation (e.g. authenticated TCP forwarding to
   the host's loopback listener). Verify the intended IPv4/IPv6 binds and
   firewall from inside and outside that path. Assess the actual daemon
   image, volume, writable-layer and log backing for byte/inode headroom
   and bounded use; record stop thresholds and time within the review
   window. Restrict identity egress and protect Docker/host access. The
   Compose project alone is not isolation from privileged host users.
2. **Install:** Verify the manifest hash matches the independently
   approved hash and follow
   [private install and status](domain-alpha.md#private-install-status-stop-and-start)
   with the same project/daemon throughout. On the VPS `WORK` is a new
   absolute path for the installation, distinct from the staged bundle
   and the review workstation's `WORK`. Provide TLS files covering
   `demo.erp4us.cloud` and `auth.erp4us.cloud`; preserve the new work
   directory on protected storage. The existing installer verifies
   scope, trust, and evidence before startup, pulls by digest and checks
   local image config identity. Inspect its `evidence.json` for
   `installed` and all expected Linux amd64 images; check the actual
   bind is only `127.0.0.1:443`. From outside private access confirm
   that the edge and direct owner, store and Keycloak admin/management
   interfaces are unreachable.
3. **Smoke the authorized client path:** Use the shared browser probe
   with the locked Playwright/Chromium at Workspace
   `d5d37e950403055b2d63431635e326dffb65e537`. On a private test
   workstation, make the approved forwarding path available on
   client `127.0.0.1:443` (the probe maps both hostnames to loopback),
   provision the approved CA in Chromium's trust store, and pass a
   mode-0600 file with only the required synthetic `production` and
   `auditor` tester credentials. `RECORD` is a new path in a private
   client directory:

   ```bash
   node scripts/domain-alpha-browser.cjs "$PLAYWRIGHT_MODULE" \
     https://demo.erp4us.cloud https://auth.erp4us.cloud \
     "$PROBE_CREDENTIALS" "$RECORD" write
   ```

   Record HTTPS/OIDC (discovery, PKCE callback and logout), synthetic
   Article registration/search/readback, Manufacturing read, invalid
   identity, wrong tenant/organization and role denials, and admin
   isolation. Use only synthetic records.
4. **Stop and recover:** Close tester access and use the domain
   runbook's **status, stop and retained start** commands with both
   public routers still disabled. Record volume/container identities
   and completed seed start timestamps before stopping; compare after
   restart. Re-verify the private bundle and installed snapshot before
   starting stores first without reseeding. Run the same browser
   command with `read` against the same record through the authorized
   path; verify retained state and scope denials before admitting testers.
   If startup or any acceptance check fails, keep access closed and stop
   the project. Preserve the work directory, project and volumes for
   diagnosis. Record the tested recovery outcome; retained restart is
   the Alpha recovery path, and does not establish backup/restore.

Record only sanitized results: Platform revision, receipt and packet
hashes, private manifest/model/edge hashes, exact runtime inventory,
approval window, host/access/storage results and smoke/recovery outcomes.
Use existing exact-digest and applicable CI evidence where it matches;
host-specific results require the operator. Do not copy work directories,
TLS keys or raw browser output into evidence.

## Public scope remains separate

The review packet has no operator secrets or signature. The existing
installer accepts only its isolated or private scopes and their matching
edge. A separately approved public operator procedure must bind the actual
verified Compose snapshot, public `edge.conf`, read-only runtime JSON,
static inputs, and exact image/config set before activation. Do not replace
the verified edge in-place in a signed private install.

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
