#!/usr/bin/env python3
"""Rehearse the source Workspace shortage inbox with real owners and HTTPS/OIDC."""

import argparse
from base64 import b64decode, b64encode
from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import secrets
import shutil
import signal
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from uuid import uuid4

from article_pim import wait_https
from exact_plan_grants import Client, SECOND
from material_allocation import (
    HERE, clean_project, disposable_environment, install_browser, require_unused_project,
)
from novamotion_v2 import (
    DEVELOPMENT_PROFILES, HTTPS_ISSUER, MANIFEST, WORKSPACE_HTTPS_PORT, WORKSPACE_ORIGIN,
    prepare_https_identity, seed_command,
)
from qualified_identity import write_qualified_identity_override
from source_checkout import checkout
from workspace_assistant import OBSERVER_BUNDLE, report_images, write_json


BACKEND = "ef5ea2acb43925ca3f4ca595749cb5cd1b4c6aa5"
UI = "15213f6668ae38c6289002ebe3985d814e0d0809"
INBOX = "/v1/workspace/notifications"
STREAM = "ERP4US_BUSINESS_EVENTS_V1"
DURABLE = "workspace-shortage-v1"
CONSUMER = f"{STREAM}.{DURABLE}"
INFO = f"$JS.API.CONSUMER.INFO.{CONSUMER}"
PULL = f"$JS.API.CONSUMER.MSG.NEXT.{CONSUMER}"
GET = f"$JS.API.STREAM.MSG.GET.{STREAM}"
PUBLISHER = "inventory_shortage_relay"
RECEIVER = "registry_shortage_inbox"
EVIDENCE_READ = ["inventory.material-plan.read", "manufacturing.plan.read"]
SALE = Path("contracts/examples/nats/sales-order-confirmed-v1.json")


def prepare_fixture(work, backend, identity, foreign_tenant):
    prepare_https_identity(backend, identity)
    catalog = json.loads((backend / MANIFEST).read_text())
    companies = {company["prefix"]: company["organization"] for company in catalog["companies"]}
    tenant, automation, timber = catalog["tenant"], companies["NM2-AUT"], companies["NM2-TIM"]
    names = json.loads((backend / "contracts/examples/identity/novamotion-session-scope-names.json").read_text())
    labels = {(row["tenant_id"], row["organization_id"]): row for row in names}
    companies = [
        {"id": organization, "name": labels[tenant, organization]["organization_name"]}
        for organization in (automation, timber)
    ]
    policy_path = identity / "identity-policy.json"
    policy = json.loads(policy_path.read_text())
    if policy["issuer"] != HTTPS_ISSUER:
        raise RuntimeError("The shortage profile requires the isolated Preview issuer")
    realm_path = identity / "realm/erp4us-preview-realm.json"
    realm = json.loads(realm_path.read_text())
    permissions = {
        "production": (EVIDENCE_READ, EVIDENCE_READ),
        "auditor": (EVIDENCE_READ, []),
        "platform-monitor": (EVIDENCE_READ[:1], []),  # No platform grants in this realm.
    }
    users = {user["username"]: user["id"] for user in realm["users"] if user["username"] in permissions}
    if users.keys() != permissions.keys():
        raise RuntimeError("The shortage profile requires the three pinned Preview subjects")
    realm["users"] = [user for user in realm["users"] if user["username"] in users]
    policy["principals"] = {
        actor: {"actor_id": actor, "grants": [
            {"tenant_id": tenant, "organization_id": organization,
             "permissions": ["master-data.article.read", *grants]}
            for organization, grants in zip((automation, timber), permissions[user], strict=True)
        ]}
        for user, actor in users.items()
    }
    write_json(realm_path, realm)
    write_json(policy_path, policy)
    write_json(work / "approval.json", {
        "publisherId": "synthetic:workspace-shortage", "bundleSha256": OBSERVER_BUNDLE,
        "tenantId": tenant, "organizationId": automation, "operatorActorId": users["production"],
    })
    public = {"workspaceOrigin": WORKSPACE_ORIGIN, "issuer": HTTPS_ISSUER, "clientId": "erp4us-workspace"}
    write_json(work / "demo-oidc.json", public | {"workspaceNotifications": True})

    sale = json.loads((backend / SALE).read_text())
    if sale["tenantId"] != tenant:
        raise RuntimeError("The Inventory fixture does not match the NovaMotion tenant")
    sale["organizationId"] = automation
    write_json(backend / "workspace-shortage-sale.json", sale)
    recipe = backend / "Dockerfile.workspace-shortage-fixture"
    recipe.write_text((backend / "services/inventory/Dockerfile").read_text() + "\n"
                      + (HERE / "workspace-shortage-fixture.Dockerfile").read_text())
    recipe.with_name(recipe.name + ".dockerignore").write_text(
        (backend / ".dockerignore").read_text() + "\n!contracts/\n!contracts/**\n!workspace-shortage-sale.json\n"
    )
    return {
        "tenant": tenant, "companies": companies, "foreignTenant": foreign_tenant,
        "tenantName": labels[tenant, automation]["tenant_name"], "actors": users,
        "order": sale["payload"]["orderId"], "line": sale["payload"]["lineId"],
    }, public


def configure_broker(work, subject, passwords):
    consumer_create = f"$JS.API.CONSUMER.CREATE.{CONSUMER}.{subject}"

    def role(user, publish):
        return {
            "user": user, "password": passwords[user],
            "permissions": {"publish": publish, "subscribe": [f"_INBOX.{user}.>"]},
        }

    users = [
        role("provisioner", [f"$JS.API.STREAM.CREATE.{STREAM}", consumer_create, GET]),
        role(PUBLISHER, [subject]),
        role(RECEIVER, [INFO, PULL, f"$JS.ACK.{CONSUMER}.>"]),
    ]
    (work / "shortage.conf").write_text(
        'port: 4222\nhttp: "127.0.0.1:8222"\nmax_payload: 16384\n'
        'jetstream { store_dir: "/data", max_file_store: 64MB }\n'
        f"authorization {{ users: {json.dumps(users)} }}\n"
    )
    (work / "shortage.conf").chmod(0o444)


@contextmanager
def broker_client(compose, env, user, password):
    command = [*compose, "exec", "-T", "shortage-nats",
               "timeout", "-s", "KILL", "10", "nc", "127.0.0.1", "4222"]
    with subprocess.Popen(command, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as process:
        try:
            yield Client(process, user, password, headers=True)
        finally:
            process.kill()
            process.wait(timeout=5)


def provision(compose, env, subject, passwords, foreign_tenant):
    with broker_client(compose, env, "provisioner", passwords["provisioner"]) as admin:
        admin.api(f"$JS.API.STREAM.CREATE.{STREAM}", {
            "name": STREAM, "subjects": [subject], "storage": "file", "retention": "limits",
            "max_msgs": 4096, "max_bytes": 32 * 1024 * 1024, "max_msg_size": 8192,
            "max_age": 30 * 24 * 60 * 60 * SECOND, "discard": "new",
        })
        admin.api(f"$JS.API.CONSUMER.CREATE.{CONSUMER}.{subject}", {
            "stream_name": STREAM, "config": {
                "durable_name": DURABLE, "filter_subject": subject, "deliver_policy": "all",
                "ack_policy": "explicit", "ack_wait": 30 * SECOND, "max_ack_pending": 1,
                "max_deliver": -1, "replay_policy": "instant",
            },
        })
        admin.denied("publish", subject)
    with broker_client(compose, env, PUBLISHER, passwords[PUBLISHER]) as relay:
        foreign = subject.split(".")
        foreign[2] = foreign_tenant
        relay.denied("publish", ".".join(foreign))
        relay.denied("publish", PULL)
    with broker_client(compose, env, RECEIVER, passwords[RECEIVER]) as receiver:
        assert receiver.api(INFO)["config"]["filter_subject"] == subject
        receiver.denied("subscribe", subject)
        receiver.denied("publish", subject)
        receiver.denied("publish", GET)


def wait_ack(compose, env, passwords, sequence):
    deadline = monotonic() + 60
    while monotonic() < deadline:
        with broker_client(compose, env, RECEIVER, passwords[RECEIVER]) as receiver:
            info = receiver.api(INFO)
        if (info["ack_floor"]["stream_seq"] == sequence
                and info["num_ack_pending"] == info["num_pending"] == 0):
            return
        sleep(0.5)
    raise RuntimeError(f"Registry did not confirm JetStream sequence {sequence}")


def read_message(compose, env, passwords):
    with broker_client(compose, env, "provisioner", passwords["provisioner"]) as admin:
        return admin.api(GET, {"seq": 1})["message"]


def replay(compose, env, subject, passwords, message):
    lines = b64decode(message["hdrs"]).split(b"\r\n")
    assert lines[0] == b"NATS/1.0" and lines[-2:] == [b"", b""]
    # Keep the original application envelope and headers; bypass broker
    # deduplication to exercise Registry's persistent deduplication.
    headers = [line for line in lines[:-2] if not line.lower().startswith(b"nats-msg-id:")]
    headers.extend([f"Nats-Msg-Id: rehearsal-redelivery-{uuid4()}".encode(), b"", b""])
    with broker_client(compose, env, PUBLISHER, passwords[PUBLISHER]) as relay:
        _, response = relay.request(subject, b64decode(message["data"]), headers=b"\r\n".join(headers))
        assert json.loads(response) == {"stream": STREAM, "seq": 2}


def check_networks(compose, env):
    model = json.loads(subprocess.check_output([*compose, "config", "--format", "json"], env=env, timeout=30))
    services = model["services"]
    ports = sorted((name, port.get("host_ip"), str(port["published"]))
                   for name, service in services.items() for port in service.get("ports", []))
    expected = [("preview-identity", "127.0.0.1", "9443"),
                ("workspace-https", "127.0.0.1", str(WORKSPACE_HTTPS_PORT))]
    edge = sorted(name for name, service in services.items() if "ingress" in service.get("networks", {}))
    if (ports != expected or edge != ["preview-identity", "workspace-https"]
            or model["networks"]["default"].get("internal") is not True
            or set(services["registry-peer"]["networks"]) != {"default"}
            or services["registry"].get("network_mode") != "service:registry-peer"
            or services["shortage-seed"].get("network_mode") != "service:mongo"):
        raise RuntimeError("Only Workspace HTTPS and Keycloak may use loopback ingress")


def browser_runner(work, ui, identity, scope, env):
    shutil.copyfile(HERE / "workspace-shortage.ts", ui / "tests/platform-workspace-shortage.spec.ts")
    shutil.copyfile(HERE / "workspace-shortage.playwright.ts", ui / "playwright.workspace-shortage.ts")
    install_browser(ui, env)
    write_json(work / "scope.json", scope)
    pem = subprocess.check_output(
        ["openssl", "x509", "-in", identity / "provider/localhost.crt", "-pubkey", "-noout"], timeout=15,
    )
    spki = subprocess.check_output(["openssl", "pkey", "-pubin", "-outform", "DER"], input=pem, timeout=15)
    browser_env = env | {
        "SHORTAGE_SCOPE": str(work / "scope.json"),
        "SHORTAGE_TLS_SPKI": b64encode(sha256(spki).digest()).decode(),
    }

    def browser(phase):
        subprocess.run(["npm", "run", "test:e2e", "--", "--config", "playwright.workspace-shortage.ts",
                        "--grep", "@" + phase], cwd=ui, env=browser_env, check=True, timeout=210)

    return browser


def rehearse(work, args, artifacts):
    backend = checkout(work, "erp4us", BACKEND)
    ui = checkout(work, "erp4us-ui", UI)
    sys.path.insert(0, str(backend / "tests/integration"))
    import execution_browser as execution
    import identity_fixture

    identity = backend / ".erp4us-preview"
    scope, public = prepare_fixture(work, backend, identity, identity_fixture.OTHER_TENANT)
    tenant, organization = scope["tenant"], scope["companies"][0]["id"]
    subject = f"v1.business.{tenant}.inventory.event.notification.raised.v1"
    passwords = {user: secrets.token_hex(24) for user in ("provisioner", PUBLISHER, RECEIVER)}
    configure_broker(work, subject, passwords)
    env = disposable_environment(work) | {
        "ERP4US_IDENTITY_DIR": str(identity),
        "ERP4US_UI_PUBLIC_OIDC_FILE": str(work / "demo-oidc.json"),
        "WORKSPACE_SHORTAGE_WORK": str(work), "WORKSPACE_SHORTAGE_CONFIG": str(HERE),
        "WORKSPACE_SHORTAGE_BACKEND": str(backend), "WORKSPACE_SHORTAGE_UI": str(ui),
        "WORKSPACE_SHORTAGE_BACKEND_REVISION": BACKEND, "WORKSPACE_SHORTAGE_UI_REVISION": UI,
        "WORKSPACE_SHORTAGE_TENANT": tenant, "WORKSPACE_SHORTAGE_ORGANIZATION": organization,
        "WORKSPACE_SHORTAGE_PRODUCER": str(uuid4()),
        "WORKSPACE_SHORTAGE_MONGO_PASSWORD": secrets.token_hex(24),
        "WORKSPACE_SHORTAGE_SEED_PASSWORD": secrets.token_hex(24),
        "WORKSPACE_SHORTAGE_RELAY_PASSWORD": passwords[PUBLISHER],
        "WORKSPACE_SHORTAGE_RECEIVER_PASSWORD": passwords[RECEIVER],
        "DOCKER_DEFAULT_PLATFORM": "linux/amd64",
    }
    project = env["COMPOSE_PROJECT_NAME"]
    env["ERP4US_UI_RUNTIME_IMAGE"] = f"{project}-workspace"
    execution.run(["sh", "scripts/init-dev.sh"], env, timeout=30)
    compose = ["docker", "compose", "--project-directory", str(backend),
               "--env-file", env["ERP4US_ENV_FILE"], "-f", str(backend / "compose.yaml"),
               "-f", str(backend / "compose.preview-identity.yaml"),
               "-f", str(ui / "runtime/compose.yaml"), "-f", str(ui / "runtime/compose.oidc.yaml"),
               "-f", str(HERE / "compose.workspace-shortage.yaml")]
    check_networks(compose, env)
    if args.check_config:
        print("Source Compose config: exact loopback ingress, isolated MongoDB, Inventory, Registry and JetStream.")
        return

    if project in ("erp4us", "erp4us-preview"):
        raise RuntimeError("Use a fresh disposable Compose project for the source shortage profile")
    require_unused_project(backend, env)
    for port in (9443, WORKSPACE_HTTPS_PORT):
        with socket.socket() as probe:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            probe.bind(("127.0.0.1", port))
            probe.listen(1)
    if args.qualified_identity:
        override = work / "identity-image.yaml"
        write_qualified_identity_override(work, env, override)
        compose += ["-f", str(override)]
        check_networks(compose, env)

    def run(*command, timeout=180):
        execution.run([*compose, *command], env, timeout=timeout)

    try:
        builds = ["workspace-ui", "master-data", "inventory", "registry", "shortage-seed"]
        if not args.qualified_identity:
            builds.append("preview-identity")
        for service in builds:
            run("build", service, timeout=2400)
        run("up", "--wait", "--wait-timeout", "90", "--no-build",
            "preview-identity", "shortage-nats", "registry-peer")
        keys = json.loads(wait_https(identity, HTTPS_ISSUER + "/protocol/openid-connect/certs"))
        if not any(key.get("alg") == "RS256" and key.get("use") == "sig" for key in keys["keys"]):
            raise RuntimeError("The isolated Keycloak issuer returned no RS256 signing key")
        write_json(identity / "issuer-jwks.json", keys)
        run("up", "--no-build", "--wait", "--wait-timeout", "90", "master-data", "inventory", "workspace-ui")
        execution.run(seed_command(compose, *DEVELOPMENT_PROFILES["quick"]), env, timeout=120)
        provision(compose, env, subject, passwords, scope["foreignTenant"])
        run("up", "-d", "--no-build", "registry", "workspace-https")
        if b"<app-root" not in wait_https(identity, WORKSPACE_ORIGIN + "/"):
            raise RuntimeError("The HTTPS endpoint did not serve the built Workspace")
        wait_https(identity, WORKSPACE_ORIGIN + INBOX, status=401)
        run("run", "--rm", "-T", "--no-deps", "shortage-seed")
        run("up", "-d", "--no-build", "inventory-shortage-relay")
        wait_ack(compose, env, passwords, 1)
        if args.serve:
            print(f"Workspace: {WORKSPACE_ORIGIN}/local-access (Ctrl-C to tear down).\n"
                  f"Disposable Preview login file: {identity}/credentials.json\n"
                  f"Disposable TLS certificate: {identity}/provider/localhost.crt", flush=True)
            signal.pause()
            return

        message = read_message(compose, env, passwords)
        alert = json.loads(b64decode(message["data"]))
        assert alert["payload"]["entity"]["ids"][:2] == [scope["order"], scope["line"]]
        scope |= {"notification": alert["messageId"], "plan": alert["payload"]["entity"]["ids"][2]}
        browser = browser_runner(work, ui, identity, scope, env)
        browser("joined")
        run("stop", "registry")
        run("restart", "--timeout", "5", "shortage-nats")
        run("up", "--wait", "--wait-timeout", "30", "--no-build", "--no-recreate", "shortage-nats")
        assert read_message(compose, env, passwords) == message
        replay(compose, env, subject, passwords, message)
        run("up", "-d", "--no-build", "--no-deps", "--force-recreate", "registry")
        wait_ack(compose, env, passwords, 2)
        browser("readback")
        write_json(work / "demo-oidc.json", public)
        browser("disabled")
        artifacts.mkdir(parents=True)
        write_json(artifacts / "workspace-shortage.json", {
            "platform_checkout": subprocess.check_output(
                ["git", "-C", str(HERE), "rev-parse", "HEAD"], text=True, timeout=15,
            ).strip(),
            "backend": BACKEND, "ui": UI, "fixture_scope": scope["companies"],
            "frozen_evidence": {key: scope[key] for key in ("order", "line", "plan")},
            "jetstream_acknowledged_sequences": [1, 2],
            "images": report_images(compose, env, (
                "master-data", "inventory", "inventory-shortage-relay", "shortage-nats", "preview-identity",
                "mongo", "registry", "registry-peer", "workspace-ui", "workspace-https",
            )),
        })
    finally:
        clean_project(backend, execution, compose, env)


def main():
    if not __debug__:
        raise RuntimeError("Run the shortage proof with Python assertions enabled")
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check-config", action="store_true", help="validate the pinned Compose model without Docker runtime")
    mode.add_argument("--serve", action="store_true", help="serve the disposable joined Workspace until interrupted")
    mode.add_argument("--artifacts", type=Path, help="run the proof and save evidence to a new directory")
    parser.add_argument("--qualified-identity", action="store_true", help="use the qualified Preview Keycloak digest")
    args = parser.parse_args()
    artifacts = args.artifacts.resolve() if args.artifacts else None
    if artifacts and artifacts.exists():
        parser.error("--artifacts must name a new directory")
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    try:
        with TemporaryDirectory(prefix="erp4us-workspace-shortage-") as directory:
            rehearse(Path(directory), args, artifacts)
    except KeyboardInterrupt:
        raise SystemExit(130) from None


if __name__ == "__main__":
    main()
