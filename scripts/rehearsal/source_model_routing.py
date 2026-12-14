"""Editable mock routing phase for the quick NovaMotion source Workspace."""

import secrets
import shutil
import subprocess

from novamotion_v2 import HERE
from workspace_assistant import wait_registry
from workspace_model_fixture import LEDGER, prepare_registry, write_json


BACKEND = "2f374404ce21b405cd0099e9145c2f76b3d0694e"
UI = "58acde2884bb214c53b1c18dc54457132759931f"
STORE_OVERLAY = HERE / "compose.workspace-model-store.yaml"
GRANTS = {
    "production": ["registry.workspace-model.admin", "registry.workspace-model.policy.write"],
    "auditor": ["registry.workspace-model.admin"],
}


def prepare(work, backend, ui, scope, operator, backend_revision, ui_revision):
    tenant, organization = scope["tenant"], scope["organization"]
    write_json(work / "routing-scope.json", scope)
    prepare_registry(work, publisher="synthetic:workspace-model-routing", tenant=tenant,
                     organization=organization, operator=operator, model={
        "scope": {"tenant": tenant, "organization": organization},
        "editable_assistant": True, "assistant": {}, "egress": "loopback_no_upstream",
        "calls_per_minute": 12,
        "profiles": {
            profile: {
                "capability": "text",
                "openai": {"endpoint": "127.0.0.1:8081", "model": profile, "max_input_tokens": 1024},
                "json_mode": True, "cost": "free", "loopback_mock": True,
            }
            for profile in ("local-assistant", "local-reasoning")
        },
        "budget": {"monthly_limit_micro_eur": 20_000_000, "ledger_file": LEDGER, "public_demo": True},
    })
    for name in ("workspace-assistant-nginx.conf", "workspace-assistant-peer.mjs", "source-model-policy-nginx.conf"):
        shutil.copyfile(HERE / name, work / name)
        (work / name).chmod(0o644)
    return {
        "ASSISTANT_WORK": str(work), "ASSISTANT_UI_SOURCE": str(ui), "ASSISTANT_BACKEND_SOURCE": str(backend),
        "ASSISTANT_BACKEND_REVISION": backend_revision, "ASSISTANT_UI_REVISION": ui_revision,
        "ASSISTANT_HTTPS_CONFIG": str(work / "workspace-assistant-nginx.conf"),
        "ASSISTANT_PEER_SCRIPT": str(work / "workspace-assistant-peer.mjs"),
        "ASSISTANT_MONGO_PASSWORD": secrets.token_hex(24),
    }


def prepare_browser(ui):
    shutil.copyfile(HERE / "source-model-routing.ts", ui / "tests/platform-source-model-routing.spec.ts")
    shutil.copyfile(HERE / "workspace-assistant.playwright.ts", ui / "playwright.workspace-assistant.ts")


def browser(work, ui, env, artifacts, spki, phase):
    subprocess.run(
        ["npm", "run", "test:e2e", "--", "--config", "playwright.workspace-assistant.ts",
         "--grep", phase, "tests/platform-source-model-routing.spec.ts"],
        cwd=ui, env=env | {
            "ASSISTANT_TLS_SPKI": spki,
            "MODEL_ROUTING_SCOPE": str(work / "routing-scope.json"),
            "MODEL_ROUTING_RECEIPT": str(work / "routing-readback.json"),
            "MODEL_ROUTING_ARTIFACTS": str(artifacts),
        }, check=True, timeout=180,
    )


def recreate(identity, compose, env, backend, run, capture, *, before_recreate=None):
    container = capture("ps", "-q", "registry")
    ledger = capture("exec", "-T", "registry", "sha256sum", LEDGER)
    if before_recreate:
        before_recreate()
    run("up", "-d", "--no-build", "--no-deps", "--force-recreate", "registry")
    wait_registry(identity, compose, env, cwd=backend)
    if not container.strip() or container == capture("ps", "-q", "registry"):
        raise RuntimeError("Registry container was not recreated")
    if ledger != capture("exec", "-T", "registry", "sha256sum", LEDGER):
        raise RuntimeError("Registry recreation changed the model ledger")
