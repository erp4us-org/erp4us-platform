#!/usr/bin/env python3
"""Inspect reset scope for the pinned, default-profile source demonstrator."""

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys

from material_allocation import BACKEND


PROJECT = "erp4us-preview"
FILES = (
    "compose.yaml", "compose.delivery.yaml", "compose.manufacturing.yaml",
    "compose.preview-identity.yaml", "compose.diagnostics.yaml", "compose.sales.yaml",
    "compose.sales-events.yaml", "compose.inventory.yaml", "compose.procurement.yaml",
)
VOLUMES = {"mongo-data", "jetstream-data", "preview-identity-data"}
DOCKER = ("docker", "--host", "unix:///var/run/docker.sock")
LABEL = "com.docker.compose."


class Refused(ValueError):
    """Preflight could not establish the scope of the demonstrator."""


def clean_environment():
    return {
        key: value for key, value in os.environ.items()
        if not key.startswith(("COMPOSE_", "DEV_", "ERP4US_", "DOCKER_", "BUILDX_", "GIT_"))
    }


def read_command(command, backend, env, description):
    try:
        return subprocess.check_output(
            command, cwd=backend, env=env, stderr=subprocess.DEVNULL, timeout=30,
        )
    except (OSError, subprocess.SubprocessError) as error:
        raise Refused(f"could not {description}") from error


def compose_model(backend, env):
    if read_command(("git", "rev-parse", "HEAD"), backend, env, "verify Backend pin").decode().strip() != BACKEND:
        raise Refused("Backend checkout is not at the demonstrator pin")
    if read_command(("git", "rev-parse", "--show-prefix"), backend, env, "locate Backend root").strip():
        raise Refused("select the Backend checkout root")

    fixture_env = dict(env, ERP4US_IDENTITY_DIR="./.erp4us-preview")
    compose = [*DOCKER, "compose", "--project-name", PROJECT, "--env-file", os.devnull]
    for path in FILES:
        pinned = read_command(("git", "show", f"{BACKEND}:{path}"), backend, env, "read pinned Compose source")
        source = backend / path
        if source.is_symlink() or source.read_bytes() != pinned:
            raise Refused(f"Compose source differs from the pin: {path}")
        # Render the topology without reading the launcher's private compose.env.
        for key in re.findall(rb"\$\{(DEV_[A-Z_]+):\?", pinned):
            fixture_env[key.decode()] = "reset-preflight-fixture"
        compose.extend(("-f", path))
    return json.loads(read_command(
        (*compose, "config", "--no-env-resolution", "--format", "json"),
        backend, fixture_env, "render default-profile Compose model",
    ))


def volume_names(model):
    if model["name"] != PROJECT or model["volumes"].keys() != VOLUMES:
        raise Refused("unexpected project or named-volume inventory in the Compose model")
    names = {key: f"{PROJECT}_{key}" for key in VOLUMES}
    for key, name in names.items():
        definition = model["volumes"][key]
        if (definition["name"] != name or definition.get("external")
                or definition.get("driver", "local") != "local" or definition.get("driver_opts")):
            raise Refused(f"external, redirected or non-local volume in Compose: {key}")
    return names


class Inventory:
    def __init__(self, backend, env):
        self.backend = backend
        self.env = env

    def docker(self, *args):
        return read_command((*DOCKER, *args), self.backend, self.env, f"inspect Docker ({args[0]})").decode()

    def containers(self, filter_expression):
        return set(self.docker("ps", "--all", "--quiet", "--no-trunc", "--filter", filter_expression).splitlines())

    def project_volumes(self):
        return set(self.docker("volume", "ls", "--quiet", "--filter", f"label={LABEL}project={PROJECT}").splitlines())

    def container(self, container_id):
        # Deliberately project only ownership and mount metadata, never Config.Env.
        fields = [
            f'(index .Config.Labels "{LABEL}{key}")'
            for key in ("project", "project.working_dir", "project.config_files", "service", "oneoff")
        ]
        fields.extend((".Config.Image", ".Mounts"))
        template = "[" + ",".join("{{json " + field + "}}" for field in fields) + "]"
        return json.loads(self.docker("container", "inspect", "--format", template, container_id))

    def volume(self, name):
        fields = (".Driver", ".Scope", "(len .Options)", f'(index .Labels "{LABEL}project")',
                  f'(index .Labels "{LABEL}volume")')
        # Engine uses an empty label value, so test presence rather than value.
        anonymous = ('{{$anonymous := false}}{{range $key, $_ := .Labels}}'
                     '{{if eq $key "com.docker.volume.anonymous"}}{{$anonymous = true}}{{end}}{{end}}{{$anonymous}}')
        template = "[" + ",".join("{{json " + field + "}}" for field in fields) + "," + anonymous + "]"
        return json.loads(self.docker("volume", "inspect", "--format", template, name))


def inspect_mounts(backend, model, service, image, mounts, names):
    expected = {mount["target"]: mount for mount in model["services"][service].get("volumes", [])}
    volumes = {}
    for mount in mounts or []:
        target = mount["Destination"]
        definition = expected.pop(target, None)
        if definition is None:
            # The pinned Mongo image declares these VOLUME paths. Compose does
            # not name them on init containers; check Engine ownership separately.
            if (mount["Type"] == "volume" and image == model["services"]["mongo"]["image"]
                    and model["services"][service].get("image") == image
                    and target in ("/data/db", "/data/configdb")
                    and re.fullmatch(r"[a-f0-9]{64}", mount["Name"])):
                if mount["Name"] in volumes:
                    raise Refused("an anonymous volume has multiple mounts")
                volumes[mount["Name"]] = None
                continue
            raise Refused(f"unexpected mount on {service}")
        if mount["Type"] != definition["type"] or mount["RW"] == definition.get("read_only", False):
            raise Refused(f"changed mount on {service}")
        if mount["Type"] == "volume" and mount["Name"] == names[definition["source"]]:
            volumes[mount["Name"]] = definition["source"]
        elif mount["Type"] == "bind":
            source = Path(definition["source"])
            if str(source) != mount["Source"] or not source.resolve().is_relative_to(backend):
                raise Refused(f"bind mount outside the pinned workspace or changed on {service}")
        else:
            raise Refused(f"unexpected store on {service}")
    if expected:
        raise Refused(f"missing expected mounts on {service}")
    return volumes


def verify(backend, model, inventory):
    names = volume_names(model)
    if inventory.project_volumes() != set(names.values()):
        raise Refused("project volume inventory is missing, unowned or contains extra volumes")

    files = ",".join(str(backend / path) for path in FILES)
    services = set()
    attached = {}
    for container_id in inventory.containers(f"label={LABEL}project={PROJECT}"):
        project, workdir, config_files, service, oneoff, image, mounts = inventory.container(container_id)
        if (project != PROJECT or workdir != str(backend) or config_files != files
                or str(oneoff).lower() != "false" or service in services or service not in model["services"]
                or model["services"][service].get("profiles")):
            raise Refused("a project container is from another checkout, overlay set or profile, or is ambiguous")
        services.add(service)
        for name, key in inspect_mounts(backend, model, service, image, mounts, names).items():
            if name in attached:
                raise Refused("a volume has more than one project attachment")
            attached[name] = (key, container_id)

    if not set(names.values()).issubset(attached):
        raise Refused("expected named volumes must still be attached to their demonstrator containers")
    for name, (key, container_id) in attached.items():
        driver, scope, options, project, volume_key, anonymous = inventory.volume(name)
        if (driver, scope, options) != ("local", "local", 0):
            raise Refused("a mounted volume is non-local or has driver options")
        if key is not None and (project, volume_key, anonymous) != (PROJECT, key, False):
            raise Refused(f"Compose ownership labels do not match {key}")
        if key is None and (project, volume_key, anonymous) != ("", "", True):
            raise Refused("an extra Mongo store is not an Engine-created anonymous volume")
        if inventory.containers(f"volume={name}") != {container_id}:
            raise Refused("a project volume has a missing or foreign container attachment")


def preflight(backend, project, profile):
    if (project, profile) != (PROJECT, "default"):
        raise Refused(f"select project {PROJECT} and profile default (no active Compose profiles)")
    backend = backend.resolve(strict=True)
    env = clean_environment()
    verify(backend, compose_model(backend, env), Inventory(backend, env))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backend", type=Path, required=True)
    parser.add_argument("--project", required=True)
    parser.add_argument("--profile", required=True)
    args = parser.parse_args()
    try:
        preflight(args.backend, args.project, args.profile)
    except Refused as error:
        print(f"Reset preflight refused: {error}", file=sys.stderr)
        return 1
    except (KeyError, OSError, TypeError, ValueError):
        print("Reset preflight refused: unreadable or unexpected source or Docker metadata", file=sys.stderr)
        return 1
    print(f"{PROJECT} / default: verified local Compose mounts and volume ownership (read-only)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
