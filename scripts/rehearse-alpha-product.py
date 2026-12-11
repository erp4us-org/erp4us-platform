#!/usr/bin/env python3
"""Rehearse a signed AI-off product bundle on a disposable, empty Docker host."""

import argparse
from datetime import datetime, timezone
import getpass
import hashlib
from http.client import HTTPConnection, HTTPException
import io
from ipaddress import IPv4Address
import json
import os
from pathlib import Path
import platform
import re
import secrets
import shutil
import signal
import socket
import ssl
import subprocess
import sys
import tarfile
import tempfile
import time
import warnings
from urllib.error import URLError
from urllib.request import HTTPSHandler, ProxyHandler, build_opener

import alpha3_candidate as alpha3
from alpha_domain import (ALPHA3_PRIVATE, CLIENT, DOMAIN_ALPHA, DOMAIN_PRIVATE, DOMAIN_PROFILES, REALM,
                          SCOPED_DEMO_REALM, configure_identity, edge_config, origins)
from alpha_product import (IDENTITY_SCRIPT, PRODUCT_ROLES, RESTRICTED_BROWSER_PROBE,
                           RESTRICTED_DEVELOPMENT_ALPHA, STATIC_INPUTS, STATIC_VOLUMES)


ISSUER = "https://127.0.0.1:9443/realms/erp4us-preview"
UI_ORIGIN = "http://127.0.0.1:4200"
DOCUMENT_LIMIT = 1024 * 1024
OBSERVER = Path(__file__).with_name("observe-preview-runtime.py")
PRIVATE_PROFILES = (DOMAIN_PRIVATE, ALPHA3_PRIVATE)
HTTPS_PROFILES = (*DOMAIN_PROFILES, ALPHA3_PRIVATE)


class RehearsalError(Exception):
    """Redacted error safe to include in rehearsal evidence."""


def require(condition, message):
    if not condition:
        raise RehearsalError(message)


def command(stage, argv, *, timeout=30, data=None, env=None):
    try:
        return subprocess.run(argv, input=data, capture_output=True, check=True,
                              timeout=timeout, env=env).stdout
    except (OSError, subprocess.SubprocessError):
        raise RehearsalError(stage) from None


def verified_bytes(path, expected=None):
    require(path.is_file() and not path.is_symlink(), "missing regular input file")
    with path.open("rb") as stream:
        data = stream.read(DOCUMENT_LIMIT + 1)
    require(len(data) <= DOCUMENT_LIMIT, "input exceeds size limit")
    require(expected is None or hashlib.sha256(data).hexdigest() == expected,
            "authenticated input hash mismatch")
    return data


def check_exported_config(archive, manifest_digest, config_digest):
    """Verify local OCI bytes without unpacking any layers onto the host."""
    with tarfile.open(fileobj=archive, mode="r:") as image:
        pins = {}
        for digest in (manifest_digest, config_digest):
            algorithm, value = digest.split(":")
            require(algorithm == "sha256" and re.fullmatch(r"[a-f0-9]{64}", value),
                    "invalid OCI digest")
            member = image.getmember(f"blobs/sha256/{value}")
            require(member.isfile() and member.size <= DOCUMENT_LIMIT, "invalid OCI metadata blob")
            with image.extractfile(member) as stream:
                data = stream.read(DOCUMENT_LIMIT + 1)
            require(hashlib.sha256(data).hexdigest() == value, "local OCI metadata hash mismatch")
            pins[digest] = json.loads(data)
    require(pins[manifest_digest]["config"]["digest"] == config_digest, "local OCI config binding mismatch")
    config = pins[config_digest]
    require((config["os"], config["architecture"]) == ("linux", "amd64"), "local OCI config platform")


def write_operator_env(snapshot, project):
    snapshot.with_name(".env").write_text(f"COMPOSE_FILE={snapshot.name}\nCOMPOSE_PROJECT_NAME={project}\n")


def completion_jobs(services):
    return {dependency for service in services.values()
            for dependency, spec in service.get("depends_on", {}).items()
            if spec["condition"] == "service_completed_successfully"}


def check_alpha3_inputs(args, inventory, product, model, version):
    intake, store_review, components = alpha3.frozen_inputs(version)
    access = json.loads(verified_bytes(args.bundle / "access-review.json", inventory["access_review_sha256"]))
    alpha3.validate_decision(access, store_review)
    domain, port = access["origins"], access["edge_port"]
    expected = alpha3.compose_model(intake, domain, port)
    for service in expected["services"].values():
        service["image"] = components[service.pop("image_role")]["image"]
    require(model == expected and product["components"] == components
            and product["origins"] == domain and product["edge_port"] == port
            and product["edge_sha256"] == inventory["edge_sha256"]
            and product["identity"] == alpha3.identity_binding(intake, domain)
            and product["seed"] == alpha3.SEED and product["static_inputs"] == intake["static_inputs"]
            and product.get("identity_qualification") == intake["identity"].get("qualification"),
            "signed candidate differs from the frozen Alpha.3 topology")
    principal = args.work / alpha3.PRINCIPAL
    principal.parent.mkdir(parents=True)
    source = (args.bundle / alpha3.CORRECTED_PRINCIPAL if version == alpha3.RC2
              else args.inputs / alpha3.PRINCIPAL)
    principal.write_bytes(verified_bytes(source, product["identity"]["demo_principal_sha256"]))


def prepare_inputs(args):
    model = json.loads(verified_bytes(args.bundle / "compose.json"))
    slots = {value["secret"] for service in model["services"].values()
             for value in service.get("environment", {}).values() if isinstance(value, dict)}
    config = args.work / "operator.json"
    config.write_text(json.dumps({"secrets": {slot: secrets.token_hex(32) for slot in slots}}))
    snapshot = args.work / "verified.compose.json"
    verification = [
        args.erpctl, "release", "verify-bundle", "--manifest", args.manifest,
        "--signature", args.signature, "--trust-policy", args.trust_policy,
        "--trust-sha256", args.trust_sha256, "--bundle", args.bundle,
        "--operator-config", config, "--compose-output", snapshot, "--output", "json",
    ]
    if args.profile:
        verification.append(f"--{args.profile}")
    verified = json.loads(command("erpctl bundle verification failed", verification))
    manifest = json.loads(verified_bytes(args.manifest, verified["manifest_sha256"]))
    model = json.loads(verified_bytes(args.bundle / "compose.json", manifest["alpha_bundle"]["compose_sha256"]))
    inventory = json.loads(verified_bytes(
        args.bundle / "inventory.json", manifest["alpha_bundle"]["inventory_sha256"]))
    if args.profile:
        require(inventory["profile"] == args.profile, "rehearsal inventory profile")
        verified["risk_expires_at"] = min(datetime.fromisoformat(store["expires_at"])
                                          for store in inventory["stores"].values())
        product = json.loads(verified_bytes(
            args.bundle / "rehearsal.json", inventory["rehearsal_sha256"]))
        require(product["profile"] == args.profile, "signed rehearsal profile")
        if "signing_policy_sha256" in product:
            require(product["signing_policy_sha256"] == args.trust_sha256,
                    "candidate signing policy differs from the independently pinned policy")
        if args.profile == ALPHA3_PRIVATE:
            check_alpha3_inputs(args, inventory, product, model, manifest["platform_version"])
        if args.profile in HTTPS_PROFILES:
            _, identity = origins(product["origins"])
            edge = verified_bytes(args.bundle / "edge.conf", product["edge_sha256"])
            require(edge == edge_config(product["origins"], restricted=args.profile == ALPHA3_PRIVATE,
                                        multi_company=manifest["platform_version"] == alpha3.RC2)
                    and f"--hostname={identity}" in model["services"]["preview-identity"]["command"],
                    "domain edge or issuer differs from the signed topology")
            (args.work / "nginx.conf").write_bytes(edge)
        components = product["components"]
        ui_revision = product["ui_revision"]
    else:
        require(inventory["schema_version"] == 2, "product rehearsal requires candidate evidence")
        review = json.loads(verified_bytes(args.bundle / "review.json", inventory["review_sha256"]))
        product = review["product"]
        require(review["schema_version"] == 2 and product["profile"] == "restricted-ai-off"
                and all(manifest.get(key) == value for key, value in product["release"].items()),
                "product profile or reviewed release mismatch")
        components = {component["role"]: component for run in review["runs"]
                      for component in run["components"]}
        ui_revision = product["compatibility"]["ui_revision"]
    refs = {image["service"]: f'{image["repository"]}@{image["digest"]}'
            for image in manifest["images"]}
    require(refs.keys() == components.keys() == PRODUCT_ROLES
            and all(ref == components[role]["image"] for role, ref in refs.items()),
            "product role or reviewed image mismatch")
    require(product["static_inputs"].keys() == STATIC_INPUTS, "product static inputs")
    for name in sorted(STATIC_INPUTS):
        target = args.work / name
        target.parent.mkdir(exist_ok=True, parents=True)
        target.write_bytes(verified_bytes(args.inputs / name, product["static_inputs"][name]))
    if args.profile in PRIVATE_PROFILES:
        write_operator_env(snapshot, args.project)
    return verified, snapshot, components, product, ui_revision


class Runtime:
    def __init__(self, work, snapshot, project):
        socket = os.environ.get("DOCKER_HOST", "unix:///var/run/docker.sock")
        require(re.fullmatch(r"unix:///[a-zA-Z0-9_./-]+", socket), "local Unix Docker socket required")
        self.env = {name: os.environ[name] for name in ("PATH", "HOME", "DOCKER_CONFIG")
                    if name in os.environ}
        self.docker = ["docker", "--host", socket]
        self.compose = [*self.docker, "compose", "--env-file", "/dev/null", "--project-directory",
                        work, "-f", snapshot, "-p", project]
        self.project = project
        self.image_ids = {}
        self.config_digests = {}

    def docker_run(self, stage, *args, **kwargs):
        return command(stage, [*self.docker, *args], env=self.env, **kwargs)

    def compose_run(self, stage, *args, **kwargs):
        return command(stage, [*self.compose, *args], env=self.env, **kwargs)

    def project_resources(self, kind):
        return self.docker_run(f"cannot list project {kind}", kind, "ls", "-q",
                               "--filter", f"label=com.docker.compose.project={self.project}")

    def preflight(self, minimum_free_bytes, *, cold=True, edge_port=None):
        require(platform.system() == "Linux" and platform.machine() == "x86_64", "Linux amd64 host required")
        identity = self.docker_run("cannot query Docker host", "info", "--format",
                                   "{{json .OSType}}\n{{json .Architecture}}\n{{json .DockerRootDir}}")
        os_type, arch, root = map(json.loads, identity.splitlines())
        require(os_type == "linux" and arch in ("amd64", "x86_64"), "Docker host platform")
        require(not cold or not self.docker_run("cannot list daemon images", "image", "ls", "-aq"),
                "cold rehearsal requires an empty image cache")
        require(Path(root).is_dir() and shutil.disk_usage(root).free >= minimum_free_bytes,
                "local Docker data root unavailable or insufficient free space")
        require(not any(self.project_resources(kind) for kind in ("container", "network", "volume")),
                "rehearsal project already exists")
        if edge_port is not None:
            for kind in ("container", "network", "volume"):
                names = self.docker_run("cannot check project name collisions", kind, "ls", "--format",
                                        "{{.Names}}" if kind == "container" else "{{.Name}}",
                                        *(["--all"] if kind == "container" else [])).decode().splitlines()
                require(not any(name == self.project or name.startswith((f"{self.project}_", f"{self.project}-"))
                                for name in names), "candidate project name collision")
            ids = self.docker_run("cannot list existing port mappings", "container", "ls", "--all", "-q")
            require(not self.docker_run("cannot check stopped candidate containers", "container",
                                       "ls", "--all", "-q", "--filter",
                                       f"label=com.docker.compose.project={self.project}"),
                    "candidate project already exists")
            if ids:
                binds = self.docker_run(
                    "cannot inspect existing port mappings", "container", "inspect", "--format",
                    "{{range .HostConfig.PortBindings}}{{range .}}{{println .HostPort}}{{end}}{{end}}",
                    *ids.decode().split())
                require(str(edge_port) not in binds.decode().split(), "candidate loopback port is mapped")
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
                try:
                    listener.bind(("127.0.0.1", edge_port))
                except OSError:
                    raise RehearsalError("candidate loopback port is not free") from None
        self.compose_run("Compose validation failed", "config", "--quiet")

    def volume(self, name):
        volume = f"{self.project}_{name}"
        record, = json.loads(self.docker_run("cannot inspect project volume", "volume", "inspect", volume))
        require(record["Driver"] == "local" and not record["Options"]
                and record["Labels"].get("com.docker.compose.project") == self.project
                and record["Labels"].get("com.docker.compose.volume") == name, "volume ownership")
        return volume

    def stage(self, name, image, files):
        volume = self.volume(name)
        archive = io.BytesIO()
        with tarfile.open(fileobj=archive, mode="w") as stream:
            for path in files:
                data = verified_bytes(path)
                item = tarfile.TarInfo(path.name)
                item.mode = 0o644
                item.size = len(data)
                stream.addfile(item, io.BytesIO(data))
        self.docker_run(f"cannot stage {name}", "run", "--rm", "-i", "--network", "none",
                        "--pull", "never", "--platform", "linux/amd64",
                        "--label", f"com.docker.compose.project={self.project}",
                        "--mount", f"type=volume,source={volume},target=/input,volume-nocopy",
                        "--entrypoint", "tar", image, "-C", "/input", "-xf", "-",
                        data=archive.getvalue())

    def check_images(self, components):
        for role, component in sorted(components.items()):
            ref = component["image"]
            out = self.docker_run(f"cannot inspect pulled image for {role}", "image", "inspect", ref,
                                  "--format", "{{.Os}}/{{.Architecture}}\n{{.Id}}\n{{json .RepoDigests}}")
            image_platform, image_id, digests = out.decode().splitlines()
            normalized = {digest.removeprefix("docker.io/").removeprefix("library/")
                          for digest in json.loads(digests)}
            manifest_digest = ref.split("@")[1]
            config_digest = component["config_digest"]
            require(image_platform == "linux/amd64"
                    and ref.removeprefix("docker.io/").removeprefix("library/") in normalized,
                    f"platform or repository digest mismatch for {role}")
            if image_id != config_digest:
                require(image_id == manifest_digest, f"unrecognized local image ID for {role}")
                # The containerd-backed store reports the platform manifest as Id.
                # Verify the original manifest and config from the daemon export.
                try:
                    with tempfile.TemporaryFile() as archive:
                        subprocess.run([*self.docker, "image", "save", "--platform", "linux/amd64", ref],
                                       stdout=archive, stderr=subprocess.PIPE, check=True,
                                       timeout=300, env=self.env)
                        archive.seek(0)
                        check_exported_config(archive, manifest_digest, config_digest)
                except (OSError, KeyError, TypeError, ValueError, tarfile.TarError,
                        subprocess.SubprocessError):
                    raise RehearsalError(f"cannot verify local OCI config for {role}") from None
            self.image_ids[ref] = image_id
            self.config_digests[ref] = config_digest

    def check_services(self, model, stopped=False):
        ids = self.compose_run("cannot list service containers", "ps", "-aq").split()
        require(len(ids) == len(model["services"]), "unexpected service container count")
        fmt = ("{{index .Config.Labels \"com.docker.compose.project\"}}\t"
               "{{index .Config.Labels \"com.docker.compose.service\"}}\t{{.Config.Image}}\t"
               "{{.Image}}\t{{.State.Status}}\t{{.State.ExitCode}}\t"
               "{{if .State.Health}}{{.State.Health.Status}}{{end}}\t"
               "{{json .NetworkSettings.Ports}}")
        rows = self.docker_run("cannot inspect service states", "container", "inspect",
                               "--format", fmt, *(item.decode() for item in ids))
        services = model["services"]
        jobs = completion_jobs(services)
        observed = {}
        for row in rows.decode().splitlines():
            project, name, ref, image_id, status, exit_code, health, ports = row.split("\t")
            require(project == self.project and name in services and name not in observed,
                    "unexpected service identity")
            service = services[name]
            require(ref == service["image"] and image_id == self.image_ids[ref],
                    f"service image mismatch: {name}")
            if name in jobs:
                require(status == "exited" and exit_code == "0", f"job did not complete: {name}")
            elif stopped:
                require(status == "exited", f"service did not stop: {name}")
            else:
                require(status == "running" and (not service.get("healthcheck") or health == "healthy"),
                        f"service did not reach readiness: {name}")
                expected = sorted(
                    (f"{port['target']}/{port.get('protocol', 'tcp')}",
                     port["host_ip"], str(port["published"])) for port in service.get("ports", [])
                )
                actual = sorted(
                    (target, binding["HostIp"], binding["HostPort"])
                    for target, bindings in (json.loads(ports) or {}).items()
                    for binding in bindings or []
                )
                require(actual == expected, f"unexpected runtime port bindings: {name}")
            observed[name] = {"image": ref, "local_image_id": image_id,
                              "config_digest": self.config_digests[ref], "state": status,
                              "container_health": health or None, "exit_code": int(exit_code)}
        require(observed.keys() == services.keys(), "missing service observations")
        return {"observed_at_unix_ms": time.time_ns() // 1_000_000, "services": observed}

    def observe_logs(self):
        observation = json.loads(command("bounded host diagnostics observation failed", [
            sys.executable, "-I", OBSERVER, "--project", self.project, "--snapshot",
        ], env={**self.env, "DOCKER_HOST": self.docker[-1]}))
        require(observation["services"] == dict.fromkeys(
            ("master-data", "manufacturing", "article-relay"), "present_running"),
            "host observer did not see the expected running services")
        return observation


def domain_https(work, origin, path, port=443, *, ca=None):
    host = origin.removeprefix("https://")
    return command("TLS-verified domain request failed", [
        "curl", "-q", "-fsS", "--noproxy", "*", "--proto", "=https", "--max-time", "5",
        "--max-filesize", str(DOCUMENT_LIMIT), "--connect-to", f"{host}:443:127.0.0.1:{port}",
        "--cacert", ca or work / ".erp4us-preview/provider/issuer-ca.crt", origin + path,
    ])


def verify_discovery(discovery, issuer):
    require(discovery["issuer"] == issuer
            and all(discovery[key] == f"{issuer}/protocol/openid-connect/{endpoint}"
                    for key, endpoint in (("authorization_endpoint", "auth"),
                                          ("token_endpoint", "token"), ("jwks_uri", "certs"),
                                          ("end_session_endpoint", "logout"))),
            "unexpected OIDC discovery endpoints")


def bind_bom_author(directory, realm, policy, identity):
    demo, = realm["users"]
    require(demo["username"] == "demo" and set(policy["principals"]) == {demo["id"]}
            and policy["principals"][demo["id"]]["actor_id"] == demo["id"],
            "unexpected scoped Demo subject")
    author = identity["bom_author"]
    subject = author["actor_id"]
    require(subject != demo["id"], "BOM author must be separate from Demo")
    password = secrets.token_urlsafe(24)
    realm["users"].append({
        **demo, "id": subject, "username": "bom-author", "firstName": "BOM", "lastName": "Author",
        "email": "bom-author@example.invalid",
        "credentials": [{"type": "password", "value": password, "temporary": False}],
    })
    policy["principals"][subject] = author
    credentials = directory / "credentials.json"
    local_accounts = json.loads(verified_bytes(credentials))
    require(local_accounts.keys() == {"demo"}, "unexpected scoped Demo account")
    credentials.write_text(json.dumps({**local_accounts, "bom-author": password}))


def owner_address(runtime, service, port):
    container, = runtime.compose_run("cannot find candidate owner", "ps", "-q", service).decode().splitlines()
    network = f"{runtime.project}_default"
    fmt = ("{{index .Config.Labels \"com.docker.compose.project\"}}\n"
           "{{index .Config.Labels \"com.docker.compose.service\"}}\n"
           f"{{{{with index .NetworkSettings.Networks \"{network}\"}}}}{{{{.IPAddress}}}}{{{{end}}}}")
    project, name, address = runtime.docker_run(
        "cannot inspect candidate owner network", "container", "inspect", "--format", fmt, container
    ).decode().splitlines()
    require(project == runtime.project and name == service, "unexpected candidate owner identity")
    ip = IPv4Address(address)
    require(ip.is_private and not (ip.is_loopback or ip.is_link_local or ip.is_unspecified),
            "candidate owner is not on the private project bridge")
    return str(ip), port


def owner_request(address, path, *, token=None, document=None):
    connection = HTTPConnection(*address, timeout=5)
    headers = {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
        if path != "/v1/session":
            headers.update({"X-ERP4US-Tenant": alpha3.TENANT, "X-ERP4US-Organization": alpha3.ORGANIZATION})
    try:
        if document is None:
            connection.request("GET", path, headers=headers)
        else:
            headers["Content-Type"] = "application/json"
            connection.request("POST", path, json.dumps(document), headers=headers)
        response = connection.getresponse()
        data = response.read(DOCUMENT_LIMIT + 1)
        require(len(data) <= DOCUMENT_LIMIT, "candidate owner response exceeds size limit")
        return response.status, data
    except (HTTPException, OSError):
        raise RehearsalError("private candidate owner request failed") from None
    finally:
        connection.close()


def read_bom_author_token(expiry):
    def expired(_signal, _frame):
        raise RehearsalError("BOM author sign-in deadline elapsed")

    timeout = min(600, int((expiry - datetime.now(timezone.utc)).total_seconds()))
    require(timeout > 0, "store review expired before the BOM author step")
    previous = signal.signal(signal.SIGALRM, expired)
    signal.alarm(timeout)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            token = getpass.getpass("Paste the BOM author's private OIDC access token (hidden): ")
    except (EOFError, getpass.GetPassWarning):
        raise RehearsalError("BOM author input requires a private terminal") from None
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, previous)
    require(len(token) <= 8192 and re.fullmatch(r"[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+){2}", token),
            "invalid BOM author access token format")
    return token


def seed_scoped_bom(runtime, services, product, expiry):
    flags = ("--no-recreate", "--no-build", "--pull", "never")
    apps = sorted(services.keys() - completion_jobs(services)
                  - {"workspace-ui", "domain-edge", "preview-identity"})
    runtime.compose_run("catalog and owner startup failed", "up", "-d", *flags, "--wait",
                        "--wait-timeout", "180", *apps, timeout=210)
    # Serve the already staged OIDC callback while the price job waits for the
    # separate author. Public ingress remains closed under the access decision.
    runtime.compose_run("private sign-in shell startup failed", "up", "-d", "--no-deps", *flags,
                        "--wait", "--wait-timeout", "30", "workspace-ui", timeout=40)
    master_data = owner_address(runtime, "master-data", 8080)
    manufacturing = owner_address(runtime, "manufacturing", 8090)
    deadline = time.monotonic() + 30
    while True:
        try:
            if owner_request(master_data, "/health/ready")[0] == 204 and owner_request(
                    manufacturing, "/health/ready")[0] == 204:
                break
        except RehearsalError:
            pass
        require(time.monotonic() < deadline, "candidate owners were not ready on the private bridge")
        time.sleep(1)
    token = read_bom_author_token(expiry)
    author = product["identity"]["bom_author"]
    status, data = owner_request(master_data, "/v1/session", token=token)
    require(status == 200 and json.loads(data)["actor_id"] == author["actor_id"],
            "verified session is not the scoped BOM author")
    path = "/v1/manufacturing/bom-revisions"
    bom = product["seed"]["bom"]
    status, _ = owner_request(manufacturing, path, token=token, document=bom)
    require(status == 201, "scoped BOM creation failed")
    status, data = owner_request(manufacturing, f"{path}/{bom['sku']}/{bom['revision']}", token=token)
    require(status == 200, "scoped BOM readback failed")
    saved = json.loads(data)
    require(saved["sku"] == bom["sku"] and saved["revision"] == bom["revision"]
            and [{key: item[key] for key in ("sku", "pieces")} for item in saved["components"]]
            == bom["components"] and all(item["revision"] is None for item in saved["components"]),
            "scoped BOM readback differs from the signed seed")
    require(datetime.now(timezone.utc) < expiry, "store review expired before the price job")
    # Do not let Compose restart completed catalog or base jobs after the BOM
    # is written. The verified model's only remaining job is the price seed.
    runtime.compose_run("price job did not start", "up", "-d", "--no-deps", *flags, alpha3.PRICE)
    runtime.compose_run("price job did not complete successfully", "wait", alpha3.PRICE, timeout=120)


def start_identity(runtime, work, helper, product, tls_paths=None):
    clean_env = {"PATH": os.environ["PATH"], "HOME": str(work)}
    script = work / IDENTITY_SCRIPT
    identity = work / ".erp4us-preview"
    scoped = product["profile"] == ALPHA3_PRIVATE
    realm_name = SCOPED_DEMO_REALM if scoped else REALM
    prepare = ["prepare-scoped-demo", work / "scoped-identity"] if scoped else ["prepare"]
    if scoped:
        identity = work / "scoped-identity"
    command("synthetic identity preparation failed", [sys.executable, "-I", script, *prepare],
            env=clean_env)
    cert = identity / "provider/localhost.crt"
    realm_path = identity / f"realm/{realm_name}-realm.json"
    policy_path = identity / "identity-policy.json"
    domain = product.get("origins") if product["profile"] in HTTPS_PROFILES else None
    if domain:
        workspace, identity_origin = origins(domain)
        realm, policy = (json.loads(verified_bytes(path)) for path in (realm_path, policy_path))
        issuer, ui_config = configure_identity(realm, policy, domain, realm_name=realm_name)
        if scoped:
            bind_bom_author(identity, realm, policy, product["identity"])
            require(ui_config == product["identity"]["public_config"], "scoped public OIDC mismatch")
        realm_path.write_text(json.dumps(realm))
        policy_path.write_text(json.dumps(policy))
        ca = cert.with_name("issuer-ca.crt")
        key = cert.with_suffix(".key")
        if tls_paths:
            for source, target in zip(tls_paths, (cert, key, ca), strict=True):
                target.write_bytes(verified_bytes(source))
        else:
            sans = ",".join("DNS:" + origin.removeprefix("https://")
                            for origin in (workspace, identity_origin))
            command("synthetic HTTPS certificate generation failed", [
                "openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                "-subj", "/CN=ERP4US isolated domain rehearsal", "-addext", f"subjectAltName={sans}",
                "-out", cert, "-keyout", key,
            ])
            ca.write_bytes(verified_bytes(cert))
        runtime.stage("domain-edge", helper, [cert, key, ca, work / "nginx.conf"])
    runtime.stage("identity-tls", helper, [cert, cert.with_suffix(".key")])
    runtime.stage("identity-realm", helper, [realm_path])
    runtime.compose_run("Keycloak startup failed", "up", "-d", "--no-deps", "--no-build",
                        "--pull", "never", "preview-identity", *(["domain-edge"] if domain else []))
    public = work / "ui/public"
    public.mkdir(parents=True)
    if domain:
        deadline = time.monotonic() + 90
        while True:
            try:
                discovery = domain_https(work, identity_origin,
                                         f"/realms/{realm_name}/.well-known/openid-configuration",
                                         product.get("edge_port", 443), ca=ca)
                break
            except RehearsalError:
                require(time.monotonic() < deadline, "domain Keycloak discovery did not become ready")
                time.sleep(1)
        verify_discovery(json.loads(discovery), issuer)
        jwks = json.loads(domain_https(work, identity_origin,
                                      f"/realms/{realm_name}/protocol/openid-connect/certs",
                                      product.get("edge_port", 443), ca=ca))
        require(any(key.get("use") == "sig" and key.get("alg") == "RS256" for key in jwks["keys"]),
                "unexpected domain issuer signing keys")
        (identity / "issuer-jwks.json").write_text(json.dumps(jwks))
        (public / "demo-oidc.json").write_text(json.dumps(ui_config))
    else:
        command("TLS-verified issuer JWKS collection failed", [sys.executable, "-I", script, "configure"],
                env=clean_env, timeout=100)
        context = ssl.create_default_context(cafile=cert)
        opener = build_opener(ProxyHandler({}), HTTPSHandler(context=context))
        with opener.open(f"{ISSUER}/.well-known/openid-configuration", timeout=5) as response:
            verify_discovery(json.loads(response.read(DOCUMENT_LIMIT)), ISSUER)
    runtime.stage("owner-identity", helper, [policy_path, identity / "issuer-jwks.json"])
    runtime.stage("ui-public", helper, [public / "demo-oidc.json"])


def check_isolated_daemon(runtime):
    root = Path(runtime.docker_run(
        "isolated Docker root lookup failed", "info", "--format", "{{.DockerRootDir}}"
    ).decode().strip())
    pid = int((root.parent / "daemon.pid").read_text())
    namespace = Path("/proc/self/ns/net").stat()
    require(root.name == "docker-data" and pid > 1
            and os.path.samestat(namespace, Path(f"/proc/{pid}/ns/net").stat())
            and not os.path.samestat(namespace, Path("/proc/1/ns/net").stat()),
            "Docker daemon is not in the dedicated runtime namespace")
    links = json.loads(command("runtime interface inventory failed", ["ip", "-j", "link"]))
    require({item["ifname"] for item in links} == {"lo", "docker0"},
            "unexpected runtime interface before startup")
    for family in ("-4", "-6"):
        routes = json.loads(command("runtime routing inventory failed", [
            "ip", "-j", family, "route", "show", "table", "all",
        ]))
        require(all(route.get("dst") != "default" for route in routes),
                "external route exists in runtime namespace")


def start_stack(args, evidence, runtime, components, model, product, *, expiry=None):
    started = time.monotonic()
    runtime.compose_run("product container creation failed", "create", "--no-build", "--pull", "never",
                        timeout=120)
    helper = components["mongo"]["image"]
    for volume, files in STATIC_VOLUMES.items():
        runtime.stage(volume, helper, [args.work / "infrastructure/compose" / name for name in files])
    start_identity(runtime, args.work, helper, product, args.tls)
    scoped = args.profile == ALPHA3_PRIVATE
    if scoped:
        seed_scoped_bom(runtime, model["services"], product, expiry)
        evidence["scoped_bom_readback"] = "passed"
    if args.profile in HTTPS_PROFILES:
        workspace, identity = origins(product["origins"])
        expected = (product["identity"]["public_config"] if scoped else
                    {"workspaceOrigin": workspace, "issuer": f"{identity}/realms/{REALM}", "clientId": CLIENT})
    else:
        expected = {"issuer": ISSUER, "clientId": CLIENT}
    evidence["config_and_identity_seconds"] = round(time.monotonic() - started, 2)
    started = time.monotonic()
    if not scoped:
        runtime.compose_run("product startup failed", "up", "-d", "--no-build", "--pull", "never",
                            "--wait", "--wait-timeout", "180", timeout=210)
    evidence["runtime_inventory"] = runtime.check_services(model)
    if args.profile in HTTPS_PROFILES:
        if scoped:
            served = domain_https(args.work, workspace, "/demo-oidc.json", product["edge_port"],
                                  ca=args.work / "scoped-identity/provider/issuer-ca.crt")
        else:
            served = domain_https(args.work, workspace, "/demo-oidc.json")
        ui_config = json.loads(served)
    else:
        opener = build_opener(ProxyHandler({}))
        with opener.open(f"{UI_ORIGIN}/demo-oidc.json", timeout=5) as response:
            ui_config = json.loads(response.read(4096))
    require(ui_config == expected, "UI served unexpected OIDC configuration")
    evidence["stack_start_seconds"] = round(time.monotonic() - started, 2)
    evidence["seed_jobs_and_container_readiness"] = "passed"


def rehearse(args, evidence):
    verified, snapshot, components, product, ui_revision = prepare_inputs(args)
    model = json.loads(verified_bytes(snapshot))
    runtime = Runtime(args.work, snapshot, args.project)
    evidence.update(manifest_sha256=verified["manifest_sha256"],
                    images={role: component["image"] for role, component in components.items()},
                    profile=product["profile"],
                    engine=runtime.docker_run("Docker version", "version", "--format",
                                              "{{.Server.Version}}").decode().strip(),
                    compose=runtime.compose_run("Compose version", "version", "--short").decode().strip())
    private_install = args.profile in PRIVATE_PROFILES
    runtime.preflight(verified["minimum_free_bytes"], cold=not private_install,
                      edge_port=product.get("edge_port") if args.profile == ALPHA3_PRIVATE else None)
    started = time.monotonic()
    runtime.compose_run("cold product pull failed", "pull", timeout=900)
    evidence["pull_seconds" if private_install else "cold_pull_seconds"] = round(time.monotonic() - started, 2)
    runtime.check_images(components)
    if args.host_driver:
        command("isolated daemon handoff failed", [args.host_driver, "isolate"], timeout=90)
        check_isolated_daemon(runtime)
        runtime.check_images(components)
        evidence["runtime_and_probe_namespace_checks"] = "passed"
    if args.profile:
        require(datetime.now(timezone.utc) < verified["risk_expires_at"],
                "store risk review expired before container creation")
    if private_install:
        try:
            start_stack(args, evidence, runtime, components, model, product, expiry=verified["risk_expires_at"])
            require(datetime.now(timezone.utc) < verified["risk_expires_at"],
                    "store risk review expired during installation")
        except (RehearsalError, OSError, KeyError, TypeError, ValueError, AttributeError, KeyboardInterrupt):
            runtime.compose_run("private install failed and could not stop the project", "stop", timeout=120)
            evidence["partial_install_stopped"] = True
            raise
        return
    try:
        start_stack(args, evidence, runtime, components, model, product)
        evidence["host_diagnostics"] = runtime.observe_logs()
        if args.profile == DOMAIN_ALPHA:
            workspace, identity = origins(product["origins"])
            probe = [args.host_driver, "domain-probe", args.work, ui_revision, workspace, identity]
            command("isolated domain browser smoke failed", [*probe, "write"], timeout=180)
            evidence["domain_browser_probe"] = "passed"
        elif args.profile == RESTRICTED_DEVELOPMENT_ALPHA:
            command("isolated pinned product browser suite failed",
                    [args.host_driver, "product-probe", args.work, ui_revision], timeout=420)
            evidence["product_probe"] = {"revision": ui_revision, "outcome": "five-passed"}
            command("isolated UI #98 probe failed",
                    [args.host_driver, "restricted-probe", args.work, RESTRICTED_BROWSER_PROBE,
                     args.manifest, verified["manifest_sha256"]], timeout=300)
            evidence["restricted_probe"] = {"revision": RESTRICTED_BROWSER_PROBE, "outcome": "passed"}
        else:
            print("Stack ready. Run the pinned product browser suite on the separate probe workstation.",
                  file=sys.stderr)
            print(f"Private synthetic identity directory: {args.work / '.erp4us-preview'}", file=sys.stderr)
            confirmed = input("Enter the tested UI commit after the full product browser suite passes: ")
            require(confirmed == ui_revision, "product browser result not confirmed")
            evidence["browser_operator_confirmation"] = confirmed
        runtime.check_services(model)
        volumes = {name: runtime.volume(name) for name in model["volumes"]}
        runtime.compose_run("Compose stop failed", "stop", timeout=120)
        runtime.check_services(model, stopped=True)
        require(volumes == {name: runtime.volume(name) for name in volumes}, "stop changed project volumes")
        evidence["stop_and_volume_retention"] = "passed"
        if args.profile == DOMAIN_ALPHA:
            inventory = evidence["runtime_inventory"]["services"]
            stores = ("mongo", "nats")
            services = [name for name, state in inventory.items()
                        if state["state"] == "running" and name not in stores]
            require(datetime.now(timezone.utc) < verified["risk_expires_at"],
                    "store risk review expired before retained-stack start")
            for group in (stores, services):
                runtime.compose_run("retained stack start failed", "up", "-d", "--no-deps", "--no-recreate",
                                    "--no-build", "--pull", "never", "--wait", "--wait-timeout", "180",
                                    *group, timeout=210)
            runtime.check_services(model)
            command("domain browser retained-record readback failed", [*probe, "read"], timeout=180)
            require(volumes == {name: runtime.volume(name) for name in volumes},
                    "restart changed project volumes")
            evidence["restart_and_record_readback"] = "passed"
    finally:
        try:
            runtime.compose_run("Compose cleanup failed", "down", "--volumes", timeout=120)
            require(not any(runtime.project_resources(kind) for kind in ("container", "network", "volume")),
                    "rehearsal project resources remain after cleanup")
            evidence["cleanup"] = "passed"
        except RehearsalError as error:
            evidence["cleanup"] = str(error)
            raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("erpctl", "manifest", "signature", "trust-policy", "bundle", "inputs", "work"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    parser.add_argument("--trust-sha256", required=True)
    profiles = parser.add_mutually_exclusive_group()
    profiles.add_argument("--restricted-development-alpha", dest="profile", action="store_const",
                          const=RESTRICTED_DEVELOPMENT_ALPHA)
    profiles.add_argument("--domain-alpha-rehearsal", dest="profile", action="store_const",
                          const=DOMAIN_ALPHA)
    profiles.add_argument("--domain-alpha-private", dest="profile", action="store_const",
                          const=DOMAIN_PRIVATE)
    profiles.add_argument("--alpha3-restricted-private", dest="profile", action="store_const",
                          const=ALPHA3_PRIVATE)
    parser.add_argument("--host-driver", type=Path,
                        help="absolute reviewed standalone isolation and probe driver")
    parser.add_argument("--prepare-only", action="store_true",
                        help="authenticate and render a new private work directory without Docker")
    parser.add_argument("--tls", nargs=3, type=Path, metavar=("CERT_CHAIN", "KEY", "CA_BUNDLE"),
                        help="operator-owned PEM inputs for an approved private installation")
    parser.add_argument("--project", default=os.environ.get("COMPOSE_PROJECT_NAME"))
    args = parser.parse_args()
    if (not args.erpctl.is_absolute() or not args.work.is_absolute()
            or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,62}", args.project or "")):
        parser.error("absolute --erpctl, absolute new --work and a valid project name are required")
    needs_driver = bool(args.profile and args.profile not in PRIVATE_PROFILES and not args.prepare_only)
    if needs_driver != bool(args.host_driver and args.host_driver.is_absolute()):
        parser.error("an isolated rehearsal profile requires an absolute --host-driver")
    if bool(args.tls) != (args.profile in PRIVATE_PROFILES and not args.prepare_only):
        parser.error("an approved private installation requires --tls CERT_CHAIN KEY CA_BUNDLE")
    os.umask(0o077)
    evidence = {"outcome": "failed"}
    try:
        args.work.mkdir(mode=0o700)
    except OSError:
        sys.exit("Cannot create new private work directory")
    try:
        if args.prepare_only:
            verified, _, _, product, _ = prepare_inputs(args)
            evidence.update(outcome="prepared", profile=product["profile"],
                            manifest_sha256=verified["manifest_sha256"])
        else:
            rehearse(args, evidence)
            if args.profile in PRIVATE_PROFILES:
                evidence["outcome"] = "installed"
            else:
                evidence["outcome"] = ("completed-with-isolated-browser-probes" if args.profile
                                       else "completed-with-operator-confirmed-browser-probe")
    except RehearsalError as error:
        evidence["failure"] = str(error)
    except (OSError, KeyError, TypeError, AttributeError, ValueError, EOFError, URLError, KeyboardInterrupt):
        evidence["failure"] = "input, loopback readiness or rehearsal interrupted"
    finally:
        (args.work / "evidence.json").write_text(json.dumps(evidence, indent=2, sort_keys=True) + "\n")
    return 1 if evidence["outcome"] == "failed" else 0


if __name__ == "__main__":
    sys.exit(main())
