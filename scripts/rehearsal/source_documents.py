"""Private Documents phase for the quick NovaMotion source Workspace."""

import secrets
import shutil
import subprocess
import sys
from time import monotonic, sleep

from article_pim import garage_setup
from novamotion_v2 import HERE
from workspace_model_fixture import write_json


BACKEND = "fd469c7bcea20c73bd3a9ba13e7d77727e682234"
UI = "bb333663d0e280d786908181f21d963aaac91754"
STORE_OVERLAY = HERE / "compose.source-documents-store.yaml"
BUCKET = "article-documents"
COMMERCIAL_READ = [
    "master-data.partner.read", "sales.quotation.read", "sales.order.read",
    "procurement.supplier-quote-draft.read", "procurement.purchase-order.read", "manufacturing.stock-run.read",
]
GRANTS = {
    "production": [
        "documents.document.read", "documents.version.read", "documents.upload", *COMMERCIAL_READ,
        "master-data.article.rename", "master-data.partner.details.write", "sales.quotation.draft.write",
        "sales.order.draft.create", "procurement.supplier-quote-draft.write", "procurement.purchase-order.issue",
        "manufacturing.stock-run.complete", "procurement.purchase-order.confirmation.write",
    ],
    "auditor": ["documents.document.read", "documents.version.read", *COMMERCIAL_READ],
}
ENTITY_OWNERS = {
    "article": ("master-data", 8080, "/v1/articles/{id}"),
    "partner": ("master-data", 8080, "/v1/partners/{id}"),
    "sales-quotation": ("sales", 8092, "/v1/sales/quotations/{id}"),
    "sales-order": ("sales", 8092, "/v1/sales/orders/{id}"),
    "supplier-quotation": ("procurement", 8094, "/v1/procurement/supplier-quote-drafts/{id}/policy-versioned"),
    "configured-supplier-quotation": (
        "procurement", 8094, "/v1/procurement/supplier-quote-drafts/{id}/configured-units",
    ),
    "purchase-order": ("procurement", 8094, "/v1/procurement/purchase-orders/{id}"),
    "stock-run-completion": ("manufacturing", 8090, "/v1/manufacturing/stock-runs/{id}/completion"),
}


def prepare(work, backend, ui, scope, *, ui_revision):
    from fixture_s3 import CONFIG, IMAGE, REGION
    from identity_fixture import OTHER_TENANT

    write_json(work / "documents-scope.json", scope | {"otherTenant": OTHER_TENANT})
    write_json(work / "entity-owners.json", {
        kind: {
            "host": host, "port": port, "path": path,
            "attach_path": path.removesuffix("/policy-versioned") + "/document-attach-check",
        }
        for kind, (host, port, path) in ENTITY_OWNERS.items()
    })
    garage = work / "garage.toml"
    garage.write_text(CONFIG.format(rpc=secrets.token_hex(32), region=REGION))
    garage.chmod(0o444)  # Only the disposable Garage service mounts this file.
    budget = work / "documents-budget-policy.json"
    shutil.copyfile(backend / "contracts/examples/procurement/budget-policy-v1.json", budget)
    budget.chmod(0o444)  # The non-root owner must be able to read the public fixture even with umask 077.
    return {
        "DOCUMENTS_WORK": str(work), "DOCUMENTS_UI_SOURCE": str(ui),
        "DOCUMENTS_BACKEND_REVISION": BACKEND, "DOCUMENTS_UI_REVISION": ui_revision,
        "ERP4US_PROCUREMENT_BUDGET_POLICY_FILE": str(budget),
        "DOCUMENTS_INIT_SCRIPT": str(HERE / "init-source-documents-db.sh"),
        "DOCUMENTS_HTTPS_CONFIG": str(HERE / "source-documents-nginx.conf"),
        "DOCUMENTS_ROUTES_CONFIG": str(HERE / "source-documents-routes-nginx.conf"),
        "DOCUMENTS_GARAGE_IMAGE": IMAGE, "DOCUMENTS_STORAGE_KEY_ID": "GK" + secrets.token_hex(12),
        "DOCUMENTS_FIXTURE_MONGO_PASSWORD": secrets.token_hex(32),
    }


def check_networks(model):
    services = model["services"]
    attachments = {name for name, service in services.items()
                   if "document-objects" in service.get("networks", {})}
    if (attachments != {"documents", "document-objects"}
            or set(services["document-objects"]["networks"]) != {"document-objects"}
            or not model["networks"]["document-objects"].get("internal")
            or any(set(services[name]["networks"]) != {"default"}
                   for name in ("mongo", "procurement", "sales", "master-data", "manufacturing"))
            or services["procurement"]["environment"].get("ERP4US_PROCUREMENT_DOCUMENTS_AUTHORITY") != "documents:8100"):
        raise RuntimeError("Documents requires private owner and object networks and an internal Procurement authority")


def seed_purchase(work, backend, compose, env):
    subprocess.run(
        [sys.executable, "-B", str(HERE / "source_documents_purchase.py"), str(work), *compose],
        cwd=backend, env=env, check=True, timeout=90,
    )


def prepare_browser(ui):
    shutil.copyfile(HERE / "source-documents.ts", ui / "tests/platform-source-documents.spec.ts")
    shutil.copyfile(HERE / "source-documents-mail.ts", ui / "tests/platform-source-documents-mail.spec.ts")
    shutil.copyfile(HERE / "source-documents.playwright.ts", ui / "playwright.source-documents.ts")


def start_store(work, compose, env, backend, run):
    from fixture_s3 import REGION

    key = secrets.token_hex(32)
    secret_file = work / "s3-key"
    secret_file.write_text(key + "\n")
    # The temporary parent is private; only the non-root owner mounts the file.
    secret_file.chmod(0o444)

    run("up", "-d", "--no-build", "document-objects")
    garage_setup(compose, env, env["DOCUMENTS_STORAGE_KEY_ID"], key, REGION,
                 service="document-objects", bucket=BUCKET, key_name="erp4us-documents", cwd=backend)


def wait_ready(compose, env, backend):
    deadline = monotonic() + 90
    while monotonic() < deadline:
        probe = subprocess.run(
            [*compose, "exec", "-T", "workspace-https", "curl", "--noproxy", "*",
             "--max-time", "3", "-fsS", "-o", "/dev/null", "--write-out", "%{http_code}",
             "http://documents:8100/health/ready"],
            cwd=backend, env=env, capture_output=True, timeout=10,
        )
        if probe.returncode == 0 and probe.stdout == b"204":
            return
        sleep(1)
    raise RuntimeError("Documents did not become ready with private Mongo and Garage")


def browser(work, ui, env, artifacts, spki, phase):
    artifacts = artifacts / ("supplier-mail" if phase.startswith("@mail") else "article-documents")
    artifacts.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["npm", "run", "test:e2e", "--", "--config", "playwright.source-documents.ts", "--grep", phase],
        cwd=ui, env=env | {
            "DOCUMENTS_TLS_SPKI": spki,
            "DOCUMENTS_SCOPE": str(work / "documents-scope.json"),
            "DOCUMENTS_BOOKMARK": str(work / "documents-bookmark"),
            "DOCUMENTS_PURCHASE": str(work / "documents-purchase.json"),
            "DOCUMENTS_ARTIFACTS": str(artifacts),
        }, check=True, timeout=180,
    )
