# Restricted-access development demonstrator

This is a disposable, synthetic NovaMotion workspace for one operator on a
dedicated Linux amd64 development host. The host can be local; the SSH path
below is for a separately approved isolated host. Loopback limits network
access, but other users and processes on either machine could reach its local
listeners. Use single-operator machines and a dedicated Docker daemon.

## Inputs and proof

| Input | Exact revision and use |
| --- | --- |
| Backend | [`54c17254677c7159e20c502fc682baeb0cc23194`](https://github.com/erp4us-org/erp4us/tree/54c17254677c7159e20c502fc682baeb0cc23194): use its Compose files, Preview identity recipe, launcher and synthetic seeds together. Build the owner and Keycloak images locally; MongoDB and NATS are pulled by the digests in Compose. |
| Standalone UI | [`3c9fc45254354a894f1b5ae23839fa70f1423a03`](https://github.com/erp4us-org/erp4us-ui/tree/3c9fc45254354a894f1b5ae23839fa70f1423a03): run the Angular dev server on Node `24.22.3` with `npm ci` and the checked-in proxy. |
| Identity and messaging SDK | [`4a70a6cd851de3d85a718b986c188ae4adea794f`](https://github.com/erp4us-org/erp4us-sdk/tree/4a70a6cd851de3d85a718b986c188ae4adea794f): resolved at build time by the pinned Backend's [Cargo.lock](https://github.com/erp4us-org/erp4us/blob/54c17254677c7159e20c502fc682baeb0cc23194/Cargo.lock). No separate operator SDK checkout or running SDK service. |
| Platform proof | [#52](https://github.com/erp4us-org/erp4us-platform/issues/52): require passing upstream main checks and all four hosted [source rehearsal](../../scripts/rehearsal/README.md) jobs on the exact candidate before adopting these pins. Until then use the [last qualified combination](../../scripts/rehearsal/README.md#source-pin-rollback). |

Record the exact Platform checkout (`git rev-parse HEAD`) alongside these
inputs. Keep all three source pins together and use the SDK revision in the
Backend lockfile. [SDK #33](https://github.com/erp4us-org/erp4us-sdk/pull/33)
completed the NATS envelope authority handoff; the Backend still locks both
SDK crates to the revision above.

The [source quickstart](https://github.com/erp4us-org/erp4us/blob/54c17254677c7159e20c502fc682baeb0cc23194/README.md#run-the-first-slice)
uses a synthetic token issuer for the Master Data slice. The operator path below
uses the Backend's existing `demo-start.sh` and real Preview
Keycloak. Use the Backend overlay set from that checkout throughout; see the
[Platform topology](container-topology.md) for the relationship between owners,
workers and stores.

The [earlier Platform material-allocation job](https://github.com/erp4us-org/erp4us-platform/actions/runs/47566063938/job/145817964611)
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

These earlier results apply to their original source pins. The Platform proof uses the isolated
`14200`/`19443` realm and identity/feature overlays; it tears down its own
project. The operator path uses the ordinary `4200`/`9443` realm and leaves
budget approval, issuance, receiving and execution proofs, material-evidence
planner, current allocation and expected purchase supply evidence disabled.
The host observer and replay profile are also omitted. The ordinary realm
does not create approver, issuer or receiver accounts. Keep these defaults
when reseeding; use the [existing automated proof](../../scripts/rehearsal/README.md#current-material-allocation-source-rehearsal)
for receipt evidence.

## Start a fresh workspace

Use a Linux amd64 host with Docker Engine 28+, the Compose and Buildx plugins,
Git, OpenSSL, curl, iproute2 (`ss`), Python 3.10+, Node `24.22.3` and its npm.
Use a fresh shell with no launcher, Docker, Git or Node/npm overrides and no
local or global configuration redirecting public source or package downloads.
The [hosted qualification](#hosted-qualification-and-resource-evidence) runs
only on a disposable GitHub-hosted runner. An operator session on a separate
host requires independent approval.

From the root of the reviewed Platform checkout, in Bash, create a private
workspace and fetch only the reviewed revisions:

```bash
set -e
platform=$PWD
git rev-parse HEAD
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
checkout erp4us 54c17254677c7159e20c502fc682baeb0cc23194
checkout erp4us-ui 3c9fc45254354a894f1b5ae23839fa70f1423a03

python3 -B "$platform/scripts/rehearsal/operator_preflight.py" \
    --backend "$demo/erp4us" --ui "$demo/erp4us-ui"

# Keep the launcher on the same dedicated local socket as the preflight.
export DOCKER_HOST=unix:///var/run/docker.sock DOCKER_CONFIG="$demo/docker"
cd "$demo/erp4us"
time sh scripts/demo-start.sh
cp ui/public/demo-oidc.json "$demo/erp4us-ui/public/demo-oidc.json"
cd "$demo/erp4us-ui"
npm ci
npm start -- --host 127.0.0.1 --live-reload=false --hmr=false
```

Stop if preflight refuses. It verifies clean pinned source roots, lockfiles
and SDK resolution, host and daemon architecture, tools and measured resource
headroom. The fixed `erp4us-preview` project must be empty and TCP ports
`4200`, `9443`, `8080`, and `8090`–`8094` free. Run on a dedicated local daemon
and ensure the workspace and Docker data-root filesystem are inspectable.
Preflight reports available memory, logical CPU count, load and free bytes;
these observations do not define sufficient resources for a cold build.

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
export DOCKER_HOST=unix:///var/run/docker.sock DOCKER_CONFIG="$demo/docker"
python3 -B "$platform/scripts/rehearsal/operator_preflight.py" \
    --backend "$demo/erp4us" --running
```

Set `platform` and `demo` to the same absolute paths in each shell. The
read-only check requires successful init jobs and running APIs and workers,
verifies Engine publications and host TCP listeners (including Angular), probes
Master Data, Manufacturing and Sales readiness, validates the TLS issuer and
checks the UI route. MongoDB and NATS must have no host port mappings. It
reuses the #44 reset-scope check without reading the generated Compose env.
A refusal or failed probe is a failed smoke; inspect only this project and
redact any shared diagnostics.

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
a different browser port: the [standalone UI identity client](https://github.com/erp4us-org/erp4us-ui/blob/3c9fc45254354a894f1b5ae23839fa70f1423a03/src/browser-identity.ts)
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
   The [pinned browser walkthrough](https://github.com/erp4us-org/erp4us-ui/blob/3c9fc45254354a894f1b5ae23839fa70f1423a03/tests/preview-signin.spec.ts)
   gives the existing fixture inputs and assertions. No purchase issuance
   or receipt is expected on this default stack.
3. In a separate session, the `auditor` account must not be able to read
   NovaMotion manufacturing data. Confirm the standard browser configuration
   does not expose execution, current allocation or expected purchase supply
   evidence. Opening `http://localhost:4200/local-access` must not offer
   this Keycloak sign-in. Treat unexpected access as a stop condition; do
   not change preview origins, redirect allowlists or the ArticleApi
   loopback restriction to make sign-in work.

Record the operator's complete SSH browser round trip and grant checks on
the actual operator workstation using the [acceptance record](#operator-acceptance-record).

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

## Hosted qualification and resource evidence

The `operator-entry` job in [Pinned runtime rehearsal](../../.github/workflows/runtime-rehearsal.yml)
runs `python3 scripts/rehearsal/operator_smoke_ci.py` on a fresh `ubuntu-24.04`
GitHub-hosted VM. It runs the pinned default launcher and standalone UI, checks
the source inputs, publication map, readiness and #44 read-only reset scope,
and stops the project without deleting volumes. The VM disposes of the
synthetic stack. It creates a public-key-only, loopback-only SSH server on that
VM for the test. The two fixed TCP forwards bind to a second loopback address
to avoid conflicts with the services and are checked with the original HTTP
origin and TLS issuer. Chromium uses a SOCKS forward in the same SSH session
so both browser URLs remain literal `127.0.0.1`. The entry smoke still checks
the real Keycloak login form and exact callback target. The journey then
reuses the pinned UI's Sales and auditor tests in separate disposable browser
contexts. It checks the actual callback navigation, both sign-outs, the
confirmed Sales order and reopened five-line shortage proposal, and the
auditor's `403` from the Manufacturing owner through the same browser proxy.
The forwarded public browser metadata must match the default realm and
client with no optional feature switches. Purchase issuance and receiving
are outside this journey.

The browser proof uses SSH SOCKS on one VM. The fixed TCP forwards separately
prove UI reachability and TLS-verified OIDC discovery. A VPS and a separate
operator workstation still need their own SSH, browser trust, workload and
capacity qualification.

Use the job log and step summary for these separate observations:

| Phase | Recorded evidence |
| --- | --- |
| Source and preflight | Exact Platform PR head and tested checkout (GitHub's PR merge commit), Backend, UI and SDK revisions, lock hashes, OS/architecture, tools and available memory, disk and CPUs. |
| Cold launcher and UI preparation | Source fetch time, launcher build-and-seed time, locked `npm ci` time and separate UI startup/readiness time. Build/seed and npm phases record before/after and two-second sampled minimum available host memory and free disk, plus interval-average host CPU busy percentage. |
| Ready, idle stack | One CPU/memory sample per running container, Angular process-group RSS (shared pages may be counted more than once), and host headroom before browser traffic. |
| SSH browser journey | `ssh-entry` records the fixed forwards and login-form check. `ssh-sales-and-sign-out` and `ssh-auditor-and-sign-out` record elapsed time, interval-average host CPU busy and before/after and two-second sampled minimum headroom. The corresponding `-passed` markers indicate completed assertions. Playwright output and captures are disabled to keep credentials and callback query strings out of evidence. |

Workspace and Docker data-root free bytes may refer to the same filesystem;
do not sum them. Host memory/disk samples include other runner activity and
may miss short peaks. Neither these measurements nor the older 22m 44s
material-allocation job establish that any particular VPS fits. For approved
operator hosting, record the same phases under the actual demo workload and
note cache state. Until then, host capacity and public access remain unqualified.

## Operator acceptance record

For the separately approved single VPS and the actual operator workstation,
record each item as **pass**, **fail**, or **not run**, with the date, exact
source revisions and a reference to redacted evidence. Keep hosted evidence
separate. Stop on any failed readiness, identity, authorization or reset
scope check.

- [ ] Fresh pinned sources, free Preview ports before startup, and expected
  loopback publications and public OIDC metadata after startup.
- [ ] Host capacity during build/seed, UI preparation and startup, ready idle
  and browser use. Record cache state, sampled minima, elapsed times,
  and unavailable measurements. Keep workspace and Docker disk readings
  separate; compare observed headroom to the proposed host envelope.
- [ ] Workstation SSH host key, fixed forwards and TLS-verified issuer.
  Complete Keycloak sign-in and sign-out for the production and auditor
  sessions; verify the exact callback origin and the auditor's owner denial.
- [ ] Read-only reset scope and normal stop. Record destructive reset/reseed
  separately; require independent authorization for that disposable dataset.

Share only revisions, numerical measurements and pass/fail observations.
Exclude host and account identifiers, absolute paths, credentials, generated
env files, callback query strings, browser traces and raw logs.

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

- [ ] Operator: complete the [acceptance record](#operator-acceptance-record).
  Hosting acceptance stays with [Backend #155](https://github.com/erp4us-org/erp4us/issues/155).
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
