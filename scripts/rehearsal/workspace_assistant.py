#!/usr/bin/env python3
"""Rehearse the source Workspace assistant with private Registry and a free loopback mock."""

import argparse
from base64 import b64encode
from hashlib import sha256
import json
from pathlib import Path
import secrets
import shutil
import signal
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory

from article_pim import wait_https
from material_allocation import (
    HERE, clean_project, disposable_environment, install_browser, require_unused_project,
)
from novamotion_v2 import (
    DEVELOPMENT_PROFILES, HTTPS_ISSUER, MANIFEST, WORKSPACE_HTTPS_PORT, WORKSPACE_ORIGIN,
    prepare_https_identity, seed_command,
)
from qualified_identity import write_qualified_identity_override
from source_checkout import checkout


BACKEND = "151c6af6b83309039ddabef34b4cb0245cc50cf9"
UI = "f6c86c8cc4cc468e672574901f5ec4eeec7e4820"
MODEL_STATUS = "/v1/admin/workspace-models"
LEDGER = "/var/lib/erp4us/model-ledger.json"
# Registry validates the reviewed observer identity at startup even when no
# observer registration or route is used by this rehearsal.
OBSERVER_BUNDLE = "2a1d0ad7b8ab85dd26e00d6f8123eedf2fedf7f39501bc9f2298a64be491e65f"


def write_json(path, data):
    path.write_text(json.dumps(data) + "\n", encoding="utf-8")
    path.chmod(0o644)


def prepare_fixture(work, backend, identity, fixture):
    prepare_https_identity(backend, identity)
    tenant, organization = fixture.TENANT, fixture.ORGANIZATION
    companies = json.loads((backend / MANIFEST).read_text())["companies"]
    [company] = [entry for entry in companies if entry["prefix"] == "NM2-AUT"]
    other = company["organization"]
    policy_path = identity / "identity-policy.json"
    policy = json.loads(policy_path.read_text())
    realm_path = identity / "realm/erp4us-preview-realm.json"
    realm = json.loads(realm_path.read_text())
    read = ["master-data.article.read"]
    admin = [*read, "registry.workspace-model.admin"]
    # Give the operator the same grant in both companies: the model-specific
    # denial in Automation must come from the configured Registry scope.
    permissions = {"production": admin, "auditor": read}
    realm["users"] = [user for user in realm["users"] if user["username"] in permissions]
    policy["principals"] = {
        user["id"]: {"actor_id": user["id"], "grants": [
            {"tenant_id": tenant, "organization_id": scope, "permissions": permissions[user["username"]]}
            for scope in (organization, other)
        ]}
        for user in realm["users"]
    }
    write_json(realm_path, realm)
    write_json(policy_path, policy)
    operator = next(user["id"] for user in realm["users"] if user["username"] == "production")
    write_json(work / "approval.json", {
        "publisherId": "synthetic:workspace-assistant",
        "bundleSha256": OBSERVER_BUNDLE,
        "tenantId": tenant, "organizationId": organization, "operatorActorId": operator,
    })
    write_json(work / "workspace-models.json", {
        "master_data": "127.0.0.1:8080",
        "inventory": "127.0.0.1:8093",
        "model": {
            "scope": {"tenant": tenant, "organization": organization},
            "egress": "loopback_no_upstream",
            "calls_per_minute": 12,
            "routes": {"assistant": "mock"},
            "profiles": {"mock": {
                "capability": "text",
                "openai": {"endpoint": "127.0.0.1:8081", "model": "novamotion-mock", "max_input_tokens": 1024},
                "json_mode": True, "cost": "free", "loopback_mock": True,
            }},
            "assistant": {},
            "budget": {"monthly_limit_micro_eur": 20_000_000, "ledger_file": LEDGER, "public_demo": True},
        },
    })
    write_json(work / "demo-oidc.json", {
        "workspaceOrigin": WORKSPACE_ORIGIN, "issuer": HTTPS_ISSUER, "clientId": "erp4us-workspace",
        "workspaceAssistant": True,
    })
    # The work directory is private on the host. The owner runs as UID 10001
    # in the container, which need not match the invoking user's UID.
    (work / "ledger").mkdir()
    (work / "ledger").chmod(0o777)
    init_registry = work / "init-registry.sh"
    init_registry.write_text("""#!/bin/sh
mongosh --quiet --norc --eval '
db.getSiblingDB("registry").createUser({
  user: "registry_fixture",
  pwd: process.env.ASSISTANT_MONGO_PASSWORD,
  roles: [{role: "readWrite", db: "registry"}]
});
'
""", encoding="utf-8")
    init_registry.chmod(0o644)
    return {"tenant": tenant, "organization": organization, "otherOrganization": other,
            "otherTenant": fixture.OTHER_TENANT}


def check_networks(compose, env):
    model = json.loads(subprocess.check_output(
        [*compose, "config", "--format", "json"], env=env, timeout=30,
    ))
    services = model["services"]
    ports = sorted(
        (name, port.get("host_ip"), str(port["published"]))
        for name, service in services.items() for port in service.get("ports", [])
    )
    expected = [("preview-identity", "127.0.0.1", "9443"),
                ("workspace-https", "127.0.0.1", str(WORKSPACE_HTTPS_PORT))]
    edge = sorted(name for name, service in services.items() if "ingress" in service.get("networks", {}))
    if (ports != expected or edge != ["preview-identity", "workspace-https"]
            or model["networks"]["default"].get("internal") is not True
            or set(services["registry-peer"]["networks"]) != {"default"}
            or services["registry"].get("network_mode") != "service:registry-peer"):
        raise RuntimeError("The assistant profile must keep Registry, its mock and owners private")


def report_images(compose, env, services=("master-data", "preview-identity", "mongo", "registry",
                                         "registry-peer", "workspace-ui", "workspace-https")):
    metadata = {}
    for service in services:
        container = subprocess.check_output([*compose, "ps", "-q", service], env=env, text=True,
                                            timeout=15).strip()
        image = subprocess.check_output(["docker", "inspect", "--format", "{{.Image}}", container],
                                        env=env, text=True, timeout=15).strip()
        platform, digests, revision, recipe_revision = subprocess.check_output(
            ["docker", "image", "inspect", "--format",
             '{{.Os}}/{{.Architecture}}\n{{json .RepoDigests}}\n'
             '{{index .Config.Labels "org.opencontainers.image.revision"}}\n'
             '{{index .Config.Labels "org.erp4us.rehearsal.recipe-revision"}}\n', image],
            env=env, text=True, timeout=15,
        ).split("\n", 4)[:4]
        metadata[service] = dict(id=image, platform=platform, repo_digests=json.loads(digests) or [],
                                 revision=revision, recipe_revision=recipe_revision)
    return metadata


def wait_registry(identity, compose, env):
    try:
        wait_https(identity, WORKSPACE_ORIGIN + MODEL_STATUS, status=401)
    except RuntimeError:
        # These fixture services log startup and transport errors, never
        # authorization headers, model input or the Mongo connection string.
        subprocess.run([*compose, "logs", "--no-color", "--tail", "20", "registry", "workspace-https"],
                       env=env, timeout=15, check=False)
        raise


def verify_browser(work, ui, identity, scope, artifacts, compose, env, run):
    shutil.copyfile(HERE / "workspace-assistant.ts", ui / "tests/platform-workspace-assistant.spec.ts")
    shutil.copyfile(HERE / "workspace-assistant.playwright.ts", ui / "playwright.workspace-assistant.ts")
    install_browser(ui, env)
    write_json(work / "scope.json", scope)
    pem = subprocess.check_output(
        ["openssl", "x509", "-in", identity / "provider/localhost.crt", "-pubkey", "-noout"], timeout=15,
    )
    spki = subprocess.check_output(["openssl", "pkey", "-pubin", "-outform", "DER"], input=pem, timeout=15)
    browser_env = env | {
        "ASSISTANT_SCOPE": str(work / "scope.json"), "ASSISTANT_STATUS": str(work / "model-status.json"),
        "ASSISTANT_ARTIFACTS": str(artifacts), "ASSISTANT_TLS_SPKI": b64encode(sha256(spki).digest()).decode(),
    }

    def browser(phase):
        subprocess.run(["npm", "run", "test:e2e", "--", "--config", "playwright.workspace-assistant.ts",
                        "--grep", "@" + phase], cwd=ui, env=browser_env, check=True, timeout=150)

    def registry_id():
        return subprocess.check_output([*compose, "ps", "-q", "registry"], env=env, timeout=15).strip()

    def ledger_digest():
        return subprocess.check_output([*compose, "exec", "-T", "registry", "sha256sum", LEDGER],
                                       env=env, timeout=15)

    browser("enabled")
    run("exec", "-T", "registry-peer", "touch", "/tmp/mock-off")
    browser("outage")
    run("exec", "-T", "registry-peer", "rm", "/tmp/mock-off")
    before_id = registry_id()
    before_ledger = ledger_digest()
    run("up", "-d", "--no-build", "--no-deps", "--force-recreate", "registry")
    wait_registry(identity, compose, env)
    if not before_id or before_id == registry_id() or before_ledger != ledger_digest():
        raise RuntimeError("Registry recreation did not retain the provisioned ledger")
    browser("restart")
    print("Registry recreated without provisioning; persistent ledger and scoped operator status unchanged.",
          flush=True)

    # Keep the mock scope and exact ingress in place while disabling only the
    # static Workspace's public flag. Write in place for the file bind mount.
    config = work / "demo-oidc.json"
    metadata = json.loads(config.read_text())
    del metadata["workspaceAssistant"]
    write_json(config, metadata)
    browser("no-ai")
    calls = subprocess.check_output([*compose, "exec", "-T", "registry-peer", "cat", "/tmp/model-calls"],
                                    text=True, env=env, timeout=15).splitlines()
    if calls != ["proposal", "answer", "probe", "unavailable"]:
        raise RuntimeError("The mock saw unexpected calls or missed an expected phase")
    print("Only the expected grounded chat, operator probe and unavailable attempt contacted the loopback mock.",
          flush=True)


def rehearse(work, check_config, serve, artifacts, qualified_identity):
    backend = checkout(work, "erp4us", BACKEND)
    ui = checkout(work, "erp4us-ui", UI)
    sys.path.insert(0, str(backend / "tests/integration"))
    import execution_browser as execution
    import identity_fixture

    identity = backend / ".erp4us-preview"
    for name in ("workspace-assistant-nginx.conf", "workspace-assistant-peer.mjs"):
        shutil.copyfile(HERE / name, work / name)
        (work / name).chmod(0o644)
    env = disposable_environment(work) | {
        "ERP4US_IDENTITY_DIR": str(identity),
        "ERP4US_UI_PUBLIC_OIDC_FILE": str(work / "demo-oidc.json"),
        "ASSISTANT_WORK": str(work), "ASSISTANT_UI_SOURCE": str(ui), "ASSISTANT_BACKEND_SOURCE": str(backend),
        "ASSISTANT_BACKEND_REVISION": BACKEND, "ASSISTANT_UI_REVISION": UI,
        "ASSISTANT_HTTPS_CONFIG": str(work / "workspace-assistant-nginx.conf"),
        "ASSISTANT_PEER_SCRIPT": str(work / "workspace-assistant-peer.mjs"),
        "ASSISTANT_MONGO_PASSWORD": secrets.token_hex(24),
    }
    env["ERP4US_UI_RUNTIME_IMAGE"] = f"{env['COMPOSE_PROJECT_NAME']}-workspace"
    execution.run(["sh", "scripts/init-dev.sh"], env, timeout=30)
    scope = prepare_fixture(work, backend, identity, identity_fixture)
    compose = ["docker", "compose", "--project-directory", str(backend),
               "--env-file", env["ERP4US_ENV_FILE"], "-f", str(backend / "compose.yaml"),
               "-f", str(backend / "compose.preview-identity.yaml"),
               "-f", str(ui / "runtime/compose.yaml"), "-f", str(ui / "runtime/compose.oidc.yaml"),
               "-f", str(HERE / "compose.workspace-assistant.yaml")]
    check_networks(compose, env)
    if check_config:
        return

    if env["COMPOSE_PROJECT_NAME"] in ("erp4us", "erp4us-preview"):
        raise RuntimeError("Use a disposable Compose project for the source assistant profile")
    require_unused_project(backend, env)
    for port in (9443, WORKSPACE_HTTPS_PORT):
        with socket.socket() as probe:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            probe.bind(("127.0.0.1", port))
            probe.listen(1)
    if qualified_identity:
        override = work / "identity-image.yaml"
        write_qualified_identity_override(work, env, override)
        compose += ["-f", str(override)]
        check_networks(compose, env)

    def run(*args, timeout=180):
        execution.run([*compose, *args], env, timeout=timeout)

    try:
        services = ["workspace-ui", "master-data", "registry"]
        if not qualified_identity:
            services.append("preview-identity")
        for service in services:
            run("build", service, timeout=2400)
        run("up", "-d", "--no-build", "preview-identity", "registry-peer")
        jwks = wait_https(identity, HTTPS_ISSUER + "/protocol/openid-connect/certs")
        if not any(key.get("alg") == "RS256" and key.get("use") == "sig" for key in json.loads(jwks)["keys"]):
            raise RuntimeError("The disposable Keycloak realm returned no RS256 signing key")
        write_json(identity / "issuer-jwks.json", json.loads(jwks))
        run("up", "--no-build", "--wait", "--wait-timeout", "90", "master-data", "workspace-ui")
        run("run", "--rm", "-T", "--no-deps", "master-data-catalog-seed")
        execution.run(seed_command(compose, *DEVELOPMENT_PROFILES["quick"]), env, timeout=120)
        run("run", "--rm", "-T", "--no-deps", "registry", "provision-model-ledger")
        run("up", "-d", "--no-build", "registry", "workspace-https")
        if b"<app-root" not in wait_https(identity, WORKSPACE_ORIGIN + "/"):
            raise RuntimeError("The HTTPS endpoint did not serve the built Workspace")
        wait_registry(identity, compose, env)
        metadata = {
            "platform_checkout": subprocess.check_output(
                ["git", "-C", str(HERE), "rev-parse", "HEAD"], text=True, timeout=15,
            ).strip(),
            "backend": BACKEND, "ui": UI, "images": report_images(compose, env),
        }
        print(json.dumps(metadata, indent=2), flush=True)
        if serve:
            print(f"Workspace: {WORKSPACE_ORIGIN}/local-access (Ctrl-C to tear down).\n"
                  f"Disposable Preview login file: {identity}/credentials.json\n"
                  f"Disposable TLS certificate: {identity}/provider/localhost.crt", flush=True)
            signal.pause()
        else:
            artifacts.mkdir(parents=True)
            write_json(artifacts / "workspace-assistant-images.json", metadata)
            verify_browser(work, ui, identity, scope, artifacts, compose, env, run)
    finally:
        clean_project(backend, execution, compose, env)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check-config", action="store_true", help="validate Compose without building or starting it")
    mode.add_argument("--serve", action="store_true", help="leave the synthetic profile up until interrupted")
    mode.add_argument("--artifacts", type=Path, help="run the proof and save evidence to a new directory")
    parser.add_argument("--qualified-identity", action="store_true",
                        help="use the pinned Preview Keycloak digest instead of building its source recipe")
    args = parser.parse_args()
    artifacts = args.artifacts.resolve() if args.artifacts else None
    if artifacts and artifacts.exists():
        parser.error("--artifacts must name a new directory")
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    try:
        with TemporaryDirectory(prefix="erp4us-workspace-assistant-") as directory:
            rehearse(Path(directory), args.check_config, args.serve, artifacts, args.qualified_identity)
    except KeyboardInterrupt:
        raise SystemExit(130) from None


if __name__ == "__main__":
    main()
