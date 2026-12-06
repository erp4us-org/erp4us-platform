# Restricted-access development demonstrator

This is a disposable, synthetic NovaMotion workspace for one operator on a
dedicated Linux amd64 development host. The host can be local; the SSH path
below is for a separately approved isolated host. Loopback limits network
access, but other users and processes on either machine could reach its local
listeners. Use single-operator machines and a dedicated Docker daemon.

## Inputs and proof

| Input | Exact revision and use |
| --- | --- |
| Backend | [`771fe4fcf21a73ffab76887ab0de1a40af946d9a`](https://github.com/erp4us-org/erp4us/tree/771fe4fcf21a73ffab76887ab0de1a40af946d9a): use its Compose files, Preview identity recipe, launcher and synthetic seeds together. Build the owner and Keycloak images locally; MongoDB and NATS are pulled by the digests in Compose. |
| Standalone UI | [`c852d99310c256a5273e8166fcef16ce605837f2`](https://github.com/erp4us-org/erp4us-ui/tree/c852d99310c256a5273e8166fcef16ce605837f2): run the Angular dev server on Node `24.22.3` with `npm ci` and the checked-in proxy. |
| Identity and messaging SDK | [`22a40011935fa0e6d8b0c04d86812ad3db9c18ae`](https://github.com/erp4us-org/erp4us-sdk/tree/22a40011935fa0e6d8b0c04d86812ad3db9c18ae): resolved at build time by the pinned Backend's [Cargo.lock](https://github.com/erp4us-org/erp4us/blob/771fe4fcf21a73ffab76887ab0de1a40af946d9a/Cargo.lock). No separate SDK checkout or running SDK service. |
| Platform proof | [#38](https://github.com/erp4us-org/erp4us-platform/pull/38), merged at `4ac558b33b7a642cea6113f883229cc09017d15b`: use the [material allocation rehearsal](../../scripts/rehearsal/README.md#current-material-allocation-source-rehearsal) for the automated proof with these exact Backend and UI pins. |

The [source quickstart](https://github.com/erp4us-org/erp4us/blob/771fe4fcf21a73ffab76887ab0de1a40af946d9a/README.md#run-the-first-slice)
uses a synthetic token issuer for the Master Data slice. The operator path below
uses the Backend's existing `demo-start.sh` and real Preview
Keycloak. Use the Backend overlay set from that checkout throughout; see the
[Platform topology](container-topology.md) for the relationship between owners,
workers and stores.

The [passing Platform material-allocation job](https://github.com/erp4us-org/erp4us-platform/actions/runs/47566063938/job/145817964611)
runs the standalone UI through real OIDC, including navigation to Keycloak and
return to the exact browser origin. It confirms a priced order, nets the
material plan, approves and explicitly issues the purchase with separate
grants, then posts a physical six-piece receipt. Current allocation changes
from **20 required / 8 held / 12 missing** to **20 / 14 / 6**; the frozen
reservation remains **20 requested / 8 reserved / 12 uncovered**. It checks
missing read permission and incorrect tenant and organization selectors. The
[passing Backend `compose-oidc` job](https://github.com/erp4us-org/erp4us/actions/runs/47559864995/job/145798841147)
also verifies OIDC at `4200`/`9443` and the receipt browser flow using its
in-tree UI and an explicitly enabled receiving proof image.

These are hosted loopback checks. The Platform proof uses the isolated
`14200`/`19443` realm and identity/feature overlays; it tears down its own
project. The operator path uses the ordinary `4200`/`9443` realm and leaves
budget approval, issuance, receiving and execution proofs, material-evidence
planner, current allocation and expected purchase supply evidence disabled.
The host observer and replay profile are also omitted. The ordinary realm
does not create approver, issuer or receiver accounts. Keep these defaults
when reseeding; use the [existing automated proof](../../scripts/rehearsal/README.md#current-material-allocation-source-rehearsal)
for receipt evidence.

## Start a fresh workspace

Use Docker Engine 28+ with local Compose v2 and Buildx, Git, OpenSSL, curl,
Python 3, Node `24.22.3` and its npm. Use a fresh shell with no inherited
`ERP4US_*`, `DEV_*`, `COMPOSE_*`, Docker context/host or npm registry overrides.
Confirm Docker targets only the dedicated local daemon. The upstream launcher
uses the fixed Compose project `erp4us-preview`. Before continuing, the
following inventory must be empty and ports `4200`, `9443`, `8080`, and
`8090`–`8094` must be free:

```sh
docker ps -a --filter label=com.docker.compose.project=erp4us-preview
docker network ls --filter label=com.docker.compose.project=erp4us-preview
docker volume ls --filter label=com.docker.compose.project=erp4us-preview
```

In Bash, create a private workspace and fetch only the reviewed revisions:

```bash
set -e
umask 077
demo=$(mktemp -d "${TMPDIR:-/tmp}/erp4us-operator.XXXXXX")
cd "$demo"
# Keep the root private; source bind mounts must be readable by container users.
umask 022

checkout() {
    git init -q "$1"
    git -C "$1" fetch --depth=1 "https://github.com/erp4us-org/$1.git" "$2"
    git -C "$1" checkout --detach FETCH_HEAD
    test "$(git -C "$1" rev-parse HEAD)" = "$2"
}
checkout erp4us 771fe4fcf21a73ffab76887ab0de1a40af946d9a
checkout erp4us-ui c852d99310c256a5273e8166fcef16ce605837f2

cd "$demo/erp4us"
time sh scripts/demo-start.sh
cp ui/public/demo-oidc.json "$demo/erp4us-ui/public/demo-oidc.json"
cd "$demo/erp4us-ui"
npm ci
npm start -- --host 127.0.0.1 --live-reload=false --hmr=false
```

Copy only the public `demo-oidc.json` metadata. The launcher's generated
credentials and keys stay in the private Backend workspace. Supply only the
operator's synthetic account password via the Keycloak login form; keep it out
of commands, logs, screenshots and browser traces. Keep the two checkouts at
their pins. After reseeding, copy the new public config and restart the UI.

## Health and browser smoke

From the Backend checkout, in another shell on the same host, define the
ordinary launcher model for inspection and shutdown:

```sh
preview() {
    ERP4US_IDENTITY_DIR=./.erp4us-preview docker compose -p erp4us-preview \
        --env-file .erp4us-preview/compose.env \
        -f compose.yaml -f compose.delivery.yaml -f compose.manufacturing.yaml \
        -f compose.preview-identity.yaml -f compose.diagnostics.yaml \
        -f compose.sales.yaml -f compose.sales-events.yaml -f compose.inventory.yaml \
        -f compose.procurement.yaml "$@"
}
preview ps --all
curl -fsS --noproxy '*' --max-time 5 http://127.0.0.1:8080/health/ready -o /dev/null
curl -fsS --noproxy '*' --max-time 5 http://127.0.0.1:8090/health/ready -o /dev/null
curl -fsS --noproxy '*' --max-time 5 http://127.0.0.1:8092/health/ready -o /dev/null
curl -fsS --noproxy '*' --max-time 5 http://127.0.0.1:4200/local-access -o /dev/null
```

Require successful init jobs and running APIs and workers. MongoDB and NATS
must have no host port mappings; published owner ports and Keycloak must bind
only `127.0.0.1`. Verify the Angular listener on the host as well (for example
with `ss -ltn`). A failed readiness probe is a failed smoke until it succeeds;
inspect only the affected project and redact any shared diagnostics.

If browsing on a separate operator workstation, keep the same ports on both
ends. With the SSH host key already verified, use:

```sh
ssh -N -o ExitOnForwardFailure=yes -o StrictHostKeyChecking=yes \
    -L 127.0.0.1:4200:127.0.0.1:4200 \
    -L 127.0.0.1:9443:127.0.0.1:9443 operator@approved-dev-host
```

Only the UI and OIDC need forwarding. The UI's same-origin `/v1/` proxy
reaches the owner APIs on the development host. Never forward the database,
broker or owner API ports. Stop on a local port conflict rather than picking
a different browser port: the [standalone UI identity client](https://github.com/erp4us-org/erp4us-ui/blob/c852d99310c256a5273e8166fcef16ce605837f2/src/browser-identity.ts)
requires the literal `http://127.0.0.1:4200` origin for this realm. `localhost`,
another hostname and a different port are different origins, even over SSH.

Use the **public** `.erp4us-preview/provider/localhost.crt` from the Backend
checkout to verify TLS (transfer it over the verified SSH connection for remote
browsing). In a disposable browser profile trust only this verified preview
certificate for the rehearsal; remove the trust with the profile at teardown.
On the machine running the browser, verify the issuer before signing in:

```sh
issuer=https://127.0.0.1:9443/realms/erp4us-preview
curl -fsS --noproxy '*' --max-time 5 --cacert /path/to/localhost.crt \
    "$issuer/.well-known/openid-configuration" |
    python3 -c 'import json, sys; data = json.load(sys.stdin); sys.exit(data["issuer"] != sys.argv[1])' "$issuer"
```

1. Open `http://127.0.0.1:4200/local-access` and choose **Sign in with
   Keycloak**. Expect `https://127.0.0.1:9443/realms/erp4us-preview` as issuer,
   an authorization callback at `http://127.0.0.1:4200/auth/callback`, then
   the signed-in workspace at `http://127.0.0.1:4200/`. Sign-out returns to
   `/local-access`. Verify the origin and path only; callback URLs carry
   values that must stay private. Do not use the local debug-token form.
2. With the synthetic `production` account, select NovaMotion and save
   a Sales draft for `CUS-ATLAS`, ten `NM-1000/A`, and a total of EUR 24,900.
   Confirm it, open **Check reservation**, then select **Plan and reserve
   materials** and **Send shortages to Procurement**. Expect a proposal
   ID and five shortage lines, including 12 EA of `NM-ENDPLATE`.
   The [pinned browser walkthrough](https://github.com/erp4us-org/erp4us-ui/blob/c852d99310c256a5273e8166fcef16ce605837f2/tests/preview-signin.spec.ts)
   gives the existing fixture inputs and assertions. No purchase issuance
   or receipt is expected on this default stack.
3. In a separate session, the `auditor` account must not be able to read
   NovaMotion manufacturing data. Confirm the standard browser configuration
   does not expose execution, current allocation or expected purchase supply
   evidence. Opening `http://localhost:4200/local-access` must not offer
   this Keycloak sign-in. Treat unexpected access as a stop condition; do
   not change preview origins, redirect allowlists or the ArticleApi
   loopback restriction to make sign-in work.

The two hosted suites establish the OIDC round trip on their respective
loopback pairs. Record the operator smoke separately, including the actual SSH
round trip if used; the hosted jobs did not exercise an SSH tunnel.

## Reset preflight and stop

1. Sign out and close the disposable browser profile, stop SSH forwarding (if
   used) and stop Angular with Ctrl-C.
2. Keep the Compose containers present and run the read-only preflight from
   the Platform checkout, using the same Backend checkout as the launcher:

   ```sh
   python3 scripts/rehearsal/reset_preflight.py --backend "$demo/erp4us" \
       --project erp4us-preview --profile default
   ```

   `default` means no active Compose profiles; the upstream launcher runs the
   seed jobs explicitly. The tool uses the local Unix socket and fixed,
   revision-checked Compose overlays. It checks project, working directory,
   overlays, service mounts and actual Engine ownership of the MongoDB,
   JetStream and Keycloak named volumes. It refuses detached or extra project
   volumes, custom/external stores, unexpected mounts and foreign attachments
   (including stopped containers). It does not read the generated env file or
   credentials. A refusal is a stop condition; after `down` there are no
   containers to corroborate volume ownership.
3. From the same Backend checkout and with the `preview` function above,
    run `preview down`. This preserves volumes and the private workspace. To
    resume, rerun the launcher and UI with the same configuration.

The operator preflight does not authorize deletion. A check of the current
Docker state cannot prevent another process changing ownership or configuration
between that check and the upstream reset. Use a fresh disposable daemon and
workspace for a clean dataset; never use global Docker prune.

The [hosted reset rehearsal](../../scripts/rehearsal/README.md#restricted-source-reset-and-reseed)
exercises the upstream reset on a fresh isolated runner. For an operator
reset on a retained host, exclusive lifecycle control and an independent
registration tying the disposable deployment and dataset to that host remain
unqualified. The rehearsal does not install a timer or qualify SSH/browser
acceptance, visitor isolation or `erpctl` update.

For the operator record, measure checkout-to-ready and launcher-to-ready
separately where possible, noting cold or reused build cache. Record disk
headroom before and after the build (`df -h`), the stack's single-snapshot
CPU/memory (`preview ps -q --status running | xargs -r docker stats --no-stream`,
after readiness), and host OS/architecture, Docker and Node versions.
Include the UI host process separately if measuring total use. The hosted
Platform material job took **22m 44s** end to end, including build, install,
browser and cleanup; this is neither startup latency nor host sizing evidence.
No isolated-host startup or resource measurement is available here.

## Artifact-only and readiness gaps

[`erpctl`](erpctl.md) is a separate artifact-only path: its development
`install` verifies the signed release inputs and pulls the exact digests for
**Master Data and MongoDB**. `start`, `stop`, `restart` and
`status --require-ready` control or inspect that installed project.
`update plan` and `update download` verify and prefetch a compatible signed
candidate; `update install` replaces Master Data and `update recover` reconciles
to the last committed release. The rehearsal also proves backup and restore
to an empty deployment on the same release. It does not update this source
stack, migrate the full platform or implement reset or uninstall. The
[CI CLI candidate](erpctl.md#try-a-ci-candidate-without-a-checkout) is just an
expiring executable artifact, without the signed manifest or service images.
The development toolchain images and the hosted test images likewise do not
constitute a platform distribution.

- [ ] Operator: record the pinned local start, loopback bindings, browser
  acceptance and denial, read-only reset preflight and stop. If a separate host is reviewed,
  repeat through the SSH forward and measure its resources under the actual
  demo workload. Hosting acceptance stays with [Backend #155](https://github.com/erp4us-org/erp4us/issues/155).
- [ ] Distribution owners: qualify a complete clean-host install with
  immutable, provenance-verified artifacts and a signed manifest
  ([Backend #144](https://github.com/erp4us-org/erp4us/issues/144),
  [#145](https://github.com/erp4us-org/erp4us/issues/145) and
  [Platform #2](https://github.com/erp4us-org/erp4us-platform/issues/2)).
- [ ] Lifecycle owners: prove full-stack update, backup/restore, recovery and
  scheduled demo-only reset with a versioned dataset
  ([Backend #140](https://github.com/erp4us-org/erp4us/issues/140),
  [#152](https://github.com/erp4us-org/erp4us/issues/152) and
  [#153](https://github.com/erp4us-org/erp4us/issues/153)). Receipt evidence
  alone does not establish order-to-delivery acceptance.
- [ ] Security and acceptance owners: establish server-side visitor isolation,
  reviewed ingress and identity configuration, and complete operational
  acceptance before public access ([Backend #150](https://github.com/erp4us-org/erp4us/issues/150),
  [#155](https://github.com/erp4us-org/erp4us/issues/155) and
  [#157](https://github.com/erp4us-org/erp4us/issues/157)). Coordinate any
  source or ownership cutover through [#190](https://github.com/erp4us-org/erp4us/issues/190).
