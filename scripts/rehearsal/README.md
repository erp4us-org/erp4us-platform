# Cross-repository rehearsals

These scripts check out exact public revisions of the Backend
([erp4us](https://github.com/erp4us-org/erp4us)), the Workspace UI
([erp4us-ui](https://github.com/erp4us-org/erp4us-ui)) and their locked SDK,
build them on a **disposable** Docker daemon, and run them against Platform's
Compose files with synthetic data and real Preview Keycloak sign-in. They are
how Platform proves that a set of pins works together. They are not an
installer; see [docs/operations.md](../../docs/operations.md) for that.

Every launcher creates its own Compose project and removes it (including
volumes) at the end, or on Ctrl-C in `--serve` mode. Never point them at a
daemon or project that holds data you want to keep.

## Requirements

- Linux amd64 host with Docker Engine, Buildx and Compose v2, Git, OpenSSL,
  Python 3.10+, Node `24.22.3` with npm.
- Browser lanes also need Playwright's Chromium system libraries and fonts.
- Disk space under `$TMPDIR` for source checkouts, npm and Chromium downloads,
  plus Docker build cache.
- Free loopback ports for the launcher you run (Workspace `4200` or HTTPS
  `14201`, Keycloak `9443`, owner APIs `18180`, `18190`, `18192`–`18194`).

## Inputs and environment

| Input | Meaning |
|---|---|
| [`scenario-v1.json`](scenario-v1.json) | Pinned Backend/UI/SDK revisions, synthetic fixtures, seed commands and owner test entry points for `runtime.sh`. Checked by `validate_scenario.py` and `tests/integration/test_rehearsal_scenario.py`. Change pins and runners together. |
| [`qualified_identity.py`](qualified_identity.py) | Digest of the qualified Preview Keycloak image used by `--qualified-identity`. |
| [`seed-profile-v1.json`](seed-profile-v1.json), [`novamotion_v2.py`](novamotion_v2.py) | Synthetic NovaMotion seed profiles (v1, v2 six-company catalog). |
| `COMPOSE_PROJECT_NAME` | Optional; must name an empty project. Launchers pick a random name otherwise. |
| `TMPDIR` | Disposable storage for checkouts, downloads and generated identity. |
| `DOCKER_HOST` | Local Unix socket; defaults to `/var/run/docker.sock`. |

No secrets are needed: launchers generate synthetic credentials and print the
path of a login file (accounts `production`, `auditor`, …) when serving.

## Entry points

| Script | What it rehearses | Called by |
|---|---|---|
| `runtime.sh [--check-config \| --erpctl PATH]` | Builds the seven owner images at the pinned Backend, runs the upstream integration tests and the UI's manual-purchase browser test on Platform Compose, then `tests/integration/erpctl_install.py` (signed install, update, recovery, backup). `--erpctl` reuses a prebuilt CLI. | `runtime-rehearsal.yml` (`pinned-runtime`) |
| `classified_catalog.py [--check-config]` | Classified NovaMotion catalog with scoped OIDC. | `pinned-runtime` |
| `exact_plan_grants.py` | NATS subject, durable and grant checks across restart. | `exact-plan-grants` (every run) |
| `material_allocation.py --qualified-identity [options]` | Order → material plan → purchase → receipt, quotes, Article search, v2 catalogs, and the joined source Workspace (`--source-workspace DIR`). `--check-config` renders only. | `material-allocation` lanes (nightly, dispatch) |
| `automation_receiving.py --qualified-identity [--warehouse-history] [--numbered-purchase]` | Scoped Automation order through receiving, production and dispatch. | `material-allocation` (`v1-automation-receiving`) |
| `article_pim.py [--check-config \| --serve \| --artifacts DIR] [--qualified-identity]` | Article PIM in the static HTTPS Workspace with private object storage. | `article-pim` lane (dispatch) |
| `workspace_assistant.py [--check-config \| --serve \| --artifacts DIR] [--qualified-identity]` | Workspace assistant and AI & Models with a private Registry and mock model. | `workspace-assistant` (dispatch) |
| `workspace_shortage.py [--check-config \| --serve \| --artifacts DIR] [--qualified-identity]` | Shortage inbox over HTTPS/OIDC. | `workspace-shortage` (dispatch) |
| `reset_reseed_ci.py` | Upstream destructive reset and reseed of the default Preview, twice. | `reset-reseed` (nightly) |
| `operator_smoke_ci.py` | Times and smokes the ordinary Preview launcher. | `operator-entry` (nightly) |
| `operator_preflight.py --backend DIR (--ui DIR \| --running \| --sample PHASE)` | Read-only host and pin checks before/after starting the default Preview. | manual |
| `reset_preflight.py --backend DIR --project NAME --profile NAME` | Read-only reset scope inspection for the default Preview. | manual, `test_reset_preflight.py` |
| `scan_qualified_identity.py` | Rescans the qualified Keycloak digest with fresh advisory data. | `qualified-identity-scan.yml` (daily) |

The remaining `*.py`, `*.ts`, `*.conf` and `compose.*.yaml` files are phases,
browser tests and overlays used by these launchers.

`runtime-rehearsal.yml` runs `exact-plan-grants` on every PR and push. Nightly
(or dispatched with `full_rehearsal=true`) it runs all material-allocation
lanes plus `pinned-runtime`, `reset-reseed`, `operator-entry` and
`alpha-bundle` (`tests/integration/erpctl_alpha_bundle.py`,
`tests/integration/alpha_model_fixture.sh`). Other dispatch inputs
(`source_*`, `article_pim`, `workspace_assistant`, `workspace_shortage`,
`numbered_purchase`) select focused lanes. The `rehearsal` job is the required
check that verifies the expected results and skips.

## Run locally

Base rehearsal (builds its own `erpctl` unless `--erpctl` is given):

```sh
bash scripts/rehearsal/runtime.sh
bash scripts/rehearsal/runtime.sh --check-config   # pins and Compose models only
```

## Joined local developer stack

One command builds the pinned owners and Workspace from source, seeds the
NovaMotion fixtures, runs the browser checks and then keeps the stack up:

```sh
python3 -B scripts/rehearsal/material_allocation.py --qualified-identity \
  --source-workspace "$PWD/.sortie/novamotion-joined" --company-history quick \
  --article-documents --model-routing --partial-fulfillment --shortage-inbox \
  --managed-kanban --bounded-build --serve
```

- Open `https://workspace.novamotion.localhost:14201/local-access`, trust the
  printed fixture certificate in a throwaway browser profile only, and sign in
  with an account from the printed login file (`production`, `auditor`).
- Screenshots and receipts land in the `--source-workspace` directory.
- `--company-history rich` loads the large fixture (10,000 Articles);
  `--bounded-build` limits build parallelism for small hosts;
  `--isolated-sandbox` adapts to a daemon without host bind mounts.
- Ctrl-C stops the session and deletes the project volumes. To move to newer
  pins, check out the next reviewed Platform commit and rerun; there is no
  data migration between runs.
- Leave out `--serve` for an automated run that tears down after verification.

The same lane can be run hosted:

```sh
gh workflow run runtime-rehearsal.yml --ref BRANCH \
  -f source_article_documents=true -f source_model_routing=true \
  -f source_partial_fulfillment=true -f source_shortage_inbox=true \
  -f source_managed_kanban=true -f source_history=quick
```
