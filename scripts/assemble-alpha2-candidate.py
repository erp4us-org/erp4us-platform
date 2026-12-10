#!/usr/bin/env python3
"""Render the unsigned, pull-only alpha.2 operator review packet without Docker."""

import argparse
import json
from pathlib import Path

from alpha_domain import CLIENT, REALM, configure_model, edge_config, origins
from alpha_product import alpha2_intake


ROOT = Path(__file__).resolve().parents[1]
ALPHA = ROOT / "infrastructure/alpha"


def assemble(*, demo_route_fixture=False):
    intake, publications, stores = alpha2_intake()
    workspace = intake["workspace"]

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
    if demo_route_fixture:
        domain = {"workspace": "https://workspace.example.test",
                  "identity": "https://identity.example.test"}
        intake = {**intake, "origins": domain, "profile": "alpha3-demo-route-fixture"}
    workspace_origin, identity_origin = origins(domain)
    compose = json.loads((ALPHA / "restricted-compose.json").read_bytes())
    configure_model(compose, domain)
    if {service["image_role"] for service in compose["services"].values()} != components.keys():
        raise ValueError("the domain model and alpha.2 image roles differ")
    for service in compose["services"].values():
        service["image"] = components[service.pop("image_role")]["image"]

    edge = edge_config(domain, public_synthetic=True, demo_route_fixture=demo_route_fixture)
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
    parser.add_argument("--demo-route-fixture", action="store_true",
                        help="prepare an unsigned Alpha.3 route fixture using Alpha.2 image pins and .test origins")
    args = parser.parse_args()
    try:
        files = assemble(demo_route_fixture=args.demo_route_fixture)
        args.out.mkdir(mode=0o700)
        for name, data in files.items():
            (args.out / name).write_bytes(data)
    except (OSError, ValueError) as error:
        parser.exit(1, f"alpha.2 candidate: {error}\n")


if __name__ == "__main__":
    main()
