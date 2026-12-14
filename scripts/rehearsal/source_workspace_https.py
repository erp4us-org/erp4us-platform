"""Serve quick NovaMotion source capabilities through one disposable HTTPS Workspace."""

from base64 import b64encode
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
from workspace_assistant import report_images, wait_registry
from workspace_model_fixture import write_json


OWNERS = ("master-data", "manufacturing", "procurement", "sales", "inventory")
PARTIAL_BACKEND = "23f001dcd93d58f73486540f0842e2a88fd8648f"
PARTIAL_UI = "677067b06da2b7984c6ad3e9a887f6c45e81a316"
PARTIAL_WAREHOUSES = ("PF-SHIPPING", "PF-SOURCE", "PF-SECOND")
PARTIAL_READ = ("sales.order.read", "inventory.reservation.read", "inventory.warehouse-stock.journal.read")


def partial_warehouses():
    return {code: str(uuid5(UUID(LEGACY_ORGANIZATION), f"novamotion-partial-v1:{code}"))
            for code in PARTIAL_WAREHOUSES}


class SourceWorkspaceHttps:
    def __init__(self, *, documents, model_routing, partial_fulfillment=False):
        self.documents = documents
        self.model_routing = model_routing
        self.partial_fulfillment = partial_fulfillment
        self.capabilities = tuple(module for enabled, module in (
            (documents, source_documents), (model_routing, source_model_routing),
        ) if enabled)
        pins = source_documents if documents else source_model_routing
        self.backend_revision = source_documents.JOINED_BACKEND if documents and model_routing else pins.BACKEND
        self.ui_revision = pins.UI
        if partial_fulfillment:
            self.backend_revision = PARTIAL_BACKEND
            self.ui_revision = PARTIAL_UI
        self.store_overlays = tuple(module.STORE_OVERLAY for module in self.capabilities)

    def prepare(self, work, backend, ui, identity, manifest, env):
        prepare_https_identity(backend, identity)
        prepare_memberships(backend, identity, HTTPS_ISSUER, company_reference=True,
                            company_history=True, source_workspace=True)
        catalog = json.loads(manifest.read_text())
        tenant = catalog["tenant"]
        [neighbor] = [company["organization"] for company in catalog["companies"]
                      if company["prefix"] == REFERENCE_COMPANY]
        scope = {"tenant": tenant, "organization": LEGACY_ORGANIZATION, "otherOrganization": neighbor}
        users = runpy.run_path(str(backend / "scripts/preview-identity.py"))["USERS"]
        policy_path = identity / "identity-policy.json"
        policy = json.loads(policy_path.read_text())
        for role in ("production", "auditor"):
            [grant] = [grant for grant in policy["principals"][users[role]]["grants"]
                       if (grant["tenant_id"], grant["organization_id"]) == (tenant, LEGACY_ORGANIZATION)]
            for module in self.capabilities:
                grant["permissions"].extend(module.GRANTS[role])
            if self.partial_fulfillment:
                # Only the operator can post an internal transfer. The
                # auditor's grants are restricted to reads in this scope.
                grant["permissions"].extend(
                    ("inventory.warehouse-stock.transfer",) if role == "production" else PARTIAL_READ
                )
        if self.partial_fulfillment:
            write_json(work / "partial-scope.json", scope | {"warehouses": partial_warehouses()})
        write_json(policy_path, policy)
        oidc = {
            "workspaceOrigin": WORKSPACE_ORIGIN, "issuer": HTTPS_ISSUER, "clientId": "erp4us-workspace",
        }
        # Keep the standalone assistant affordance. The joined browser
        # exposes model administration through its verified grant.
        if self.model_routing and not self.documents:
            oidc["workspaceAssistant"] = True
        write_json(work / "demo-oidc.json", oidc)

        env = env | {
            "ERP4US_UI_PUBLIC_OIDC_FILE": str(work / "demo-oidc.json"),
            "ERP4US_UI_RUNTIME_IMAGE": f"{env['COMPOSE_PROJECT_NAME']}-workspace",
            "ERP4US_SOURCE_PARTIAL_FULFILLMENT": "1" if self.partial_fulfillment else "0",
        }
        if self.documents:
            env.update(source_documents.prepare(
                work, backend, ui, scope, backend_revision=self.backend_revision, ui_revision=self.ui_revision,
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
        return [*compose, *(arg for overlay in overlays for arg in ("-f", str(overlay)))]

    def check_networks(self, compose, env, cwd):
        model = json.loads(subprocess.check_output(
            [*compose, "config", "--format", "json"], cwd=cwd, env=env, timeout=30,
        ))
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

    def prepare_browser(self, ui):
        for module in self.capabilities:
            module.prepare_browser(ui)
        if self.partial_fulfillment:
            shutil.copyfile(HERE / "source-partial-fulfillment.ts", ui / "tests/platform-source-partial-fulfillment.spec.ts")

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

    def rehearse(self, work, backend, ui, execution, compose, env, artifacts, serve):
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
            run("up", "-d", "--no-build", "preview-identity")
            if self.documents:
                source_documents.start_store(work, compose, env, backend, run)
            if self.model_routing:
                run("up", "-d", "--no-build", "registry-peer")
            jwks = json.loads(wait_https(identity, HTTPS_ISSUER + "/protocol/openid-connect/certs"))
            if not any(key.get("alg") == "RS256" and key.get("use") == "sig" for key in jwks["keys"]):
                raise RuntimeError("The disposable Keycloak realm returned no RS256 signing key")
            write_json(identity / "issuer-jwks.json", jwks)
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

            services = [*OWNERS, "preview-identity", "mongo", "workspace-ui", "workspace-https", *owners]
            if self.documents:
                services.append("document-objects")
            if self.model_routing:
                services.append("registry-peer")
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
            } | {"NODE_EXTRA_CA_CERTS": str(certificate)}
            browser_args = (work, ui, browser_env, artifacts, b64encode(sha256(spki).digest()).decode())

            if self.partial_fulfillment:
                self.rehearse_partial(*browser_args, run, serve)
            if self.documents:
                source_documents.browser(*browser_args, "@publish")
            if self.model_routing:
                source_model_routing.browser(*browser_args, "@edit")

            if self.documents:
                run("restart", "mongo", "document-objects", "documents")
                source_documents.wait_ready(compose, env, backend)
            if self.model_routing:
                source_model_routing.recreate(identity, compose, env, backend, run, capture)
                source_model_routing.browser(*browser_args, "@restart")
            if self.documents:
                source_documents.browser(*browser_args, "@readback")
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
            run("down", "--volumes", "--remove-orphans")
