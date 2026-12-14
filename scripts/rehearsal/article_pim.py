#!/usr/bin/env python3
"""Build and run the real Article PIM owners and static Workspace for local qualification."""

import argparse
from base64 import b64encode
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import signal
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from urllib.parse import urlsplit

from material_allocation import (
    HERE, clean_project, disposable_environment, install_browser, require_unused_project,
)
from novamotion_v2 import (
    DEVELOPMENT_PROFILES, HTTPS_ISSUER, MANIFEST, WORKSPACE_HTTPS_PORT, WORKSPACE_ORIGIN,
    prepare_https_identity, seed_command,
)
from qualified_identity import write_qualified_identity_override
from source_checkout import checkout


BACKEND = "429dc7a0f373a97023bf438a94647bad9e1c77c7"
UI = "c494cea8b2f5e5a92ae76eb5d3d1df9a5836c72b"
BUCKET = "article-images"


def prepare_identity(backend, identity, fixture):
    prepare_https_identity(backend, identity)
    policy_path = identity / "identity-policy.json"
    policy = json.loads(policy_path.read_text())
    realm_path = identity / "realm/erp4us-preview-realm.json"
    realm = json.loads(realm_path.read_text())
    passwords_path = identity / "credentials.json"
    passwords = json.loads(passwords_path.read_text())
    catalog = json.loads((backend / MANIFEST).read_text())
    [company] = [entry for entry in catalog["companies"] if entry["prefix"] == "NM2-AUT"]
    reader = [
        "master-data.article.read", "master-data.classification.read",
        "master-data.article-image.read", "master-data.article-substitution.read",
    ]

    def grant(organization, permissions):
        return {"tenant_id": fixture.TENANT, "organization_id": organization, "permissions": permissions}

    grants = {
        "production": [grant(fixture.ORGANIZATION, fixture.ARTICLE_STEWARD_PERMISSIONS),
                       grant(company["organization"], reader)],
        "auditor": [grant(fixture.ORGANIZATION, reader), grant(company["organization"], reader)],
    }
    users = [user for user in realm["users"] if user["username"] in grants]
    realm["users"] = users
    policy["principals"] = {
        user["id"]: {"actor_id": user["id"], "grants": grants[user["username"]]} for user in users
    }
    realm_path.write_text(json.dumps(realm))
    policy_path.write_text(json.dumps(policy))
    passwords_path.write_text(json.dumps({user: passwords[user] for user in grants}))
    return {
        "tenant": fixture.TENANT, "organization": fixture.ORGANIZATION,
        "otherOrganization": company["organization"], "otherTenant": fixture.OTHER_TENANT,
    }


def garage_setup(compose, env, key_id, key, region, *,
                 service="article-objects", bucket=BUCKET, key_name="erp4us-pim", cwd=None):
    garage = [*compose, "exec", "-T", service, "/garage"]

    def cli(*args):
        try:
            result = subprocess.run([*garage, *args], cwd=cwd, env=env, text=True, timeout=15,
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        except subprocess.TimeoutExpired:
            raise RuntimeError(f"Garage fixture command timed out: {' '.join(args[:2])}") from None
        if result.returncode:
            raise RuntimeError(f"Garage fixture command failed: {' '.join(args[:2])}")
        return result.stdout.strip()

    deadline = monotonic() + 30
    while True:
        try:
            node = cli("node", "id", "-q").split("@")[0]
            if not re.fullmatch(r"[0-9a-f]{64}", node):
                raise RuntimeError("Unexpected Garage fixture node ID")
            break
        except RuntimeError:
            if monotonic() >= deadline:
                raise
            sleep(1)
    cli("layout", "assign", "-z", region, "-c", "1G", node)
    cli("layout", "apply", "--version", "1")
    cli("bucket", "create", bucket)
    cli("key", "import", "--yes", "-n", key_name, key_id, key)
    cli("bucket", "allow", "--read", "--write", bucket, "--key", key_name)


def wait_https(identity, url, status=200, *, timeout=90):
    endpoint = urlsplit(url)
    command = ["curl", "--silent", "--noproxy", "*", "--cacert", str(identity / "provider/localhost.crt"),
               "--resolve", f"{endpoint.hostname}:{endpoint.port}:127.0.0.1",
               "--max-time", "3", "--write-out", "\n%{http_code}", url]
    deadline = monotonic() + timeout
    while True:
        probe = subprocess.run(command, capture_output=True, timeout=5)
        body, _, code = probe.stdout.rpartition(b"\n")
        if probe.returncode == 0 and code == str(status).encode():
            return body
        if monotonic() >= deadline:
            raise RuntimeError(f"Fixture HTTPS did not return HTTP {status} at {url}")
        sleep(1)


def report_images(execution, compose, env, cwd=None, services=(
    "master-data", "preview-identity", "mongo", "article-objects", "workspace-ui", "workspace-https",
)):
    for service in services:
        container = subprocess.check_output([*compose, "ps", "-q", service], cwd=cwd, env=env, text=True,
                                            timeout=15).strip()
        image = subprocess.check_output(["docker", "inspect", "--format", "{{.Image}}", container],
                                        env=env, text=True, timeout=15).strip()
        print(f"{service}: {image}", flush=True)
        execution.run(["docker", "image", "inspect", "--format",
                       "{{.Os}}/{{.Architecture}} {{json .RepoDigests}} {{index .Config.Labels "
                       "\"org.opencontainers.image.revision\"}} {{index .Config.Labels "
                       "\"org.erp4us.rehearsal.recipe-revision\"}}", image], env, timeout=15)


def check_networks(compose, env):
    model = json.loads(subprocess.check_output(
        [*compose, "config", "--format", "json"], env=env, timeout=30,
    ))
    ports = sorted(
        (name, port.get("host_ip"), str(port["published"]))
        for name, service in model["services"].items()
        for port in service.get("ports", [])
    )
    expected = [("preview-identity", "127.0.0.1", "9443"),
                ("workspace-https", "127.0.0.1", str(WORKSPACE_HTTPS_PORT))]
    attachments = sorted(
        name for name, service in model["services"].items()
        if "article-objects" in service.get("networks", {})
    )
    if (ports != expected or attachments != ["article-objects", "master-data"]
            or model["networks"]["article-objects"].get("internal") is not True):
        raise RuntimeError("The Article PIM profile must keep owners and object storage private")


def verify_browser(work, ui, identity, scope, artifacts, execution, compose, env):
    shutil.copyfile(HERE / "article-pim.ts", ui / "tests/platform-article-pim.spec.ts")
    shutil.copyfile(HERE / "article-pim.playwright.ts", ui / "playwright.article-pim.ts")
    install_browser(ui, env)
    scope_file = work / "article-pim-scope.json"
    scope_file.write_text(json.dumps(scope))
    pem = subprocess.check_output(
        ["openssl", "x509", "-in", identity / "provider/localhost.crt", "-pubkey", "-noout"], timeout=15,
    )
    spki = subprocess.check_output(["openssl", "pkey", "-pubin", "-outform", "DER"], input=pem, timeout=15)
    artifacts.mkdir(parents=True, exist_ok=True)
    browser_env = env | {
        "PIM_SCOPE": str(scope_file), "PIM_RECEIPT": str(work / "article-pim-receipt.json"),
        "PIM_ARTIFACTS": str(artifacts), "PIM_TLS_SPKI": b64encode(sha256(spki).digest()).decode(),
        "NODE_EXTRA_CA_CERTS": str(identity / "provider/localhost.crt"),
    }

    def run(phase):
        subprocess.run(["npm", "run", "test:e2e", "--", "--config", "playwright.article-pim.ts",
                        "--grep", phase], cwd=ui, env=browser_env, check=True, timeout=180)

    run("@edit")
    execution.run([*compose, "restart", "master-data", "article-objects"], env, timeout=90)
    wait_https(identity, WORKSPACE_ORIGIN + "/v1/session", status=401)
    run("@restart")


def rehearse(work, check_config, serve, artifacts, qualified_identity):
    backend = checkout(work, "erp4us", BACKEND)
    ui = checkout(work, "erp4us-ui", UI)
    sys.path.insert(0, str(backend / "tests/integration"))
    import execution_browser as execution
    import fixture_s3
    import identity_fixture

    identity = backend / ".erp4us-preview"
    env = disposable_environment(work) | {
        "ERP4US_IDENTITY_DIR": str(identity),
        "ERP4US_UI_PUBLIC_OIDC_FILE": str(work / "demo-oidc.json"),
        "PIM_WORK": str(work), "PIM_UI_SOURCE": str(ui), "PIM_BACKEND_SOURCE": str(backend),
        "PIM_BACKEND_REVISION": BACKEND, "PIM_UI_REVISION": UI,
        "PIM_HTTPS_CONFIG": str(HERE / "article-pim-nginx.conf"),
        "PIM_GARAGE_IMAGE": fixture_s3.IMAGE, "PIM_STORAGE_KEY_ID": "GK" + secrets.token_hex(12),
    }
    env["ERP4US_UI_RUNTIME_IMAGE"] = f"{env['COMPOSE_PROJECT_NAME']}-workspace"
    execution.run(["sh", "scripts/init-dev.sh"], env, timeout=30)
    scope = prepare_identity(backend, identity, identity_fixture)
    (work / "demo-oidc.json").write_text(json.dumps({
        "workspaceOrigin": WORKSPACE_ORIGIN, "issuer": HTTPS_ISSUER, "clientId": "erp4us-workspace",
    }))
    key = secrets.token_hex(32)
    secret_file = work / "s3-key"
    secret_file.write_text(key + "\n")
    # Work is mode 0700; only the non-root owner receives this read-only mount.
    secret_file.chmod(0o444)
    (work / "garage.toml").write_text(fixture_s3.CONFIG.format(
        rpc=secrets.token_hex(32), region=fixture_s3.REGION,
    ))
    compose = ["docker", "compose", "--project-directory", str(backend),
               "--env-file", env["ERP4US_ENV_FILE"], "-f", str(backend / "compose.yaml"),
               "-f", str(backend / "compose.preview-identity.yaml"),
               "-f", str(ui / "runtime/compose.yaml"), "-f", str(ui / "runtime/compose.oidc.yaml"),
               "-f", str(HERE / "compose.article-pim.yaml")]
    check_networks(compose, env)
    if check_config:
        return

    if env["COMPOSE_PROJECT_NAME"] in ("erp4us", "erp4us-preview"):
        raise RuntimeError("Use a disposable Compose project for the source PIM profile")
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
    try:
        # Compose's Bake executor can schedule all targets concurrently even
        # with COMPOSE_PARALLEL_LIMIT. Bound memory by building one at a time.
        services = ["workspace-ui", "master-data"]
        if not qualified_identity:
            services.append("preview-identity")
        for service in services:
            execution.run([*compose, "build", service], env, timeout=2400)
        execution.run([*compose, "up", "-d", "--no-build", "preview-identity", "article-objects"],
                      env, timeout=180)
        garage_setup(compose, env, env["PIM_STORAGE_KEY_ID"], key, fixture_s3.REGION)
        jwks = wait_https(identity, HTTPS_ISSUER + "/protocol/openid-connect/certs")
        if not any(key.get("alg") == "RS256" and key.get("use") == "sig" for key in json.loads(jwks)["keys"]):
            raise RuntimeError("The disposable Keycloak realm returned no RS256 signing key")
        jwks_path = identity / "issuer-jwks.json"
        jwks_path.write_bytes(jwks)
        jwks_path.chmod(0o644)
        execution.run([*compose, "up", "--no-build", "--wait", "--wait-timeout", "90",
                       "master-data", "workspace-ui"], env, timeout=180)
        # The proxy reuses the UI image with a different listener. Check it
        # through the loopback HTTPS ingress instead of the image's HTTP healthcheck.
        execution.run([*compose, "up", "-d", "--no-build", "workspace-https"], env, timeout=90)
        if b"<app-root" not in wait_https(identity, WORKSPACE_ORIGIN + "/"):
            raise RuntimeError("The HTTPS endpoint did not serve the built Workspace")
        wait_https(identity, WORKSPACE_ORIGIN + "/v1/session", status=401)
        for seed in (
            [*compose, "run", "--rm", "-T", "--no-deps", "master-data-catalog-seed"],
            seed_command(compose, *DEVELOPMENT_PROFILES["quick"]),
        ):
            execution.run(seed, env, timeout=120)
        report_images(execution, compose, env)
        if serve:
            print(f"Workspace: {WORKSPACE_ORIGIN}/local-access (Ctrl-C to tear down).\n"
                  f"Disposable Preview login file: {identity}/credentials.json\n"
                  f"Disposable TLS certificate: {identity}/provider/localhost.crt", flush=True)
            signal.pause()
        else:
            verify_browser(work, ui, identity, scope, artifacts or work, execution, compose, env)
    finally:
        clean_project(backend, execution, compose, env)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check-config", action="store_true", help="validate Compose without building or starting it")
    mode.add_argument("--serve", action="store_true", help="leave the synthetic profile up until interrupted")
    parser.add_argument("--qualified-identity", action="store_true",
                        help="use the pinned Preview Keycloak digest instead of building its source recipe")
    parser.add_argument("--artifacts", type=Path, help="new directory for authenticated browser screenshots")
    args = parser.parse_args()
    artifacts = args.artifacts.resolve() if args.artifacts else None
    if artifacts and artifacts.exists():
        parser.error("--artifacts must name a new directory so prior screenshots cannot be mistaken for this run")
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    try:
        with TemporaryDirectory(prefix="erp4us-article-pim-") as directory:
            rehearse(Path(directory), args.check_config, args.serve, artifacts, args.qualified_identity)
    except KeyboardInterrupt:
        raise SystemExit(130) from None


if __name__ == "__main__":
    main()
