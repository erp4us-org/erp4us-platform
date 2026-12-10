#!/usr/bin/env python3
"""Rehearse the scoped Automation receipt path in a disposable Compose project."""

import argparse
from pathlib import Path
import secrets
import signal
import subprocess
from tempfile import TemporaryDirectory

from material_allocation import checkout, disposable_environment
from qualified_identity import select_qualified_identity


BACKEND = "d70033723395aaa11552145084db14ff435b21ec"
HERE = Path(__file__).resolve().parent
V1 = (
    "compose.yaml", "compose.delivery.yaml", "compose.manufacturing.yaml",
    "compose.sales.yaml", "compose.sales-events.yaml", "compose.inventory.yaml",
    "compose.procurement.yaml", "compose.procurement-approvals.yaml",
    "compose.preview-identity.yaml",
)
AUTOMATION = (
    "tests/integration/compose.novamotion-v2.yaml",
    "tests/integration/compose.automation-receipts.yaml",
    str(HERE / "compose.automation-receiving.yaml"),
)
COMPOSE = ["docker", "compose"]


def environments(work, backend):
    env = disposable_environment(work)
    if env["COMPOSE_PROJECT_NAME"] in {"erp4us", "erp4us-preview"}:
        raise RuntimeError("Automation receiving requires a disposable Compose project")
    env.update(
        COMPOSE_ENV_FILES=env["ERP4US_ENV_FILE"],
        ERP4US_TEST_ENV_FILE=env["ERP4US_ENV_FILE"],
        ERP4US_TEST_IDENTITY_DIR=str(work / "seed-identity"),
        ERP4US_TEST_NOVAMOTION_V2="1",
        ERP4US_PROCUREMENT_BUDGET_POLICY_FILE=str(backend / "contracts/examples/procurement/budget-policy-v1.json"),
        AUTOMATION_RECEIPT_NATS_CONFIG=str(work / "receipt-nats.conf"),
        AUTOMATION_RECEIPT_PUBLISH_PASSWORD=secrets.token_hex(32),
        AUTOMATION_RECEIPT_PULL_PASSWORD=secrets.token_hex(32),
    )
    env["ERP4US_IDENTITY_DIR"] = env["ERP4US_TEST_IDENTITY_DIR"]
    legacy = env | {"COMPOSE_FILE": ":".join(V1)}
    automation = env | {
        "COMPOSE_FILE": ":".join((*V1, *AUTOMATION)),
        "COMPOSE_PROFILES": "automation-receipts",
    }
    return legacy, automation


def rehearse(work, backend, check_config):
    legacy, automation = environments(work, backend)

    def run(env, *command, timeout=30):
        subprocess.run(command, cwd=backend, env=env, check=True, timeout=timeout)

    run(legacy, "sh", "scripts/init-dev.sh")
    run(automation, "python3", "tests/integration/automation_receipt_broker.py",
        automation["AUTOMATION_RECEIPT_NATS_CONFIG"])
    pin = select_qualified_identity(backend, automation)
    for env in (legacy, automation):
        run(env, *COMPOSE, "config", "--quiet")
    if check_config:
        print(f"Automation receiving Compose models resolve; qualified Keycloak: {pin['image']}")
        return


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check-config", action="store_true", required=True,
                        help="validate the pinned Compose models without starting services")
    args = parser.parse_args()
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    with TemporaryDirectory(prefix="erp4us-automation-receiving-") as directory:
        work = Path(directory)
        rehearse(work, checkout(work, "erp4us", BACKEND), args.check_config)


if __name__ == "__main__":
    main()
