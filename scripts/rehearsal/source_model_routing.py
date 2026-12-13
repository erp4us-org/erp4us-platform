"""Editable mock routing phase for the quick NovaMotion source Workspace."""

from base64 import b64encode
from hashlib import sha256
import json
import runpy
import secrets
import shutil
import signal
import subprocess

from article_pim import wait_https
from novamotion_v2 import (
    HERE, HTTPS_ISSUER, LEGACY_ORGANIZATION, REFERENCE_COMPANY, WORKSPACE_ORIGIN,
    prepare_https_identity, prepare_memberships,
)
from workspace_assistant import check_networks, report_images, wait_registry
from workspace_model_fixture import LEDGER, prepare_registry, write_json


BACKEND = "2f374404ce21b405cd0099e9145c2f76b3d0694e"
UI = "58acde2884bb214c53b1c18dc54457132759931f"
STORE_OVERLAY = HERE / "compose.workspace-model-store.yaml"
OWNERS = ("master-data", "manufacturing", "procurement", "sales", "inventory")


def prepare(work, backend, ui, identity, manifest, env):
    prepare_https_identity(backend, identity)
    prepare_memberships(backend, identity, HTTPS_ISSUER, company_reference=True,
                        company_history=True, source_workspace=True)
    catalog = json.loads(manifest.read_text())
    tenant = catalog["tenant"]
    [neighbor] = [company["organization"] for company in catalog["companies"]
                  if company["prefix"] == REFERENCE_COMPANY]
    users = runpy.run_path(str(backend / "scripts/preview-identity.py"))["USERS"]
    policy_path = identity / "identity-policy.json"
    policy = json.loads(policy_path.read_text())
    for role, extra in (("production", ["registry.workspace-model.policy.write"]), ("auditor", [])):
        [grant] = [grant for grant in policy["principals"][users[role]]["grants"]
                   if (grant["tenant_id"], grant["organization_id"]) == (tenant, LEGACY_ORGANIZATION)]
        grant["permissions"] += ["registry.workspace-model.admin", *extra]
    write_json(policy_path, policy)
    write_json(work / "routing-scope.json", {
        "tenant": tenant, "organization": LEGACY_ORGANIZATION, "neighbor": neighbor,
    })
    prepare_registry(work, publisher="synthetic:workspace-model-routing", tenant=tenant,
                     organization=LEGACY_ORGANIZATION, operator=users["production"], model={
        "scope": {"tenant": tenant, "organization": LEGACY_ORGANIZATION},
        "editable_assistant": True, "assistant": {}, "egress": "loopback_no_upstream",
        "calls_per_minute": 12,
        "profiles": {
            profile: {
                "capability": "text",
                "openai": {"endpoint": "127.0.0.1:8081", "model": profile, "max_input_tokens": 1024},
                "json_mode": True, "cost": "free", "loopback_mock": True,
            }
            for profile in ("local-assistant", "local-reasoning")
        },
        "budget": {"monthly_limit_micro_eur": 20_000_000, "ledger_file": LEDGER, "public_demo": True},
    })
    write_json(work / "demo-oidc.json", {
        "workspaceOrigin": WORKSPACE_ORIGIN, "issuer": HTTPS_ISSUER,
        "clientId": "erp4us-workspace", "workspaceAssistant": True,
    })
    for name in ("workspace-assistant-nginx.conf", "workspace-assistant-peer.mjs", "source-model-policy-nginx.conf"):
        shutil.copyfile(HERE / name, work / name)
        (work / name).chmod(0o644)
    return env | {
        "ASSISTANT_WORK": str(work), "ASSISTANT_UI_SOURCE": str(ui), "ASSISTANT_BACKEND_SOURCE": str(backend),
        "ASSISTANT_BACKEND_REVISION": BACKEND, "ASSISTANT_UI_REVISION": UI,
        "ASSISTANT_HTTPS_CONFIG": str(work / "workspace-assistant-nginx.conf"),
        "ASSISTANT_PEER_SCRIPT": str(work / "workspace-assistant-peer.mjs"),
        "ASSISTANT_MONGO_PASSWORD": secrets.token_hex(24),
        "ERP4US_UI_PUBLIC_OIDC_FILE": str(work / "demo-oidc.json"),
        "ERP4US_UI_RUNTIME_IMAGE": f"{env['COMPOSE_PROJECT_NAME']}-workspace",
    }


def https_model(compose, ui):
    return [*compose, "-f", str(HERE / "compose.manual-draft.yaml"),
            "-f", str(ui / "runtime/compose.yaml"), "-f", str(ui / "runtime/compose.oidc.yaml"),
            "-f", str(HERE / "compose.workspace-assistant.yaml"),
             "-f", str(HERE / "compose.source-model-routing.yaml")]


def prepare_browser(ui):
    shutil.copyfile(HERE / "source-model-routing.ts", ui / "tests/platform-source-model-routing.spec.ts")
    shutil.copyfile(HERE / "workspace-assistant.playwright.ts", ui / "playwright.workspace-assistant.ts")


def rehearse(work, backend, ui, execution, compose, env, artifacts, serve):
    identity = work / "manual-draft-identity"
    check_networks(compose, env, cwd=backend)

    def run(*args, timeout=180):
        execution.run([*compose, *args], env, timeout=timeout)

    try:
        for service in ("registry", "workspace-ui"):
            run("build", service, timeout=1800)
        run("up", "-d", "--no-build", "preview-identity", "registry-peer")
        jwks = json.loads(wait_https(identity, HTTPS_ISSUER + "/protocol/openid-connect/certs"))
        if not any(key.get("alg") == "RS256" and key.get("use") == "sig" for key in jwks["keys"]):
            raise RuntimeError("The disposable Keycloak realm returned no RS256 signing key")
        write_json(identity / "issuer-jwks.json", jwks)
        run("up", "--no-build", "--wait", "--wait-timeout", "90", *OWNERS, "workspace-ui")
        run("run", "--rm", "-T", "--no-deps", "registry", "provision-model-ledger")
        run("up", "-d", "--no-build", "registry", "workspace-https")
        if b"<app-root" not in wait_https(identity, WORKSPACE_ORIGIN + "/"):
            raise RuntimeError("The HTTPS endpoint did not serve the built Workspace")
        wait_registry(identity, compose, env, cwd=backend)
        artifacts.mkdir(parents=True, exist_ok=True)
        write_json(artifacts / "model-routing-images.json", {
            "platform_checkout": subprocess.check_output(
                ["git", "-C", str(HERE), "rev-parse", "HEAD"], text=True, timeout=15,
            ).strip(),
            "backend": BACKEND, "ui": UI,
            "images": report_images(compose, env, cwd=backend, business_owners=OWNERS[1:]),
        })

        certificate = identity / "provider/localhost.crt"
        pem = subprocess.check_output(["openssl", "x509", "-in", str(certificate), "-pubkey", "-noout"], timeout=15)
        spki = subprocess.check_output(["openssl", "pkey", "-pubin", "-outform", "DER"], input=pem, timeout=15)
        browser_env = env | {
            "ASSISTANT_TLS_SPKI": b64encode(sha256(spki).digest()).decode(),
            "NODE_EXTRA_CA_CERTS": str(certificate),
            "MODEL_ROUTING_SCOPE": str(work / "routing-scope.json"),
            "MODEL_ROUTING_RECEIPT": str(work / "routing-readback.json"),
            "MODEL_ROUTING_ARTIFACTS": str(artifacts),
        }

        def browser(phase):
            subprocess.run(["npm", "run", "test:e2e", "--", "--config", "playwright.workspace-assistant.ts",
                            "--grep", "@" + phase, "tests/platform-source-model-routing.spec.ts"],
                           cwd=ui, env=browser_env, check=True, timeout=180)

        def capture(*args):
            return subprocess.check_output([*compose, *args], cwd=backend, env=env, timeout=15)

        browser("edit")
        container = capture("ps", "-q", "registry")
        ledger = capture("exec", "-T", "registry", "sha256sum", LEDGER)
        run("up", "-d", "--no-build", "--no-deps", "--force-recreate", "registry")
        wait_registry(identity, compose, env, cwd=backend)
        if not container.strip() or container == capture("ps", "-q", "registry"):
            raise RuntimeError("Registry container was not recreated")
        if ledger != capture("exec", "-T", "registry", "sha256sum", LEDGER):
            raise RuntimeError("Registry recreation changed the model ledger")
        browser("restart")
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
