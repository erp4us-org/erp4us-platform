#!/usr/bin/env python3
"""Rehearse the scoped Automation order through dispatch in a disposable Compose project."""

import argparse
import json
from pathlib import Path
import secrets
import shutil
import signal
import socket
import subprocess
from tempfile import TemporaryDirectory

from automation_oidc import CLIENT, EXECUTION_ACTORS, ISSUER
from material_allocation import (
    SOURCE_WORKSPACE_BACKEND, SOURCE_WORKSPACE_UI, disposable_environment, install_browser,
    require_unused_project,
)
from qualified_identity import (
    checkout_identity_source, select_qualified_identity, write_qualified_identity_override,
)
from source_checkout import checkout


# Reviewed merge of erp4us #461.
BACKEND = "15d8f1a6f2807fc3da84693fff93729c76da95ec"
# Development-only owner combination, from merged erp4us #529.
WAREHOUSE_BACKEND = "6278a4a7e58f1a879a009664f3e78fd2c6cc7de8"
# Reviewed merge of erp4us-ui #197; covers both receipt and saved dispatch.
WORKSPACE_UI = "4402f4703e3ef4d61cddd5aa49635e28ed3b5878"
HERE = Path(__file__).resolve().parent
DISPATCH_BROWSER = HERE / "compose.automation-dispatch-browser.yaml"
V1 = (
    "compose.yaml", "compose.delivery.yaml", "compose.manufacturing.yaml",
    "compose.sales.yaml", "compose.sales-events.yaml", "compose.inventory.yaml",
    "compose.procurement.yaml", "compose.procurement-approvals.yaml",
    "compose.preview-identity.yaml",
)
AUTOMATION = (
    "tests/integration/compose.novamotion-v2.yaml",
    "tests/integration/compose.automation-receipts.yaml",
    "tests/integration/compose.automation-production.yaml",
    "tests/integration/compose.automation-dispatch.yaml",
    str(HERE / "compose.automation-receiving.yaml"),
)
COMPOSE = ["docker", "compose"]
LEGACY_APIS = ("master-data", "manufacturing", "sales", "inventory")
PORTS = {
    "ERP4US_PORT": "18180",
    "ERP4US_MANUFACTURING_PORT": "18190",
    "ERP4US_SALES_PORT": "18192",
    "ERP4US_INVENTORY_PORT": "18193",
    "ERP4US_PROCUREMENT_PORT": "18194",
}


def environments(work, backend):
    env = disposable_environment(work)
    if env["COMPOSE_PROJECT_NAME"] in {"erp4us", "erp4us-preview"}:
        raise RuntimeError("The Automation rehearsal requires a disposable Compose project")
    env.update(PORTS)
    env.update(
        NO_PROXY="127.0.0.1",
        no_proxy="127.0.0.1",
        COMPOSE_ENV_FILES=env["ERP4US_ENV_FILE"],
        ERP4US_TEST_ENV_FILE=env["ERP4US_ENV_FILE"],
        ERP4US_TEST_IDENTITY_DIR=str(work / "seed-identity"),
        ERP4US_TEST_NOVAMOTION_V2="1",
        ERP4US_PROCUREMENT_BUDGET_POLICY_FILE=str(backend / "contracts/examples/procurement/budget-policy-v1.json"),
        AUTOMATION_RECEIPT_NATS_CONFIG=str(work / "receipt-nats.conf"),
    )
    for role in (
        "RECEIPT_PUBLISH", "RECEIPT_PULL", "COMPLETION", "PRODUCTION",
        "DISPATCH_PUBLISH", "DISPATCH_PULL", "DISPATCH_RESULT_PUBLISH", "DISPATCH_RESULT_PULL",
    ):
        env[f"AUTOMATION_{role}_PASSWORD"] = secrets.token_hex(32)
    env["ERP4US_IDENTITY_DIR"] = env["ERP4US_TEST_IDENTITY_DIR"]
    legacy = env | {"COMPOSE_FILE": ":".join(V1)}
    automation = env | {
        "COMPOSE_FILE": ":".join((*V1, *AUTOMATION)),
        "COMPOSE_PROFILES": "automation-receipts,automation-production,automation-dispatch",
    }
    return legacy, automation


def prepare_workspace(work, env, numbered_purchase):
    ui = checkout(work, "erp4us-ui", SOURCE_WORKSPACE_UI if numbered_purchase else WORKSPACE_UI)
    for spec in ("automation-receipt-status", "automation-saved-dispatch"):
        shutil.copyfile(HERE / f"{spec}.ts", ui / f"tests/platform-{spec}.spec.ts")
    (ui / "public/demo-oidc.json").write_text(json.dumps({
        "issuer": ISSUER,
        "clientId": CLIENT,
        "automationPurchaseReceiptStatus": True,
    }))
    install_browser(ui, env)
    return ui


def rehearse(work, backend, check_config, warehouse_history, numbered_purchase):
    legacy, automation = environments(work, backend)
    identity = backend / ".erp4us-preview"
    dispatch_identity = work / "dispatch-identity"
    evidence = work / "saved-dispatch.json"
    adapter = str(HERE / "automation_oidc.py")

    def run(env, *command, timeout=30):
        subprocess.run(command, cwd=backend, env=env, check=True, timeout=timeout)

    run(legacy, "sh", "scripts/init-dev.sh")
    run(automation, "python3", "tests/integration/automation_receipt_broker.py",
        automation["AUTOMATION_RECEIPT_NATS_CONFIG"], "--production", "--dispatch")
    run(legacy, "python3", "tests/integration/identity_fixture.py")
    seed_policy = Path(legacy["ERP4US_IDENTITY_DIR"]) / "identity-policy.json"
    principals = json.loads(seed_policy.read_text())["principals"]
    for variable, subject in EXECUTION_ACTORS.items():
        automation[variable] = principals[subject]["actor_id"]
    run(legacy, "python3", "scripts/preview-identity.py", "prepare")
    history_flag = ("--warehouse-history",) if warehouse_history else ()
    run(legacy, "python3", "-B", adapter, "prepare", legacy["ERP4US_IDENTITY_DIR"], str(identity), *history_flag)
    oidc = automation | {"ERP4US_IDENTITY_DIR": str(identity)}
    dispatch = oidc | {
        "COMPOSE_FILE": f"{oidc['COMPOSE_FILE']}:{DISPATCH_BROWSER}",
        "ERP4US_IDENTITY_DIR": str(dispatch_identity),
        "ERP4US_EXECUTION_E2E": "1",
        "ERP4US_PREVIEW_BUDGET_APPROVALS": "1",
        "ERP4US_PREVIEW_PURCHASE_ISSUANCE": "1",
        "ERP4US_PREVIEW_RECEIVING": "1",
        "ERP4US_AUTOMATION_SAVED_DISPATCH": str(evidence),
    }
    run(dispatch, "python3", "scripts/preview-identity.py", "prepare-execution", str(dispatch_identity))
    run(dispatch, "python3", "-B", adapter, "prepare-dispatch", legacy["ERP4US_IDENTITY_DIR"], str(dispatch_identity))
    for env in (legacy, automation, oidc, dispatch):
        run(env, *COMPOSE, "config", "--quiet")
    if check_config:
        pin = select_qualified_identity(checkout_identity_source(work), automation)
        print(f"Automation owner and browser models resolve; qualified Keycloak: {pin['image']}")
        return

    require_unused_project(backend, automation)
    ports = (*PORTS.values(), "9443", "4200", "19443", "14200")
    for port in ports:
        with socket.socket() as probe:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            probe.bind(("127.0.0.1", int(port)))
            probe.listen(1)

    override = work / "qualified-identity.yaml"
    write_qualified_identity_override(work, oidc, override)
    for env in (oidc, dispatch):
        env["COMPOSE_FILE"] += f":{override}"
        run(env, *COMPOSE, "config", "--quiet")
    if numbered_purchase:
        oidc["ERP4US_AUTOMATION_NUMBERED_PURCHASE"] = "1"
    ui = prepare_workspace(work, oidc, numbered_purchase)

    try:
        run(automation, *COMPOSE, "build", *LEGACY_APIS, "procurement", "delivery-init", timeout=1800)
        run(legacy, *COMPOSE, "up", "--no-build", "-d", *LEGACY_APIS, "procurement", "sales-relay",
            "inventory-worker", "inventory-plan-relay", "procurement-worker", timeout=180)
        for seed in ("manufacturing-seed", "master-data-seed", "master-data-catalog-seed", "inventory-seed"):
            run(legacy, *COMPOSE, "run", "--rm", "-T", seed, timeout=120)
        run(legacy, "python3", "tests/integration/novamotion_scenario.py", timeout=240)

        # Stage the original catalog and saved quotes using the upstream seed
        # issuer. Retain the legacy order, stock, volumes and worker state.
        run(automation, *COMPOSE, "up", "--no-build", "--wait", "--wait-timeout", "45", "nats",
            timeout=90)
        run(automation, *COMPOSE, "up", "--no-build", "--no-deps", "-d", "procurement")
        run(automation, *COMPOSE, "run", "--rm", "-T", "--no-deps", "-e",
            "ERP4US_NOVAMOTION_PROFILE=v2", "master-data-catalog-seed", timeout=120)
        run(automation, "python3", "tests/integration/novamotion_supplier_quotes.py", "--seed", timeout=180)

        run(oidc, *COMPOSE, "up", "--no-build", "-d", "preview-identity", timeout=180)
        run(oidc, "python3", "scripts/preview-identity.py", "configure", timeout=120)
        # Inventory starts in legacy scope; the Backend fixture switches it
        # and its worker to Automation at the existing checkpoints.
        legacy_oidc = legacy | {"ERP4US_IDENTITY_DIR": str(identity)}
        run(legacy_oidc, *COMPOSE, "up", "--no-build", "--no-deps", "--force-recreate", "-d",
            *LEGACY_APIS, timeout=120)
        if warehouse_history:
            run(legacy_oidc, *COMPOSE, "run", "--rm", "-T", "--no-deps",
                "inventory", "provision-warehouse", timeout=60)
        run(oidc, *COMPOSE, "up", "--no-build", "--no-deps", "--force-recreate", "-d",
            "procurement", timeout=120)
        run(oidc, "python3", "-B", adapter, "rehearse", str(identity), str(ui), str(evidence), *history_flag, timeout=960)

        # Switch the loopback client and its two read APIs only after the
        # pinned owner fixture has finished, preserving the saved Sales state.
        run(dispatch, *COMPOSE, "up", "--no-build", "-d", "preview-identity", timeout=180)
        run(dispatch, "python3", "scripts/preview-identity.py", "configure-execution",
            str(dispatch_identity), timeout=120)
        run(dispatch, *COMPOSE, "up", "--no-build", "--no-deps", "--force-recreate", "-d",
            "master-data", "sales", timeout=120)
        run(dispatch, "python3", "-B", adapter, "review-dispatch", str(ui), timeout=240)
    finally:
        try:
            # Each model references only its own Keycloak volume after the mount override.
            run(dispatch, *COMPOSE, "down", "--volumes", "--remove-orphans", timeout=180)
            run(oidc, *COMPOSE, "down", "--volumes", "--remove-orphans", timeout=180)
            remaining = subprocess.check_output(
                ["docker", "volume", "ls", "--quiet", "--filter",
                 f"label=com.docker.compose.project={oidc['COMPOSE_PROJECT_NAME']}"],
                env=oidc, text=True, timeout=30,
            ).split()
            if remaining:
                raise RuntimeError(
                    f"Disposable Automation project volumes were not removed: {', '.join(remaining)}"
                )
        finally:
            # Remove only images built and named for the checked-empty project.
            images = subprocess.check_output(
                ["docker", "image", "ls", "--filter", f"reference={oidc['COMPOSE_PROJECT_NAME']}-*",
                 "--format", "{{.Repository}}:{{.Tag}}"], env=oidc, text=True, timeout=30,
            ).splitlines()
            if images:
                run(oidc, "docker", "image", "rm", *images, timeout=60)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check-config", action="store_true",
                      help="validate the pinned Compose models without starting services")
    mode.add_argument("--qualified-identity", action="store_true",
                      help="run the live rehearsal with the qualified Keycloak digest")
    parser.add_argument("--warehouse-history", action="store_true",
                        help="exercise warehouse adoption, journal and transfers after scoped execution")
    parser.add_argument("--numbered-purchase", action="store_true",
                        help="trace the numbered purchase and both receipt lots into the recovered stock journal")
    args = parser.parse_args()
    if args.numbered_purchase and not args.warehouse_history:
        parser.error("--numbered-purchase requires --warehouse-history")
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    with TemporaryDirectory(prefix="erp4us-automation-receiving-") as directory:
        work = Path(directory)
        revision = WAREHOUSE_BACKEND if args.warehouse_history else BACKEND
        if args.numbered_purchase:
            revision = SOURCE_WORKSPACE_BACKEND
        rehearse(work, checkout(work, "erp4us", revision), args.check_config,
                 args.warehouse_history, args.numbered_purchase)


if __name__ == "__main__":
    main()
