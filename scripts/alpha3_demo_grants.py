"""Render the proposed multi-company principal from the frozen owner inputs."""

import argparse
import json
from pathlib import Path

from alpha3_candidate import ALPHA, ORGANIZATION, PRINCIPAL, SEED, TENANT, sha256

SCOPES = ALPHA / "alpha3-multi-company-demo.json"
CATALOG = "services/master-data/src/novamotion-companies-v2.json"


def checked_json(source, name, digest):
    data = (source / name).read_bytes()
    if sha256(data) != digest:
        raise ValueError(f"{name} does not match the frozen Alpha.3 owner input")
    return json.loads(data)


def render_principal(source):
    intake = json.loads((ALPHA / "alpha3-intake-169.json").read_bytes())
    principal = checked_json(source, PRINCIPAL, intake["identity"]["demo_principal_sha256"])
    catalog = checked_json(source, CATALOG, SEED["source_sha256"][CATALOG])
    scopes = json.loads(SCOPES.read_bytes())["read_only_organizations"]

    automation, = principal["grants"]
    expected = {company["organization"] for company in catalog["companies"]}
    if (catalog["tenant"] != TENANT or automation["tenant_id"] != TENANT
            or automation["organization_id"] != ORGANIZATION
            or ORGANIZATION in scopes or len(scopes) != 5
            or {ORGANIZATION, *scopes} != expected):
        raise ValueError("the Demo scopes must match exactly the six frozen v2 seed companies")

    read_permissions = [permission for permission in automation["permissions"]
                        if permission.endswith(".read")]
    principal["grants"].extend(
        {"tenant_id": TENANT, "organization_id": organization, "permissions": read_permissions}
        for organization in scopes
    )
    return principal


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="directory with the pinned Backend principal and seed catalog")
    args = parser.parse_args()
    try:
        print(json.dumps(render_principal(args.source), indent=2))
    except (OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
