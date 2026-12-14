"""Serve quick NovaMotion source capabilities through one disposable HTTPS Workspace."""

from base64 import b64encode
from functools import partial
from hashlib import sha256
import json
from pathlib import Path
import runpy
import shutil
import signal
import subprocess
from uuid import UUID, uuid5

from article_pim import wait_https
from novamotion_v2 import (
    HERE, HTTPS_ISSUER, LEGACY_ORGANIZATION, REFERENCE_COMPANY, WORKSPACE_HTTPS_PORT, WORKSPACE_ORIGIN,
    prepare_https_identity, prepare_memberships,
)
import source_documents
import source_model_routing
from source_workspace_sandbox import IDENTITY_START_TIMEOUT
from workspace_assistant import report_images, wait_registry
from workspace_model_fixture import write_json
import workspace_shortage


OWNERS = ("master-data", "manufacturing", "procurement", "sales", "inventory")
PARTIAL_UI = "c3c9b4a754ef67aee4f32b7b3a49f4ce2d3928e6"
KANBAN_UI = "dc079c44b64431b0a62d62c1ac529181e3017d5e"
# Reviewed UI #291: central Documents overview and reusable business-record panel.
JOINED_UI = "ca5b3e2501dbb8a7a64701c4a5103533431c2d60"
KANBAN_WAREHOUSE = str(uuid5(UUID(LEGACY_ORGANIZATION), "novamotion-managed-kanban-v1"))
PARTIAL_WAREHOUSES = ("PF-SHIPPING", "PF-SOURCE", "PF-SECOND")
PARTIAL_READ = ("sales.order.read", "inventory.reservation.read", "inventory.warehouse-stock.journal.read")
ANGULAR_BUILD_ENV = {"NG_BUILD_MAX_WORKERS": "1", "UV_THREADPOOL_SIZE": "1", "NODE_OPTIONS": "--v8-pool-size=1"}


def bound_source_builds(backend, ui, *, shortage_inbox):
    """Keep the pinned recipes, with bounded compiler parallelism in temporary checkouts."""
    for service in (*OWNERS, "registry", "documents"):
        recipe = backend / "services" / service / "Dockerfile"
        limit_build_stage(recipe, " AS chef", {"CARGO_BUILD_JOBS": "1"})
    # Shortage copies the Inventory recipe during prepare().
    if shortage_inbox:
        limit_build_stage(backend / "Dockerfile.workspace-shortage-fixture", " AS chef", {"CARGO_BUILD_JOBS": "1"})
    limit_build_stage(ui / "Dockerfile", " AS build", ANGULAR_BUILD_ENV)


def limit_build_stage(recipe, stage, settings):
    lines = recipe.read_text(encoding="utf-8").splitlines(keepends=True)
    [index] = [index for index, line in enumerate(lines) if line.startswith("FROM ") and line.rstrip().endswith(stage)]
    lines.insert(index + 1, "ENV " + " ".join(f"{name}={value}" for name, value in settings.items()) + "\n")
    recipe.write_text("".join(lines), encoding="utf-8")


def compose_model(compose, env, cwd, *, include_profiles=False):
    profile = ["--profile", "*"] if include_profiles else []
    return json.loads(subprocess.check_output(
        [*compose, *profile, "config", "--format", "json"], cwd=cwd, env=env, timeout=30,
    ))


def report_runner_requirements(phase, model):
    """Report the requirements that matter on named-test-volume-only runners."""
    print(f"Joined source Workspace Compose requirements ({phase}):")
    security_options = []
    for name, service in sorted(model["services"].items()):
        targets = sorted(
            (mount["target"], "ro" if mount.get("read_only") else "rw")
            for mount in service.get("volumes", []) if mount["type"] == "bind"
        )
        if targets:
            mounts = ", ".join(f"{target} ({mode})" for target, mode in targets)
            print(f"  Host bind mounts for {name}: {mounts}")
        if service.get("security_opt"):
            security_options.append(name)
    if security_options:
        print(f"  Container security options required by: {', '.join(security_options)}")


def partial_warehouses():
    return {code: str(uuid5(UUID(LEGACY_ORGANIZATION), f"novamotion-partial-v1:{code}"))
            for code in PARTIAL_WAREHOUSES}


class SourceWorkspaceHttps:
    def __init__(self, *, documents, model_routing, partial_fulfillment=False, shortage_inbox=False,
                 managed_kanban=False):
        self.documents = documents
        self.model_routing = model_routing
        self.partial_fulfillment = partial_fulfillment
        self.shortage_inbox = shortage_inbox
        self.managed_kanban = managed_kanban
        self.shortage = None
        self.capabilities = tuple(module for enabled, module in (
            (documents, source_documents), (model_routing, source_model_routing),
        ) if enabled)
        pins = source_documents if documents else source_model_routing
        self.backend_revision = pins.BACKEND
        self.ui_revision = pins.UI
        self.combined_sales_directory = partial_fulfillment or shortage_inbox or managed_kanban
        if self.combined_sales_directory:
            self.ui_revision = PARTIAL_UI
        if managed_kanban:
            self.ui_revision = KANBAN_UI
        self.full_joined = partial_fulfillment and shortage_inbox and managed_kanban
        if self.full_joined:
            self.ui_revision = JOINED_UI
        self.store_overlays = tuple(module.STORE_OVERLAY for module in self.capabilities)
        if shortage_inbox:
            self.store_overlays += (workspace_shortage.STORE_OVERLAY,)

    def prepare(self, work, backend, ui, identity, manifest, env):
        prepare_https_identity(backend, identity)
        prepare_memberships(backend, identity, HTTPS_ISSUER, company_reference=True,
                            company_history=True, source_workspace=True)
        catalog = json.loads(manifest.read_text())
        tenant = catalog["tenant"]
        [neighbor] = [company["organization"] for company in catalog["companies"]
                      if company["prefix"] == REFERENCE_COMPANY]
        scope = {"tenant": tenant, "organization": LEGACY_ORGANIZATION, "otherOrganization": neighbor}
        preview = runpy.run_path(str(backend / "scripts/preview-identity.py"))
        users = preview["USERS"]
        policy_path = identity / "identity-policy.json"
        policy = json.loads(policy_path.read_text())
        if self.full_joined:
            scope["actorNames"] = {"production": "Demo Production", "auditor": "Demo Auditor"}
            write_json(work / "session-display-names.json", {
                policy["principals"][users[role]]["actor_id"]: name
                for role, name in scope["actorNames"].items()
            })
        for role in ("production", "auditor"):
            [grant] = [grant for grant in policy["principals"][users[role]]["grants"]
                       if (grant["tenant_id"], grant["organization_id"]) == (tenant, LEGACY_ORGANIZATION)]
            for module in self.capabilities:
                grant["permissions"] = list(dict.fromkeys([*grant["permissions"], *module.GRANTS[role]]))
            if self.full_joined:
                # The central list requires a separate grant; linked record reads do not.
                grant["permissions"].append("documents.directory.read")
            if self.partial_fulfillment:
                # Only the operator can post an internal transfer. The
                # auditor's grants are restricted to reads in this scope.
                grant["permissions"].extend(
                    ("inventory.warehouse-stock.transfer",) if role == "production" else PARTIAL_READ
                )
            if self.managed_kanban:
                grant["permissions"].append("inventory.kanban.read")
                if role == "production":
                    grant["permissions"].extend((
                        "inventory.kanban.setup", "inventory.kanban.signal", "inventory.kanban.fulfill",
                        "inventory.warehouse-stock.reservation.read",
                    ))
        if self.partial_fulfillment:
            write_json(work / "partial-scope.json", scope | {"warehouses": partial_warehouses()})
        if self.managed_kanban:
            write_json(work / "kanban-scope.json", scope | {"warehouse": KANBAN_WAREHOUSE})
        if self.shortage_inbox:
            # Production already has both reads in Automation. Give the
            # auditor only those same two reads there, for personal state.
            policy["principals"][users["auditor"]]["grants"].append({
                "tenant_id": tenant, "organization_id": neighbor,
                "permissions": workspace_shortage.EVIDENCE_READ,
            })
            [timber] = [company["organization"] for company in catalog["companies"] if company["prefix"] == "NM2-TIM"]
            shortage_scope = workspace_shortage.prepare_evidence(
                backend, tenant, neighbor, timber, users, preview["OTHER"][0], joined=True,
            )
            self.shortage = workspace_shortage.ShortageFixture(work, shortage_scope)
            env.update(self.shortage.environment(work, backend, self.backend_revision))
        write_json(policy_path, policy)
        oidc = {
            "workspaceOrigin": WORKSPACE_ORIGIN, "issuer": HTTPS_ISSUER, "clientId": "erp4us-workspace",
        }
        # Keep the standalone assistant affordance. The joined browser
        # exposes model administration through its verified grant.
        if self.model_routing and not self.documents:
            oidc["workspaceAssistant"] = True
        if self.shortage_inbox:
            oidc["workspaceNotifications"] = True
        write_json(work / "demo-oidc.json", oidc)

        env = env | {
            "ERP4US_UI_PUBLIC_OIDC_FILE": str(work / "demo-oidc.json"),
            "ERP4US_UI_RUNTIME_IMAGE": f"{env['COMPOSE_PROJECT_NAME']}-workspace",
            "ERP4US_SOURCE_PARTIAL_FULFILLMENT": "1" if self.partial_fulfillment else "0",
        }
        if self.documents:
            env.update(source_documents.prepare(
                work, backend, ui, scope, ui_revision=self.ui_revision,
            ))
        if self.model_routing:
            env.update(source_model_routing.prepare(
                work, backend, ui, scope, users["production"], self.backend_revision, self.ui_revision,
            ))
        return env

    def https_model(self, compose, ui):
        overlays = [HERE / "compose.manual-draft.yaml", ui / "runtime/compose.yaml",
                    ui / "runtime/compose.oidc.yaml"]
        if self.documents:
            overlays.append(HERE / "compose.source-documents.yaml")
        if self.model_routing:
            # Compose replaces the edge's server config by mount target. The
            # assistant config also includes the Documents routes when mounted.
            overlays.extend((HERE / "compose.workspace-assistant.yaml", HERE / "compose.source-model-routing.yaml"))
        if self.shortage_inbox:
            overlays.append(workspace_shortage.RUNTIME_OVERLAY)
        if self.full_joined:
            overlays.append(HERE / "compose.source-joined-names.yaml")
        return [*compose, *(arg for overlay in overlays for arg in ("-f", str(overlay)))]

    def check_networks(self, compose, env, cwd):
        model = compose_model(compose, env, cwd)
        services = model["services"]
        ports = sorted((name, port.get("host_ip"), str(port["published"]))
                       for name, service in services.items() for port in service.get("ports", []))
        expected = [("preview-identity", "127.0.0.1", "9443"),
                    ("workspace-https", "127.0.0.1", str(WORKSPACE_HTTPS_PORT))]
        ingress = {name for name, service in services.items() if "ingress" in service.get("networks", {})}
        if (ports != expected or ingress != {"preview-identity", "workspace-https"}
                or not model["networks"]["default"].get("internal")):
            raise RuntimeError("The source Workspace must publish only Keycloak and Workspace HTTPS on loopback")
        sales_flag = services["sales"]["environment"].get("ERP4US_PARTIAL_FULFILLMENT_REFERENCE")
        if sales_flag != ("1" if self.partial_fulfillment else "0"):
            raise RuntimeError("The Sales partial-order routes must follow the source fixture option")
        if self.documents:
            source_documents.check_networks(model)
        if self.model_routing and (
            set(services["registry-peer"]["networks"]) != {"default"}
            or services["registry"].get("network_mode") != "service:registry-peer"
        ):
            raise RuntimeError("Registry and its mock must share a private network namespace")
        if self.shortage_inbox and (
            services["shortage-seed"].get("network_mode") != "service:mongo"
            or any(set(services[name]["networks"]) != {"default"}
                   for name in ("mongo", "shortage-nats", "inventory-shortage-relay"))
        ):
            raise RuntimeError("The shortage fixture, broker and relay must keep their private store boundaries")
        return model

    def prepare_browser(self, ui):
        for module in self.capabilities:
            module.prepare_browser(ui)
        if self.documents or self.partial_fulfillment or self.managed_kanban:
            shutil.copyfile(HERE / "joined-owner.ts", ui / "tests/platform-joined-owner.ts")
        if self.partial_fulfillment:
            shutil.copyfile(HERE / "source-partial-fulfillment.ts", ui / "tests/platform-source-partial-fulfillment.spec.ts")
        if self.managed_kanban:
            shutil.copyfile(HERE / "source-kanban.ts", ui / "tests/platform-source-kanban.spec.ts")
        if self.shortage_inbox:
            workspace_shortage.prepare_browser(ui)

    def rehearse_partial(self, work, ui, env, artifacts, spki, run, serve):
        # Use the owner's physical opening seed for separate, stable warehouse
        # pools. The browser adopts them and places only the required stock.
        for warehouse in partial_warehouses().values():
            run("run", "--rm", "-T", "--no-deps", "-e", f"INVENTORY_WAREHOUSE_ID={warehouse}", "inventory-seed")
        subprocess.run(
            ["npm", "run", "test:e2e", "--", "--config", "playwright.workspace-assistant.ts",
             "tests/platform-source-partial-fulfillment.spec.ts"],
            cwd=ui, env=env | {
                "ASSISTANT_TLS_SPKI": spki, "PARTIAL_SCOPE": str(work / "partial-scope.json"),
                "PARTIAL_ARTIFACTS": str(artifacts), "PARTIAL_VERIFY_DISPATCH": "0" if serve else "1",
            }, check=True, timeout=180,
        )

    def rehearse_kanban(self, work, ui, env, artifacts, spki, phase):
        subprocess.run(
            ["npm", "run", "test:e2e", "--", "--config", "playwright.workspace-assistant.ts",
             "tests/platform-source-kanban.spec.ts"],
            cwd=ui, env=env | {
                "ASSISTANT_TLS_SPKI": spki, "KANBAN_SCOPE": str(work / "kanban-scope.json"),
                "KANBAN_ARTIFACTS": str(artifacts), "KANBAN_PHASE": phase,
            }, check=True, timeout=180,
        )

    def rehearse(self, work, backend, ui, execution, compose, env, artifacts, serve, *, stage_late_fixtures=None):
        identity = Path(env["ERP4US_IDENTITY_DIR"])
        certificate = identity / "provider/localhost.crt"
        owners = ["documents"] if self.documents else []
        if self.model_routing:
            owners.append("registry")

        def run(*args, timeout=180):
            execution.run([*compose, *args], env, timeout=timeout)

        def capture(*args):
            return subprocess.check_output([*compose, *args], cwd=backend, env=env, timeout=15)

        try:
            for service in (*owners, "workspace-ui"):
                run("build", service, timeout=2400)
            if self.shortage:
                run("build", "shortage-seed", timeout=2400)
                self.shortage.start_broker(compose, env, run)
            run("up", "-d", "--no-build", "preview-identity")
            if self.documents:
                source_documents.start_store(work, compose, env, backend, run)
            if self.model_routing:
                run("up", "-d", "--no-build", "registry-peer")
            jwks = json.loads(wait_https(
                identity, HTTPS_ISSUER + "/protocol/openid-connect/certs",
                timeout=IDENTITY_START_TIMEOUT if stage_late_fixtures is not None else 90,
            ))
            if not any(key.get("alg") == "RS256" and key.get("use") == "sig" for key in jwks["keys"]):
                raise RuntimeError("The disposable Keycloak realm returned no RS256 signing key")
            write_json(identity / "issuer-jwks.json", jwks)
            if stage_late_fixtures:
                stage_late_fixtures()
            run("up", "--no-build", "--wait", "--wait-timeout", "90", *OWNERS, "workspace-ui")
            if self.model_routing:
                run("run", "--rm", "-T", "--no-deps", "registry", "provision-model-ledger")
            run("up", "-d", "--no-build", *owners, "workspace-https")
            if b"<app-root" not in wait_https(identity, WORKSPACE_ORIGIN + "/"):
                raise RuntimeError("The HTTPS endpoint did not serve the built Workspace")
            if self.documents:
                source_documents.wait_ready(compose, env, backend)
                wait_https(identity, WORKSPACE_ORIGIN + "/v1/documents", status=401)
            if self.model_routing:
                wait_registry(identity, compose, env, cwd=backend)
            if self.shortage:
                wait_https(identity, WORKSPACE_ORIGIN + workspace_shortage.INBOX, status=401)
                message = self.shortage.seed(compose, env, run)

            services = [*OWNERS, "preview-identity", "mongo", "workspace-ui", "workspace-https", *owners]
            if self.documents:
                services.append("document-objects")
            if self.model_routing:
                services.append("registry-peer")
            if self.shortage:
                services.extend(("shortage-nats", "inventory-shortage-relay"))
            artifacts.mkdir(parents=True, exist_ok=True)
            receipt = ("source-workspace-images.json" if self.documents else "model-routing-images.json")
            write_json(artifacts / receipt, {
                "platform_checkout": subprocess.check_output(
                    ["git", "-C", str(HERE), "rev-parse", "HEAD"], text=True, timeout=15,
                ).strip(),
                "backend": self.backend_revision, "ui": self.ui_revision,
                "images": report_images(compose, env, cwd=backend, services=services),
            })

            pem = subprocess.check_output(
                ["openssl", "x509", "-in", str(certificate), "-pubkey", "-noout"], timeout=15,
            )
            spki = subprocess.check_output(["openssl", "pkey", "-pubin", "-outform", "DER"], input=pem, timeout=15)
            browser_env = {
                name: value for name, value in env.items()
                if name not in ("DOCUMENTS_FIXTURE_MONGO_PASSWORD", "DOCUMENTS_STORAGE_KEY_ID",
                                "ASSISTANT_MONGO_PASSWORD")
                and not (name.startswith("WORKSPACE_SHORTAGE_") and name.endswith("_PASSWORD"))
            } | {"NODE_EXTRA_CA_CERTS": str(certificate)}
            if self.full_joined:
                browser_env["DOCUMENTS_OVERVIEW"] = "1"
            fingerprint = b64encode(sha256(spki).digest()).decode()
            browser_args = (work, ui, browser_env, artifacts, fingerprint)
            shortage_browser = None
            if self.shortage and not serve:
                shortage_browser = partial(
                    workspace_shortage.browser, work, ui, browser_env, self.shortage.scope, fingerprint,
                )
                shortage_browser("joined")

            if self.partial_fulfillment:
                self.rehearse_partial(*browser_args, run, serve)
            if self.managed_kanban:
                run("run", "--rm", "-T", "--no-deps", "-e", f"INVENTORY_WAREHOUSE_ID={KANBAN_WAREHOUSE}",
                    "inventory-seed")
                self.rehearse_kanban(*browser_args, "seed" if serve else "refill")
            if self.documents:
                source_documents.browser(*browser_args, "@publish")
                source_documents.browser(*browser_args, "@mail-apply")
            if self.model_routing:
                if self.full_joined:
                    source_model_routing.browser(*browser_args, "@handoff")
                source_model_routing.browser(*browser_args, "@edit")

            if self.documents:
                run("restart", "mongo", "document-objects")
                run("up", "--no-build", "--wait", "--wait-timeout", "90", "mongo")
                run("restart", "documents", "procurement")
                source_documents.wait_ready(compose, env, backend)
                wait_https(identity, WORKSPACE_ORIGIN + "/v1/procurement/purchase-orders", status=401)
            if self.model_routing:
                replay = (partial(self.shortage.restart_and_replay, compose, env, run, message)
                          if shortage_browser else None)
                source_model_routing.recreate(identity, compose, env, backend, run, capture, before_recreate=replay)
            if shortage_browser:
                workspace_shortage.wait_ack(compose, env, self.shortage.passwords, 2)
                shortage_browser("readback")
                scope = self.shortage.scope
                write_json(artifacts / "shortage-evidence.json", {
                    "fixture_scope": {"tenant": scope["tenant"], "organization": scope["companies"][0]["id"]},
                    "frozen_evidence": {key: scope[key] for key in ("order", "line", "plan", "notification")},
                    "jetstream_acknowledged_sequences": [1, 2],
                })
            if self.model_routing:
                source_model_routing.browser(*browser_args, "@restart")
            if self.documents:
                source_documents.browser(*browser_args, "@readback")
                source_documents.browser(*browser_args, "@mail-readback")
            if self.managed_kanban and not serve:
                run("restart", "inventory")
                wait_https(identity, WORKSPACE_ORIGIN + "/v1/inventory/kanban/requests", status=401)
                self.rehearse_kanban(*browser_args, "readback")
            if self.model_routing:
                calls = capture("exec", "-T", "registry-peer", "cat", "/tmp/model-calls").splitlines()
                if calls != [b"probe:local-assistant", b"probe:local-reasoning"]:
                    raise RuntimeError("Expected only the two explicit loopback model probes")

            if serve:
                print(f"Workspace: {WORKSPACE_ORIGIN}/local-access (Ctrl-C to tear down).\n"
                      f"Disposable Preview login file: {identity}/credentials.json\n"
                      f"Disposable TLS certificate: {certificate}", flush=True)
                try:
                    signal.pause()
                except KeyboardInterrupt:
                    pass
        finally:
            if stage_late_fixtures is None:
                run("down", "--volumes", "--remove-orphans")
