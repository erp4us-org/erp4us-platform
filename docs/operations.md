# Operations

Installing, updating, backing up and stopping erp4us (synthetic data only; no
production release yet). The release manifest is [`images.lock`](../images.lock): every
erp4us image pinned by digest, versioned together with `compose.yaml` in this repository.

## Ground rules

- Linux amd64, Docker Engine + Compose plugin, a local Unix-socket daemon. Use
  one daemon and one Compose project name for the life of an installation.
- Images are pulled by the digests in `images.lock`; hosts never build. Only Caddy
  publishes a port, on loopback unless `init --listen` says otherwise.
- Keep `.erp4us/` (generated credentials, TLS keys) private (mode `0700`/`0600`),
  out of Git and logs.
- Never run `docker compose down --volumes` on a retained installation.

## Self-hosted install

The [README quickstart](../README.md#quickstart) runs `erpctl init` and `erpctl up` in
the erp4us-platform directory. `init` writes everything into `.erp4us/` (git-ignored,
`0700`): `deployment.json` and `stack/` with

| File | Content |
|---|---|
| `compose.env` (`0600`) | Host, port, listen address and every database, NATS, Keycloak and S3 secret |
| `admin-password` (`0600`) | First-login password of the Keycloak user `admin` (temporary) |
| `secrets/` | Garage, model gateway and TLS keys, the Keycloak realm with `admin` |
| `tls/ca.pem` | Local CA of the site and gateway certificates; its key is not kept |
| `identity-policy.json` | Issuer, the first administrator `admin` (company `ddcae139…`) and `principals_file`, where Registry keeps everyone's roles |
| `workspace-models.json`, `approval.json`, `demo-oidc.json` | Assistant, observer and Workspace sign-in settings |

Files mounted into containers are `0644` inside the private directory because the
containers run as other users. `.erp4us/` is the only copy of the secrets, so back it
up together with the volumes (see [Update, backup and restore](#update-backup-and-restore)). `init --host erp.example.com [--port 443] [--listen 0.0.0.0]` sets the
public name; the certificate comes from the local CA, so import `tls/ca.pem` in browsers
or put a trusted TLS proxy in front. Re-running `init` changes nothing; other settings
require a new directory.

`up [--profile sales|purchasing|inventory|manufacturing|diagnostics|all]` pulls the
images in `images.lock`, starts the core (MongoDB, NATS, Keycloak with PostgreSQL,
Master Data, Registry with the model gateway, Documents with Garage, Workspace UI, Caddy)
plus the profiles and waits until every health check passes. Only Caddy publishes
ports, and `up` prints the administration endpoints and whether they are exposed. `down` stops everything and keeps the data; `down --volumes` deletes it.
`compose -- ARGS` runs any Compose subcommand, e.g. `erpctl compose -- logs keycloak`.

Users sign in through Keycloak at `https://HOST/` and are signed out after 2 hours without
activity, at the latest after 12 hours (set on every start by `identity-setup`). The Keycloak administration console is
not served there: it is at `https://HOST:8444/admin/`, published on 127.0.0.1 only (user
`admin`, password `KEYCLOAK_ADMIN_PASSWORD` in `compose.env`). From another machine, open
an SSH tunnel (`ssh -L 8444:127.0.0.1:8444 SERVER`) and let HOST resolve to 127.0.0.1 there.
`erpctl up --expose-keycloak-admin` publishes it on the listen address instead; `update`
keeps the choice of the last `up`.

Users and roles are managed in the Workspace (Administration → Users and Roles) or with
the users API of Registry (`/v1/admin/users`, `/v1/admin/roles`). Keycloak keeps the
accounts; Registry keeps who has which role and writes the effective grants to the
`identity-principals` volume, which every owner re-reads within seconds. On its first
start Registry gives `admin` the Administrator role. Registry reaches Keycloak with the
client `erp4us-users` (realm-management `view-users`, `manage-users`, `view-events`),
whose secret `KEYCLOAK_USERS_CLIENT_SECRET` is in `compose.env`; `identity-setup` creates
or updates that client on every start.

For the first administrator and for scripts, the same works on the command line while
the stack runs: `erpctl user add --email E --first-name F --last-name L --role purchasing`
(prints the first password once), `erpctl user remove --email E`, `erpctl user list` and
`erpctl role list`. They run Registry's own checks inside its container, so the last user
administrator cannot be removed there either (exit status 10).

`erpctl demo-data [--profile machine-builder|small-shop] [--users FILE]` loads the Backend's synthetic seed (articles, partners, stock, open quotations) into an empty company through the owner APIs and applies roles and users from an operator file (see `--help`); `erpctl reset` deletes the data volumes but keeps `.erp4us/`, only on a deployment created with `erpctl init --disposable`, and asks for the host name unless `--yes`.

On a disposable deployment the users file may mark one user as the public demo account. Its password may be shorter than 12 characters, and the Keycloak login page shows "Demo access: EMAIL / PASSWORD" with a "Sign in as demo" button that fills in and submits the normal login form:

```json
{"roles": [{"name": "Visitor", "areas": {"*": "all", "administration": "read"}}],
 "users": [{"email": "demo@demo.example.com", "first_name": "Demo", "last_name": "User",
            "roles": ["Visitor"], "password_file": "demo.pw", "public_demo": true}]}
```

(`echo -n demo > demo.pw; chmod 600 demo.pw` next to the file.) The login name is the email. `demo-data` then sets the realm's password policy to `length(N) and notUsername` for a password of N < 12 characters, selects the login theme `erp4us-demo-v1`, stores the account in the realm attributes that theme reads and sets the account's password from the file on every run, also for an existing account; its role comes from the file as for any user. Without `public_demo` in the file it puts back `length(12) and notUsername` and `erp4us-v1`. `demo-data` refuses `public_demo` on a deployment that is not disposable, and more than one such user; those keep the standard policy. `erpctl reset` starts with the standard realm again; run `demo-data --users` afterwards.

The assistant uses a deterministic test model until a provider is configured: copy
`infrastructure/local-services/models.provider.example.yaml` outside Git, then set
`ERP4US_MODEL_GATEWAY_CONFIG` (the copy), `ERP4US_MODEL_PROVIDER_KEY_FILE` (a file with
the provider key) and `ERP4US_MODEL_EGRESS_INTERNAL=false` in `compose.env`, set the
prices in `workspace-models.json` and run `erpctl up` again.

Company mail is off until `secrets/mail.json` (or the file named by `ERP4US_DOCUMENTS_MAIL_FILE` in `compose.env`) lists one mailbox per company as `[{"tenant_id", "organization_id", "imap": {"host", "port", "tls": "tls|starttls|none", "user", "password", "folder"}, "smtp": {"host", "port", "tls", "user", "password", "from"}}]`; keep it outside Git, then run `erpctl up` and use Administration's mailbox test.
Administrators can instead set a company's mailbox in Administration → Mail; the passwords are encrypted with `secrets/documents-mail.key`, which erpctl creates once and the backup keeps (without it they must be entered again), and the mail file still wins for the companies it lists.

Development fallback: while `images.lock` lacks published images, `up --build-from
BACKEND_CHECKOUT --ui-from UI_CHECKOUT` builds them with `compose.build.yaml` as
`erp4us-local/*:dev`. Never use those images in production.

## Update, backup and restore

`images.lock` is the release: a new erp4us-platform checkout (`git pull`) brings new
image digests, Compose services and administrator permissions. `erpctl update` applies it
to the installation: it adds settings that the new release generates and the installation
lacks to `compose.env` (existing values stay), gives the user `admin` the permissions of
`infrastructure/identity/administrator.json` in `identity-policy.json` (other users stay
as they are), pulls the images and recreates the remembered profiles, then waits for
health. It reports the new settings and the changed images. Take a backup first.

`erpctl backup create` stops the stack for the time of the copy, writes
`.erp4us/backups/TIMESTAMP/` (`0700`) and starts the stack again. The bundle holds
`stack.tar` (settings, secrets, certificates), one archive per volume (MongoDB, NATS,
Keycloak's PostgreSQL, Garage, the identity keys), the `images.lock` it ran and
`backup.json` with the SHA-256 of every file. Copy the directory off the host.
`erpctl backup verify DIR` checks the files against `backup.json` without Docker.

`erpctl --root NEW backup restore DIR` restores into an empty deployment: it verifies the
bundle, requires the platform checkout to have the same `images.lock` (check out the
matching release first, then `update`), creates `NEW` if needed, refuses an existing
`stack/` or existing volumes, restores the files and volumes and starts the backed-up
profiles. Users sign in with their passwords from the time of the backup. To restore on
the same host, `down` the old deployment first; it keeps its data until
`down --volumes`.

## Single services from the admin panel

With the `diagnostics` profile, the admin panel lists per service the installed image,
the one `images.lock` names and the previous one, and can restart, update or roll back
one service after a confirmation. Diagnostics hands these to the host agent:

```sh
erpctl agent    # keep running, e.g. as a systemd service of the operator user
```

It listens on `.erp4us/stack/agent/agent.sock` and admits only the Diagnostics
container (user 10001). An update pulls the image of the checked-out `images.lock`
(`git pull` first), recreates the service's containers and waits for health; if they do
not become healthy it returns them to the previous image. Master Data, Registry,
Documents, the Workspace UI, Sales, Purchasing, Inventory and Manufacturing are offered;
Diagnostics, Keycloak and the one-shot jobs follow `erpctl update`. The agent logs every
operation with the acting user on stderr and keeps the latest 50 in
`stack/agent-history.json`, which the panel shows.

The agent is off unless started. It runs with the operator's Docker access, so it
accepts only these three operations on the services above. It takes the target image from
`images.lock` or the recorded previous image, never from the request. It listens on no
network port, and it admits only the Diagnostics container's user by kernel peer
credentials. A later `up` or `update` brings every service
to `images.lock` again.

### The whole stack to a newer release

Confirming a release automatically pauses access before the backup. No extra switch
or message is needed. A direct `erpctl update` also pauses access. A healthy update
reopens access unless maintenance was already on. After failure or rollback, check
`erpctl maintenance status` and service health before `erpctl maintenance off`.
System can briefly lose its connection when its own services restart.

When platform `main` has a newer release (the agent fetches it hourly), the admin panel
offers to update the whole installation after a confirmation. The agent runs one fixed
sequence: check free disk space (4 GiB), `erpctl backup create`, fast-forward the platform
checkout to the release tag, download the `erpctl` of `erpctl-latest` (checked against its
SHA-256) into `stack/bin/erpctl` and run its `update`, which waits for health. If anything
after the backup fails, it resets the checkout and runs `update` again with the current
erpctl. The backup stays. It only updates to the newest release it found itself, and only
from a checkout without local commits. After a verified update the agent exits so that
systemd starts it again; point `ExecStart` at `stack/bin/erpctl` to run the new erpctl.

Example unit `/etc/systemd/system/erp4us-agent.service` (adjust user and paths):

```ini
[Unit]
Description=erp4us host agent
After=docker.service

[Service]
User=erp4us
WorkingDirectory=/opt/erp4us-platform
ExecStart=/usr/local/bin/erpctl agent
Restart=always

[Install]
WantedBy=multi-user.target
```

## erpctl

Build: `cargo build --locked --release -p erpctl`. Global flags: `--root DIR`
(default `.erp4us`, private, operator-owned), `--platform-dir DIR` (default `.`) and
`--output text|json`.
Errors go to stderr as `{code, message}`; check the exit code first.

| Command | Purpose |
|---|---|
| `version`, `doctor` | CLI version; check config, Compose plugin and `/var/run/docker.sock`. |
| `init [--host --port --listen] [--dry-run]` | Create `deployment.json` (deployment ID) and the stack secrets in `stack/`. |
| `up [--profile …] [--build-from DIR --ui-from DIR] [--wait-timeout 600]`, `down [--volumes]`, `compose -- ARGS` | Run the self-hosted stack (see above). |
| `update [--wait-timeout 600]` | Bring the installation to this platform checkout. |
| `maintenance on --reason "…" [--until 2030-01-02T18:00:00+01:00]` | Pause work. The reason and estimated end are public. The estimate never ends maintenance. |
| `maintenance status` / `maintenance off` | Inspect the hold or reopen access, even if the application is down. |
| `agent` | Serve single-service restarts, updates and rollbacks for the admin panel. |
| `backup create`, `backup verify DIR`, `backup restore DIR` | Back up, check and restore the whole installation. |
| `config validate`, `config show` | Inspect local metadata. |

Exit codes: `2` usage, `3` I/O, `4` damaged backup, `5` images not published or backup of
another release, `6` invalid input, `7` not initialized, `8` conflict (also: restore target
not empty), `9` Docker or readiness failure. Docker and Compose
print their own output, so the cause of a failure is on stderr.

## TLS and public ingress

Caddy (`proxy`) is the only published port, `127.0.0.1:443` by default. Stores and
owner ports are never published.

For the public demo, Traefik terminates client TLS on the external interface
address (not wildcard `:443`) with one exact router per hostname, then
re-encrypts to `https://127.0.0.1:443` with a `serversTransport` per host
(`serverName` = hostname, `rootCAs` = private edge CA, verification on,
`passHostHeader: true`, no path rewrite). Add per-client rate limiting (e.g.
5 req/s, burst 20), finite timeouts and a 16 KiB body limit; do not trust
forwarded headers or attach retries.

Put Docker data (including containerd snapshots and logs) on a hard-capped
filesystem, use `local` logging with `max-size=10m`, `max-file=3`, and close
both routers at 75 % of the cap or on any store/health failure. To stop the
public demo: disable both Traefik routers, verify they are closed, then
`erpctl down`. Reopen only after `erpctl up` reports the stack healthy.

## Container topology

`compose.yaml` holds the self-hosted stack; services without a profile are the core.
One MongoDB holds a logical database per owner (single-member replica set, no
failover); one NATS with JetStream carries events.

| Service | Role | Profile | Volume |
|---|---|---|---|
| `mongo` (+ `mongo-init`, `mongo-users`) | Database, replica set and per-owner users | core | `mongo-data` |
| `nats` (+ `delivery-init`), `article-relay`, `article-receipts` | Broker, streams; Article outbox → NATS → receipts | core | `jetstream-data` |
| `keycloak` (+ `keycloak-db`, `identity-keys`) | Login; realm keys published to the owners | core | `keycloak-db`, `identity-keys` |
| `master-data`, `documents` (+ `object-storage`) | Articles, partners, images; documents on Garage | core | `object-data` |
| `registry` (+ `registry-peer`, `model-gateway`, `model-mock`) | Assistant behind the TLS LiteLLM gateway | core | `registry-ledger` |
| `ui`, `proxy` | Workspace UI and Caddy, the only published port | core | — |
| `sales`, `sales-relay` | Quotations, orders; publishes confirmed orders | `sales` | — |
| `procurement`, `procurement-worker` | Purchase proposals and orders | `purchasing` | — |
| `inventory`, `inventory-worker`, `inventory-plan-relay` | Stock, reservations, receipts, shipments | `inventory` | — |
| `manufacturing` | Products, BOMs, production runs | `manufacturing` | — |
| `diagnostics` | Health/runtime reads | `diagnostics` | — |

Validate without starting:
`python3 -B tests/integration/self_host.py --erpctl target/debug/erpctl --check-config`.
