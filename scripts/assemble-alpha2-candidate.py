#!/usr/bin/env python3
"""Render the unsigned, pull-only alpha.2 operator review packet without Docker."""

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys

from alpha_domain import CLIENT, REALM, configure_model, origins


ROOT = Path(__file__).resolve().parents[1]
ALPHA = ROOT / "infrastructure/alpha"


def pinned_input(name, digest):
    data = (ALPHA / name).read_bytes()
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError(f"{name} does not match the alpha.2 intake pin")
    return json.loads(data)


def assemble():
    intake = json.loads((ALPHA / "workspace-intake-110.json").read_bytes())
    publications = pinned_input("product-intake-94.json", intake["publications_sha256"])
    stores = pinned_input("restricted-development-alpha.json", intake["store_pins_sha256"])
    workspace = intake["workspace"]
    if workspace["backend_revision"] != publications["backend"]["revision"]:
        raise ValueError("Workspace and Backend source pins are incompatible")

    published = publications["published"]
    published["workspace-ui"] = workspace
    names = {"workspace-ui": "workspace-ui", "preview-identity": "preview-keycloak"}
    components = {
        role: {
            "image": f"ghcr.io/erp4us-org/{names.get(role, f'erp4us-runtime-{role}')}@{pin['manifest']}",
            "config_digest": pin["config"],
        }
        for role, pin in published.items()
    }
    components.update({
        role: {"image": store["image"], "config_digest": store["config_digest"]}
        for role, store in stores["stores"].items()
    })

    domain = intake["origins"]
    workspace_origin, identity_origin = origins(domain)
    compose = json.loads((ALPHA / "restricted-compose.json").read_bytes())
    configure_model(compose, domain)
    if {service["image_role"] for service in compose["services"].values()} != components.keys():
        raise ValueError("the domain model and alpha.2 image roles differ")
    for service in compose["services"].values():
        service["image"] = components[service.pop("image_role")]["image"]

    renderer = ROOT / "scripts/render-public-demo-edge.py"
    if not renderer.is_file():
        raise ValueError("the public edge renderer from Platform PR #109 is required")
    edge = subprocess.check_output([
        sys.executable, "-B", renderer, "--workspace", workspace_origin,
        "--identity", identity_origin,
    ])
    documents = {
        "compose.json": compose,
        "inventory.json": {**intake, "components": components,
                           "static_inputs": publications["static_inputs"]},
        "demo-oidc.json": {
            "workspaceOrigin": workspace_origin,
            "issuer": f"{identity_origin}/realms/{REALM}",
            "clientId": CLIENT,
        },
    }
    return {
        **{name: (json.dumps(data, indent=2, sort_keys=True) + "\n").encode()
           for name, data in documents.items()},
        "edge.conf": edge,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="new directory for review files")
    args = parser.parse_args()
    try:
        files = assemble()
        args.out.mkdir(mode=0o700)
        for name, data in files.items():
            (args.out / name).write_bytes(data)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"alpha.2 candidate: {error}\n")


if __name__ == "__main__":
    main()
