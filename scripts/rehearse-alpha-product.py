#!/usr/bin/env python3
"""Rehearse a signed AI-off product bundle on a disposable, empty Docker host."""

import argparse
from datetime import datetime, timezone
import hashlib
import io
import json
import os
from pathlib import Path
import platform
import re
import secrets
import shutil
import ssl
import subprocess
import sys
import tarfile
import time
from urllib.error import URLError
from urllib.request import HTTPSHandler, ProxyHandler, build_opener

from alpha_product import (IDENTITY_SCRIPT, PRODUCT_ROLES, RESTRICTED_BROWSER_PROBE,
                           RESTRICTED_DEVELOPMENT_ALPHA, STATIC_INPUTS, STATIC_VOLUMES)


ISSUER = "https://127.0.0.1:9443/realms/erp4us-preview"
UI_ORIGIN = "http://127.0.0.1:4200"
DOCUMENT_LIMIT = 1024 * 1024
OBSERVER = Path(__file__).with_name("observe-preview-runtime.py")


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
    if args.restricted_development_alpha:
        verification.append("--restricted-development-alpha")
    verified = json.loads(command("erpctl bundle verification failed", verification))
    manifest = json.loads(verified_bytes(args.manifest, verified["manifest_sha256"]))
    inventory = json.loads(verified_bytes(
        args.bundle / "inventory.json", manifest["alpha_bundle"]["inventory_sha256"]))
    if args.restricted_development_alpha:
        require(inventory["profile"] == RESTRICTED_DEVELOPMENT_ALPHA, "restricted development inventory")
        verified["risk_expires_at"] = min(datetime.fromisoformat(store["expires_at"])
                                          for store in inventory["stores"].values())
        product = json.loads(verified_bytes(
            args.bundle / "rehearsal.json", inventory["rehearsal_sha256"]))
        require(product["profile"] == RESTRICTED_DEVELOPMENT_ALPHA, "restricted development profile")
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
    return verified, snapshot, components, product["profile"], ui_revision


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

    def docker_run(self, stage, *args, **kwargs):
        return command(stage, [*self.docker, *args], env=self.env, **kwargs)

    def compose_run(self, stage, *args, **kwargs):
        return command(stage, [*self.compose, *args], env=self.env, **kwargs)

    def project_resources(self, kind):
        return self.docker_run(f"cannot list project {kind}", kind, "ls", "-q",
                               "--filter", f"label=com.docker.compose.project={self.project}")

    def preflight(self, minimum_free_bytes):
        require(platform.system() == "Linux" and platform.machine() == "x86_64", "Linux amd64 host required")
        identity = self.docker_run("cannot query Docker host", "info", "--format",
                                   "{{json .OSType}}\n{{json .Architecture}}\n{{json .DockerRootDir}}")
        os_type, arch, root = map(json.loads, identity.splitlines())
        require(os_type == "linux" and arch in ("amd64", "x86_64"), "Docker host platform")
        require(not self.docker_run("cannot list daemon images", "image", "ls", "-aq"),
                "cold rehearsal requires an empty image cache")
        require(Path(root).is_dir() and shutil.disk_usage(root).free >= minimum_free_bytes,
                "local Docker data root unavailable or insufficient free space")
        require(not any(self.project_resources(kind) for kind in ("container", "network", "volume")),
                "rehearsal project already exists")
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
            require(image_platform == "linux/amd64" and image_id == component["config_digest"]
                    and ref.removeprefix("docker.io/").removeprefix("library/") in normalized,
                    f"platform, digest or config identity mismatch for {role}")
            self.image_ids[ref] = image_id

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
        jobs = {dependency for service in services.values()
                for dependency, spec in service.get("depends_on", {}).items()
                if spec["condition"] == "service_completed_successfully"}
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
            observed[name] = {"image": ref, "config_digest": image_id, "state": status,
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


def start_identity(runtime, work, helper):
    clean_env = {"PATH": os.environ["PATH"], "HOME": str(work)}
    script = work / IDENTITY_SCRIPT
    command("synthetic identity preparation failed", [sys.executable, "-I", script, "prepare"],
            env=clean_env)
    identity = work / ".erp4us-preview"
    cert = identity / "provider/localhost.crt"
    runtime.stage("identity-tls", helper, [cert, cert.with_suffix(".key")])
    runtime.stage("identity-realm", helper, [identity / "realm/erp4us-preview-realm.json"])
    runtime.compose_run("Keycloak startup failed", "up", "-d", "--no-deps", "--no-build",
                        "--pull", "never", "preview-identity")
    public = work / "ui/public"
    public.mkdir(parents=True)
    command("TLS-verified issuer JWKS collection failed", [sys.executable, "-I", script, "configure"],
            env=clean_env, timeout=100)
    context = ssl.create_default_context(cafile=cert)
    opener = build_opener(ProxyHandler({}), HTTPSHandler(context=context))
    with opener.open(f"{ISSUER}/.well-known/openid-configuration", timeout=5) as response:
        discovery = json.loads(response.read(DOCUMENT_LIMIT))
    require(discovery["issuer"] == ISSUER
            and all(discovery[key] == f"{ISSUER}/protocol/openid-connect/{endpoint}"
                    for key, endpoint in (("authorization_endpoint", "auth"),
                                          ("token_endpoint", "token"), ("jwks_uri", "certs"))),
            "unexpected OIDC discovery endpoints")
    runtime.stage("owner-identity", helper, [identity / "identity-policy.json",
                                             identity / "issuer-jwks.json"])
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


def rehearse(args, evidence):
    verified, snapshot, components, profile, ui_revision = prepare_inputs(args)
    model = json.loads(verified_bytes(snapshot))
    runtime = Runtime(args.work, snapshot, args.project)
    evidence.update(manifest_sha256=verified["manifest_sha256"],
                    images={role: component["image"] for role, component in components.items()},
                    profile=profile,
                    engine=runtime.docker_run("Docker version", "version", "--format",
                                              "{{.Server.Version}}").decode().strip(),
                    compose=runtime.compose_run("Compose version", "version", "--short").decode().strip())
    runtime.preflight(verified["minimum_free_bytes"])
    started = time.monotonic()
    runtime.compose_run("cold product pull failed", "pull", timeout=900)
    evidence["cold_pull_seconds"] = round(time.monotonic() - started, 2)
    runtime.check_images(components)
    if args.restricted_development_alpha:
        command("isolated daemon handoff failed", [args.host_driver, "isolate"], timeout=90)
        check_isolated_daemon(runtime)
        runtime.check_images(components)
        require(datetime.now(timezone.utc) < verified["risk_expires_at"],
                "store risk review expired before container creation")
        evidence["runtime_and_probe_namespace_checks"] = "passed"
    try:
        started = time.monotonic()
        runtime.compose_run("product container creation failed", "create", "--no-build", "--pull", "never",
                            timeout=120)
        helper = components["mongo"]["image"]
        for volume, files in STATIC_VOLUMES.items():
            runtime.stage(volume, helper, [args.work / "infrastructure/compose" / name for name in files])
        start_identity(runtime, args.work, helper)
        evidence["config_and_identity_seconds"] = round(time.monotonic() - started, 2)
        started = time.monotonic()
        runtime.compose_run("product startup failed", "up", "-d", "--no-build", "--pull", "never",
                            "--wait", "--wait-timeout", "180", timeout=210)
        evidence["runtime_inventory"] = runtime.check_services(model)
        evidence["host_diagnostics"] = runtime.observe_logs()
        opener = build_opener(ProxyHandler({}))
        with opener.open(f"{UI_ORIGIN}/demo-oidc.json", timeout=5) as response:
            require(json.loads(response.read(4096)) == {
                "issuer": ISSUER, "clientId": "erp4us-workspace",
            }, "UI served unexpected OIDC configuration")
        evidence["stack_start_seconds"] = round(time.monotonic() - started, 2)
        evidence["seed_jobs_and_container_readiness"] = "passed"
        if args.restricted_development_alpha:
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
    parser.add_argument("--restricted-development-alpha", action="store_true",
                        help="select the signed synthetic rehearsal profile; requires both browser probes")
    parser.add_argument("--host-driver", type=Path,
                        help="absolute reviewed standalone isolation and probe driver")
    parser.add_argument("--project", default=os.environ.get("COMPOSE_PROJECT_NAME"))
    args = parser.parse_args()
    if (not args.erpctl.is_absolute() or not args.work.is_absolute()
            or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,62}", args.project or "")):
        parser.error("absolute --erpctl, absolute new --work and a valid project name are required")
    if args.restricted_development_alpha != bool(args.host_driver and args.host_driver.is_absolute()):
        parser.error("restricted development alpha requires an absolute --host-driver")
    os.umask(0o077)
    evidence = {"outcome": "failed"}
    try:
        args.work.mkdir(mode=0o700)
    except OSError:
        sys.exit("Cannot create new private work directory")
    try:
        rehearse(args, evidence)
        evidence["outcome"] = ("completed-with-isolated-browser-probes" if args.restricted_development_alpha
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
