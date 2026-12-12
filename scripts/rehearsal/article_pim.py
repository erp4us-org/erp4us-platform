#!/usr/bin/env python3
"""Build and run the real Article PIM owners and static Workspace for local qualification."""

import argparse
import json
import os
from pathlib import Path
import re
import runpy
import secrets
import signal
import socket
import ssl
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from urllib.error import URLError
from urllib.request import HTTPSHandler, ProxyHandler, build_opener

from material_allocation import HERE, clean_project, disposable_environment, require_unused_project
from novamotion_v2 import (
    DEVELOPMENT_PROFILES, HTTPS_ISSUER, MANIFEST, WORKSPACE_HTTPS_PORT, WORKSPACE_ORIGIN,
    prepare_https_identity, seed_command,
)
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


def garage_setup(compose, env, key, region):
    garage = [*compose, "exec", "-T", "article-objects", "/garage"]

    def cli(*args):
        result = subprocess.run([*garage, *args], env=env, text=True, timeout=15,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE)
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
    cli("bucket", "create", BUCKET)
    cli("key", "import", "--yes", "-n", "erp4us-pim", env["PIM_STORAGE_KEY_ID"], key)
    cli("bucket", "allow", "--read", "--write", BUCKET, "--key", "erp4us-pim")


def wait_https(identity, path):
    context = ssl.create_default_context(cafile=identity / "provider/localhost.crt")
    opener = build_opener(ProxyHandler({}), HTTPSHandler(context=context))
    deadline = monotonic() + 60
    while True:
        try:
            with opener.open(WORKSPACE_ORIGIN + path, timeout=3) as response:
                return response.read()
        except (URLError, TimeoutError):
            if monotonic() >= deadline:
                raise RuntimeError(f"Workspace HTTPS did not become ready at {path}") from None
            sleep(1)


def report_images(execution, compose, env):
    for service in ("master-data", "preview-identity", "article-objects", "workspace-ui", "workspace-https"):
        container = subprocess.check_output([*compose, "ps", "-q", service], env=env, text=True,
                                            timeout=15).strip()
        image = subprocess.check_output(["docker", "inspect", "--format", "{{.Image}}", container],
                                        env=env, text=True, timeout=15).strip()
        print(f"{service}: {image}", flush=True)
        execution.run(["docker", "image", "inspect", "--format",
                       "{{.Os}}/{{.Architecture}} {{json .RepoDigests}} {{index .Config.Labels "
                       "\"org.opencontainers.image.revision\"}}", image], env, timeout=15)


def rehearse(work, check_config, serve):
    backend = checkout(work, "erp4us", BACKEND)
    ui = checkout(work, "erp4us-ui", UI)
    sys.path.insert(0, str(backend / "tests/integration"))
    import execution_browser as execution
    import fixture_s3
    import identity_fixture

    identity = backend / ".erp4us-preview"
    env = disposable_environment(work) | {
        "ERP4US_IDENTITY_DIR": str(identity),
        "ERP4US_UI_PUBLIC_OIDC_FILE": str(backend / "ui/public/demo-oidc.json"),
        "PIM_WORK": str(work), "PIM_UI_SOURCE": str(ui),
        "PIM_BACKEND_REVISION": BACKEND, "PIM_UI_REVISION": UI,
        "PIM_HTTPS_CONFIG": str(HERE / "article-pim-nginx.conf"),
        "PIM_GARAGE_IMAGE": fixture_s3.IMAGE, "PIM_STORAGE_KEY_ID": "GK" + secrets.token_hex(12),
    }
    env["ERP4US_UI_RUNTIME_IMAGE"] = f"{env['COMPOSE_PROJECT_NAME']}-workspace"
    execution.run(["sh", "scripts/init-dev.sh"], env, timeout=30)
    prepare_identity(backend, identity, identity_fixture)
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
               "-f", str(backend / "compose.manufacturing.yaml"),
               "-f", str(backend / "compose.preview-identity.yaml"),
               "-f", str(ui / "runtime/compose.yaml"), "-f", str(ui / "runtime/compose.oidc.yaml"),
               "-f", str(HERE / "compose.article-pim.yaml")]
    execution.run([*compose, "config", "--quiet"], env, timeout=30)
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
    try:
        execution.run([*compose, "build", "master-data", "workspace-ui", "preview-identity"],
                      env, timeout=2400)
        execution.run([*compose, "up", "-d", "--no-build", "preview-identity", "article-objects"],
                      env, timeout=180)
        garage_setup(compose, env, key, fixture_s3.REGION)
        configure = runpy.run_path(str(backend / "scripts/preview-identity.py"))["configure"]
        configure.__globals__["ISSUER"] = HTTPS_ISSUER
        configure(identity)
        execution.run([*compose, "up", "--no-build", "--wait", "--wait-timeout", "90",
                       "master-data", "workspace-ui", "workspace-https"], env, timeout=180)
        for seed in (
            [*compose, "run", "--rm", "-T", "--no-deps", "master-data-catalog-seed"],
            seed_command(compose, *DEVELOPMENT_PROFILES["quick"]),
        ):
            execution.run(seed, env, timeout=120)
        if b"<app-root" not in wait_https(identity, "/"):
            raise RuntimeError("The HTTPS endpoint did not serve the built Workspace")
        wait_https(identity, "/healthz")
        report_images(execution, compose, env)
        if serve:
            print(f"Workspace: {WORKSPACE_ORIGIN}/local-access (Ctrl-C to tear down).\n"
                  f"Disposable Preview login file: {identity}/credentials.json\n"
                  f"Disposable TLS certificate: {identity}/provider/localhost.crt", flush=True)
            signal.pause()
    finally:
        clean_project(backend, execution, compose, env)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check-config", action="store_true", help="validate Compose without building or starting it")
    mode.add_argument("--serve", action="store_true", help="leave the synthetic profile up until interrupted")
    args = parser.parse_args()
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    try:
        with TemporaryDirectory(prefix="erp4us-article-pim-") as directory:
            rehearse(Path(directory), args.check_config, args.serve)
    except KeyboardInterrupt:
        raise SystemExit(130) from None


if __name__ == "__main__":
    main()
