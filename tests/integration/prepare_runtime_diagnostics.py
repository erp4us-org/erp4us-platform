"""Add explicit runtime-test grants only to the generated disposable policy.
Source: erp4us#176, be9cfb3d7ce32b6ccb18d192a5350d3be92255da. No production policy changes.
"""
import json
import os
from pathlib import Path
from identity_fixture import DIRECTORY, TENANT, ORGANIZATION


def main():
    if os.getenv("ERP4US_RUNTIME_DIAGNOSTICS_E2E") != "1" or not os.getenv("COMPOSE_PROJECT_NAME", "").startswith("erp4us-rehearsal-"):
        raise SystemExit("Require the opted-in disposable rehearsal")
    path = Path(DIRECTORY) / "identity-policy.json"
    policy = json.loads(path.read_text())
    names = {"synthetic-tenant-admin", "synthetic-runtime", "synthetic-logs", "synthetic-second-logs"}
    if names.intersection(policy["principals"]):
        raise SystemExit("Refusing to overwrite an existing principal")
    if os.getenv("ERP4US_RUNTIME_DIAGNOSTICS_E2E") == "1":
        policy["principals"].update({
            "synthetic-tenant-admin": {
                "actor_id": "d2580cc1-fd50-4bd0-9f32-fd34bd32ef62",
                "grants": [{"tenant_id": TENANT, "organization_id": ORGANIZATION,
                            "permissions": ["tenant.admin", "platform.runtime.read", "platform.logs.read"]}],
            },
            "synthetic-runtime": {"actor_id": "1aeefb38-e817-4b9d-a14d-e8acd9ecc768",
                                  "grants": [], "platform_permissions": ["platform.runtime.read"]},
            "synthetic-logs": {"actor_id": "87dfb945-1960-414c-a1e6-433fa802134c",
                               "grants": [], "platform_permissions": ["platform.logs.read"]},
            "synthetic-second-logs": {"actor_id": "1fc8e50a-8cb7-48ef-be87-4a346401b74c",
                                      "grants": [], "platform_permissions": ["platform.logs.read"]},
        })
    path.write_text(json.dumps(policy, indent=2) + "\n")


if __name__ == "__main__":
    main()
