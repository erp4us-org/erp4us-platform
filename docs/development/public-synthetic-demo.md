# Public synthetic demo — operator acceptance

Platform [#108](https://github.com/erp4us-org/erp4us-platform/issues/108) prepares
the ingress for `https://demo.erp4us.cloud` and `https://auth.erp4us.cloud`.
The renderer and hosted fixture are reviewable development changes. The
[Alpha stage decision](https://github.com/erp4us-org/erp4us/blob/main/docs/engineering/release-stages.md)
requires separate authorization of the exact installed system and public
access. Keep Traefik routes disabled until that decision. The two
[domain profiles](domain-alpha.md) remain private or isolated; neither
signature covers this edge configuration or authorizes public access.

## What this candidate admits

Render the candidate for review from the Platform root:

```bash
python3 -B scripts/render-public-demo-edge.py > "$TMPDIR/public-demo-edge.conf"
sha256sum "$TMPDIR/public-demo-edge.conf"
```

The edge uses the existing Workspace nginx runtime and in-project owner
routing. It serves the Workspace shell, callback, assets and OIDC config.
The only public owner reads are `GET` for session, Article list/detail,
Article search by SKU/name, and Manufacturing products. The only public
business mutation is `POST /v1/articles:register` with uncompressed JSON
up to 8 KiB. Owner tokens, scope selectors and grants still apply. The
edge closes the other versioned API paths, including every diagnostics
route. The identity origin admits only Preview realm discovery, the
existing OIDC allowlist, login authentication/restart/required-action
paths, and read-only resources. Master realm, account console, self
registration, administration, metrics and management are excluded.
No owner, store or Keycloak listener is published; the product edge is
the only `127.0.0.1:443` binding.

The edge enforces one request budget per canonical host (10 requests/s
with a burst of 30, and 16 concurrent in-flight requests), 16 KiB bodies,
and bounded idle I/O timeouts. Article registration additionally shares
one budget across all visitors: 2 attempts/minute with one extra burst
request. Forwarding headers and visitor IP changes cannot grant a new
write budget. `429` means back off; do not retry writes automatically.
An edge restart resets the in-memory counters. Other features may be
visible in Workspace; this public candidate does not grant their APIs.

These are synthetic accounts in one disposable realm. Retain the reviewed
subject IDs and owner permissions; distribute only the intended demo
account credentials, individually generated as in the pinned Preview
preparer. Do not give visitors the operator's rehearsal accounts or the
generated credentials file. No public sign-up, password grant, reset
mail, external federation or real data. Bind permissions at each owner
to the existing synthetic tenant and organization; perform both negative
checks before admission. Docker/host access and store/bootstrap secrets
belong to operators only (independent 32-byte random secrets in the
existing operator config). If Keycloak bootstrap administration is needed,
use a separate random secret of at least 32 bytes and a private workflow
through trusted host access; never enable a public master realm/admin path,
use a demo password, or expose the management listener to do this.

## Traefik forwarding and physical growth limits

On the dedicated host, use two exact HTTPS HTTP routers on Traefik’s
external TLS entry point. The entry point binds the external-facing
interface address, **not** wildcard `:443`, so that the product edge holds
loopback `:443` exclusively. Run Traefik in the host network namespace
or an equivalently isolated operator-controlled forwarding context
that can actually reach that loopback listener. No container bridge
publish, alternate public origin, wildcard router or direct product
listener. Include IPv6 in the listener and firewall inventory.

Terminate client TLS with trusted certificates in Traefik, then
re-encrypt to `https://127.0.0.1:443` using a separate HTTP service and
`serversTransport` per host. For each transport set `serverName` to
that router’s exact DNS name, trust the private edge CA (`rootCAs`),
and leave certificate verification enabled. Set `passHostHeader: true`;
send the same canonical HTTP Host and TLS SNI. Preserve the request
path and query; do not use path rewrites or an unsecured fallback.
The edge verifies the upstream Keycloak certificate against its reviewed
CA and identity name. Do not enable insecure forwarded-header trust,
PROXY protocol or client-supplied source headers; if there is another
upstream load balancer, trust only its explicit network addresses and
verify that it replaces spoofed headers. Do not log request bodies,
query strings, Authorization, cookies, or credentials.

In Traefik, apply per-client admission before forwarding (e.g. average
5 requests/s, period 1s, burst 20, from the actual peer IP when Traefik
faces visitors directly), finite entry point read/write/idle timeouts,
and a 16 KiB maximum request body. Keep that per-client control alongside
the edge's shared limits. Check legitimate login and asset loading at
the chosen limits. Do not attach retries to commands. Stay on a supported,
reviewed Traefik release; its binary/config and public TLS termination are
part of the operator acceptance, outside Platform's product pin set.

**Storage and admission:** Rate limiting cannot bound lifetime disk
usage. Put the dedicated daemon's persistent data on a hard-capped
filesystem, LV or enforceable project quota. Show that `mongo-data`,
`jetstream-data`, `preview-identity-data`, writable container layers and
logs actually reside on the capped device(s); Docker's `data-root` alone
may leave containerd snapshots on another filesystem. Set a reviewed
size in bytes with room for initial images, seed and restart. Configure
bounded daemon log retention (e.g. `local` with `max-size=10m` and `max-file=3`)
and bound front-door log retention separately. The pinned NATS config
already limits JetStream file storage to 96 MB; it is not a MongoDB or
Keycloak quota. Check byte **and inode** usage, close both routers at or
before 75% of the assigned ceiling or on store/queue/health failure, and
set an operator-enforced end time (at most one hour per initial admitted
window and no later than the review expiry). Set up and rehearse the
stop timer before opening ingress. Do not reserve the general host
filesystem as the growth budget. The hard limit is a last resort;
a full data store is an outage, not routine flow control.

## Exact image findings and changed reachability

All subjects below are Linux amd64. Use the complete
[published manifest/config inventory](../../infrastructure/alpha/product-intake-94.json)
and [store pins and scan hashes](../../infrastructure/alpha/restricted-development-alpha.json).
Reuse the matching scans for those bytes and their original scan dates,
then verify current material findings against the actual public topology.

| Subject | Matching evidence and public change |
|---|---|
| Workspace/edge | Current Workspace pin `sha256:61f63953cd9ef1d33004abd5a1412c6142b9128f15bf3473b2e65eed12404b33` hardcodes loopback and cannot serve this profile. [UI #118](https://github.com/erp4us-org/erp4us-ui/pull/118) selected manifest `sha256:dffecd8a04861b14b69de08dd6b9dd36934d8e6207b35c206bc99b89b308abae`, config `sha256:f08441b0a1d918907c58727d9bfbafc4868db9eb5d8bd6b23983f338f3b5befc`. Its candidate scan had zero HIGH/CRITICAL at qualification; this is pre-publication evidence. [#105](https://github.com/erp4us-org/erp4us-platform/issues/105) must verify the published manifest/config and receipt. Workspace and edge both process anonymous traffic: include nginx TLS/HTTP and static asset handling in the exact-image review. |
| Seven backend roles | [#94’s Backend intake](product-intake-94.md#restricted-product-intake--platform-94) binds the passing exact-image gate and source `ca5dd67427c47979666f21918966fcad0c78661d`. Master Data and Manufacturing receive selected public HTTP requests via Workspace, including requests that fail authentication. Other owners, workers and diagnostics remain project-local; Article commands can still emit asynchronous writes/events. Preserve owner scope checks and existing NATS/Mongo credentials. |
| Preview Keycloak `sha256:6516ee25d7eb95cc6eaf222eace815333314d8f52ddae74fcbcaf7d6d1cd9520` | The [publisher scan](https://github.com/erp4us-org/erp4us/actions/runs/47141478750/job/144377866768) lists one unfixed HIGH (`java-21-openjdk-headless`, CVE-2026-91403, eMudhra intermediate CA distrust); #94’s refreshed exact-image scan likewise recorded one unfixed HIGH and no fixable HIGH/CRITICAL. Client TLS is not authenticated by Keycloak's Java outbound trust store in this design: ingress and edge verify their fixed upstreams, owners read local JWKS, and no outbound identity federation, mail, discovery or visitor-selected TLS peers are required. Keep identity egress restricted and verify these conditions. Pre-auth HTTP parsing, login/session processing and public preview theme assets are newly Internet-reachable. A closed admin route does not protect these paths; fix or remove the affected call path if the public-scope review identifies an applicable issue. |
| MongoDB Noble `sha256:872223afd9b2ea8688ed47dad8abbc1eef89d8f2ef4c4a1bebfb448f09420ae2` | [Exact December 7 scan and advisory-by-advisory assessment](restricted-development-alpha.md#store-risk-review): 36 fixable HIGH and one CRITICAL. The CRITICAL is Go TLS in local `gosu` startup; there is no remote TLS peer for that invocation. Do not allow operator imports, arbitrary YAML (`mongosh`), or run the affected backup tools; neither the startup privilege drop nor these tooling paths is part of public requests. The MongoDB protocol listener is nevertheless reachable by co-resident services before database auth, and owners legitimately persist visitor-supplied fields. Keep per-owner DB credentials and no host publish. |
| NATS Alpine `sha256:e01e9f09c03f60a8ded4785444ec4c5b2fd18a773b8b874daeefeff559119316` | [Exact December 7 scan and advisory-by-advisory assessment](restricted-development-alpha.md#store-risk-review): 23 fixable HIGH. No BusyBox HTTP server, OpenSSL QUIC or broker TLS/WebSocket listener is configured. The Go HTTP monitor is a live parser but binds container loopback; verify that bind. Other containers can reach the project-local NATS protocol socket before subject authorization. Preserve subject ACLs and prevent any new monitoring, protocol bridge or public port. |

Neither store gate passed. No listed store finding is demonstrated as a
direct Internet exploit under this route set. A compromised public
component would change the trust assumption: the current Compose default
network permits co-resident access to store protocol sockets. Review that
path before approval. If any material finding is reachable from a public
handler or through this co-resident path, remove the path (e.g. isolate
ingress/identity from stores with a reviewed network model) or replace
the affected exact digest and repeat the applicable checks. Keep unresolved
reachability and any actual exposure blockers in the operator decision;
the existing gate and scoped review policy still apply.

## Acceptance, stop and retained restart

Run the independent edge test only on an empty assigned project on a
disposable daemon:

```bash
bash tests/integration/public_demo_fixture.sh
```

Platform CI runs the same fixture with synthetic `.test` names, an
internal Docker network with no published ports, pinned fixture nginx,
TLS-verified stub upstreams and a named volume. It checks Host/SNI,
forwarded headers, admin denials, methods, body sizes (including chunked),
shared budgets, restart/readback and `down --volumes` cleanup. Its stubs
prove the edge controls, not OIDC authorization or real store durability.
Ordinary Platform runtime rehearsal and the matching UI #118 evidence
remain useful for existing behavior.

For the actual candidate, start with the reviewed domain Compose
topology, verified exact images, approved static inputs, and the same
retained Compose operations. Before authorizing public use, bind the
rendered public config and any topology change to the exact reviewed
bundle/model and record a distinct public-scope decision. The current
installer has no public scope: it will not substitute this config into
a signed private/rehearsal install. Do not edit that installation in place
or distribute it as public approval.

1. Rehearse on an isolated clean host with the intended Traefik-to-edge
   forwarding pattern and synthetic origins. Record manifest/config
   identities, edge hash, Traefik version and router/transport
   configuration, trust scope, data cap, stop time and responsible
   operator. Check the actual host socket inventory and denial from an
   outside client: no direct edge, admin, management, owner or store
   access. Verify wrong SNI/Host denial, upstream cert validation, body
   rejection and both rate budgets through the front door.
2. With real HTTPS and Keycloak, run the domain browser smoke with
   the public routes: exact PKCE callback/logout, one Article register,
   search/readback and Manufacturing read; verify bad identity,
   disallowed role and wrong tenant/organization at the owner. Expect
   `404` at the public edge for Diagnostics regardless of role (the
   private probe expects owner `403` for one read route). Check that
   denied or throttled requests do not create durable records, and
   verify bounded usage on the actual volume backing.
   Run the shared probe from the isolated client with the test CA already
   trusted by Chromium and an empty private record path. The final
   argument routes both `.test` origins to the fixture's Traefik IPv4,
   rather than to the existing private probe's loopback forward:

   ```bash
   node scripts/domain-alpha-browser.cjs "$PLAYWRIGHT_MODULE" \
     https://workspace.example.test https://identity.example.test \
     "$FIXTURE_CREDENTIALS_FILE" "$FIXTURE_RECORD_PATH" write "$FIXTURE_TRAEFIK_IPV4"
   ```

   Use the pinned Playwright module from the exact Workspace revision.
   Keep the same arguments and use `read` after retained start.
3. **Stop:** disable both Traefik routers first and verify closed
   reachability. Run `docker compose ps --all` and `docker compose stop`
   from the verified work directory with the matching daemon/project.
   Keep the work directory, project and volumes; never use
   `down --volumes` for operator stop.
4. **Resume privately:** recheck the signed snapshot, review validity
   and resource headroom. Verify all containers still exist, then use
   the [retained start commands](domain-alpha.md#private-install-status-stop-and-start)
   (`up --no-deps --no-recreate --no-build --pull never`, stores first;
   no seed rerun). Keep public routes disabled until TLS, OIDC, Article
   readback and denials pass and the remaining window is authorized.
   Record retained volume identities and confirm completed seeds did not
   rerun. If recovery fails, leave ingress closed; teardown of disposable
   fixtures is distinct from operator recovery of retained data.

Final exact-set qualification and public authorization remain open:
the HTTPS Workspace registry receipt and Platform intake, public-scope
signed input decision, operator Traefik/host quota proof, and real
end-to-end public-profile smoke and retention are still required.
