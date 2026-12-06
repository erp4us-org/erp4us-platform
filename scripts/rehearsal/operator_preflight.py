#!/usr/bin/env python3
"""Read-only host checks for the pinned default Preview demonstrator."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys

from material_allocation import BACKEND, SCENARIO, UI
from reset_preflight import (
    LABEL, PROJECT, VOLUMES, Inventory, Refused, clean_environment, compose_model, read_command, verify,
)
from reset_reseed_ci import smoke


SDK = SCENARIO["backend"]["sdk_revision"]
NODE = "v24.22.3"
ORIGIN = "http://127.0.0.1:4200"
PUBLICATIONS = {
    "master-data": (8080, 8080),
    "manufacturing": (8090, 8090),
    "diagnostics": (8091, 8091),
    "sales": (8092, 8092),
    "inventory": (8093, 8093),
    "procurement": (8094, 8094),
    "preview-identity": (9443, 8443),
}
PORTS = {4200, *(host for host, _ in PUBLICATIONS.values())}


def command(cwd, env, *args):
    return read_command(args, cwd, env, f"run {' '.join(args[:2])}").decode().strip()


def memory_available():
    for line in Path("/proc/meminfo").read_text().splitlines():
        if line.startswith("MemAvailable:"):
            return int(line.split()[1]) * 1024
    raise Refused("Linux did not report MemAvailable")


def resources(work, docker_root):
    return {
        "available_memory_bytes": memory_available(),
        "available_logical_cpus": len(os.sched_getaffinity(0)),
        "load_average_1m": os.getloadavg()[0],
        "workspace_free_bytes": shutil.disk_usage(work).free,
        "docker_root_free_bytes": shutil.disk_usage(docker_root).free,
    }


def verify_source(root, revision, lockfile, env):
    if (command(root, env, "git", "rev-parse", "HEAD") != revision
            or command(root, env, "git", "rev-parse", "--show-prefix")
            or command(root, env, "git", "--no-optional-locks", "status", "--porcelain", "--ignored=matching")):
        raise Refused("use a fresh checkout root at each exact pin with no local or ignored files")
    return hashlib.sha256((root / lockfile).read_bytes()).hexdigest()


def listeners(work, env):
    addresses = {}
    for line in command(work, env, "ss", "-H", "-ltn").splitlines():
        address, port = line.split()[3].rsplit(":", 1)
        addresses.setdefault(int(port), set()).add(address)
    return addresses


def verify_publications(runtime, bound):
    if not set(PUBLICATIONS).issubset(runtime):
        raise Refused("missing published Preview service")
    for service, ports in runtime.items():
        expected = {}
        if service in PUBLICATIONS:
            host, container = PUBLICATIONS[service]
            expected[f"{container}/tcp"] = [{"HostIp": "127.0.0.1", "HostPort": str(host)}]
        if {port: mappings for port, mappings in (ports or {}).items() if mappings} != expected:
            raise Refused("unexpected Docker port publication in the default Preview project")
    # Engine NAT can publish without a userspace socket. Angular must have one.
    if bound.get(4200) != {"127.0.0.1"} or any(
        bound.get(port, set()) - {"127.0.0.1"} for port in PORTS
    ):
        raise Refused("unexpected host listener on a Preview port")


def check_running(backend, env):
    model = compose_model(backend, env)
    inventory = Inventory(backend, env)
    verify(backend, model, inventory)  # #44 read-only reset-scope preflight
    expected_running = {
        service for service, definition in model["services"].items()
        if not definition.get("profiles") and not service.endswith(("-init", "-seed"))
    }
    running = {}
    for container_id in inventory.containers(f"label={LABEL}project={PROJECT}"):
        service, status, exit_code, network, ports = json.loads(inventory.docker(
            "container", "inspect", "--format",
            '[{{json (index .Config.Labels "com.docker.compose.service")}},'
            '{{json .State.Status}},{{json .State.ExitCode}},{{json .HostConfig.NetworkMode}},'
            '{{json .NetworkSettings.Ports}}]', container_id,
        ))
        if network != f"{PROJECT}_default":
            raise Refused("unexpected network mode in the default Preview project")
        if status == "running":
            running[service] = (ports, container_id)
        elif status != "exited" or exit_code != 0:
            raise Refused("a Preview container is neither running nor successfully finished")
    if running.keys() != expected_running:
        raise Refused("unexpected running service inventory for the default Preview project")
    verify_publications({name: ports for name, (ports, _) in running.items()}, listeners(backend, env))
    smoke(backend, env)
    command(backend, env, "curl", "-fsS", "--noproxy", "*", "--max-time", "5",
            "-o", os.devnull, f"{ORIGIN}/local-access")
    print("Default Preview: owner readiness, OIDC discovery, UI, loopback and reset scope passed", flush=True)
    return [container_id for _, container_id in running.values()]


def preflight(backend, ui, env):
    if (platform.system(), platform.machine()) != ("Linux", "x86_64"):
        raise Refused("the pinned operator demonstrator requires Linux amd64")
    if any(key.upper().startswith(("COMPOSE_", "DEV_", "ERP4US_", "DOCKER_", "BUILDX_",
                                   "GIT_", "NPM_CONFIG_", "NODE_OPTIONS")) for key in env):
        raise Refused("start in a fresh shell without launcher, Docker, Git or Node/npm overrides")
    versions = {
        "git": command(backend, env, "git", "--version"),
        "openssl": command(backend, env, "openssl", "version"),
        "curl": command(backend, env, "curl", "--version").splitlines()[0],
        "python": platform.python_version(),
        "node": command(ui, env, "node", "--version"),
        "npm": command(ui, env, "npm", "--version"),
        "ss": command(backend, env, "ss", "-V"),
    }
    if versions["node"] != NODE:
        raise Refused(f"use Node {NODE}")
    inventory = Inventory(backend, env)
    client, server, engine_os, engine_arch = inventory.docker(
        "version", "--format", "{{.Client.Version}} {{.Server.Version}} {{.Server.Os}} {{.Server.Arch}}",
    ).split()
    if (engine_os, engine_arch) != ("linux", "amd64") or int(server.split(".")[0]) < 28:
        raise Refused("use a local Linux amd64 Docker Engine 28 or later")
    versions.update(docker_client=client, docker_engine=server,
                    compose=inventory.docker("compose", "version", "--short").strip(),
                    buildx=inventory.docker("buildx", "version").strip())
    docker_root = Path(inventory.docker("info", "--format", "{{.DockerRootDir}}").strip())
    if not docker_root.is_absolute():
        raise Refused("Docker data root is not an absolute local path")
    usage = resources(backend, docker_root)
    if not all(usage[key] > 0 for key in (
        "available_memory_bytes", "available_logical_cpus", "workspace_free_bytes", "docker_root_free_bytes"
    )):
        raise Refused("could not establish nonzero workspace and Docker headroom")
    print(json.dumps({"os": platform.freedesktop_os_release()["PRETTY_NAME"],
                      "kernel": platform.release(), "architecture": "amd64",
                      "versions": versions, "before_build": usage}, sort_keys=True), flush=True)

    backend_lock = verify_source(backend, BACKEND, "Cargo.lock", env)
    ui_lock = verify_source(ui, UI, "package-lock.json", env)
    sdk_sources = {line for line in (backend / "Cargo.lock").read_text().splitlines()
                   if line.startswith('source = "git+https://github.com/erp4us-org/erp4us-sdk')}
    if sdk_sources != {f'source = "git+https://github.com/erp4us-org/erp4us-sdk?rev={SDK}#{SDK}"'}:
        raise Refused("Backend lockfile does not resolve the reviewed SDK pin")
    print(json.dumps({"backend": BACKEND, "backend_lock_sha256": backend_lock, "ui": UI,
                      "ui_lock_sha256": ui_lock, "sdk": SDK}, sort_keys=True), flush=True)

    project_filter = f"label={LABEL}project={PROJECT}"
    if (inventory.containers(project_filter)
            or inventory.docker("network", "ls", "--quiet", "--filter", project_filter).strip()
            or inventory.project_volumes()
            or {f"{PROJECT}_{name}" for name in VOLUMES}.intersection(
                inventory.docker("volume", "ls", "--format", "{{.Name}}").splitlines()
            )):
        raise Refused("the fixed Preview project is not empty")
    busy = PORTS.intersection(listeners(backend, env))
    if busy:
        raise Refused(f"Preview TCP ports already in use: {', '.join(map(str, sorted(busy)))}")
    return docker_root


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backend", type=Path, required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--ui", type=Path, help="check the host and fresh pinned source inputs")
    mode.add_argument("--running", action="store_true", help="check the running default Preview project")
    args = parser.parse_args()
    try:
        backend = args.backend.resolve(strict=True)
        if args.running:
            check_running(backend, clean_environment())
        else:
            preflight(backend, args.ui.resolve(strict=True), os.environ)
            print("Default Preview preflight passed (read-only; no capacity or deployment approval)")
    except Refused as error:
        print(f"Operator preflight refused: {error}", file=sys.stderr)
        return 1
    except (OSError, ValueError, IndexError, KeyError, TypeError, RuntimeError, subprocess.SubprocessError):
        print("Operator preflight refused: unreadable or unexpected host or source metadata", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
