"""Inputs for the isolated NovaMotion company catalog rehearsal."""

import json
import os
import runpy
import subprocess
from pathlib import Path
from time import monotonic
from uuid import UUID, uuid5


HERE = Path(__file__).resolve().parent
MANIFEST = Path("services/master-data/src/novamotion-companies-v2.json")
# Exact main CI: Backend 48431454105; UI 48439597914 and 48439597962.
BACKEND = "9b29b9c91b46829f8bb5290bfe1bcfa93af58235"
UI = "c133415bd78e27c0b8ff948d1a72387585e32871"
WORKSPACE_HTTPS_PORT = 14201
WORKSPACE_ORIGIN = f"https://workspace.novamotion.localhost:{WORKSPACE_HTTPS_PORT}"
LOGIN_ORIGIN = "https://login.novamotion.localhost:9443"
HTTPS_ISSUER = LOGIN_ORIGIN + "/realms/erp4us-preview"
DEFAULT_ARTICLES = 120
MAX_ARTICLES = 10_000
CUSTOMERS = 500
SUPPLIERS = 250
DEVELOPMENT_PROFILES = {
    # Total Articles, customers, suppliers across the six owner organizations.
    "quick": (48, 24, 24),
    "rich": (10_000, 300, 150),
}
HISTORY_PROFILES = {
    # Confirmed Sales orders (Automation only), authored BOMs per goods company.
    "quick": (2, 1),
    "rich": (1000, 100),
}
SOURCE_HISTORY_PROFILES = HISTORY_PROFILES | {
    # Keep the direct reference order and convert two separate Sales quotations.
    "quick": (3, 1),
}
QUOTES_PER_COMPANY = 4
REFERENCE_COMPANY = "NM2-AUT"
MANUAL_DRAFT_COMPANY = "NM2-TRD"
# Scoped owner fixtures at the source Workspace Backend pin.
LEGACY_ORGANIZATION = "3e793fb5-75a7-45f6-8f66-45a58fcec674"
LEGACY_WAREHOUSE = "49e7372b-0b8d-4363-b610-99ce38348825"
AUTOMATION_WAREHOUSE = "a295097f-937a-4fcb-99c8-6bf86ca3ad98"
LOCATED_OPERATE = [
    "inventory.warehouse.read", "inventory.reservation.read",
    "inventory.warehouse.write", "inventory.warehouse-stock.read",
    "inventory.warehouse-stock.reserve", "inventory.warehouse-stock.settle",
    "inventory.warehouse-stock.journal.read",
]
BOM_PERMISSIONS = [
    "manufacturing.bom-revision.create",
    "manufacturing.plan.read",
]
SALES_PERMISSIONS = [
    "sales.order.draft.create",
    "sales.order.read",
    "sales.order.confirm",
]
REFERENCE_PERMISSIONS = BOM_PERMISSIONS + SALES_PERMISSIONS
QUOTATION_READ = "sales.quotation.read"
QUOTATION_WRITE = [
    "sales.quotation.draft.write", "sales.quotation.issue",
    "sales.quotation.record-decision", "sales.quotation.convert",
]
PERMISSIONS = [
    "master-data.article.read",
    "master-data.article-unit-roles.read",
    "master-data.partner.read",
    "master-data.unit.read",
]


def article_count(value):
    total = int(value)
    if not 6 <= total <= MAX_ARTICLES:
        raise ValueError(f"expected a total between 6 and {MAX_ARTICLES}")
    return total


def seed_command(compose, total, customers=CUSTOMERS, suppliers=SUPPLIERS):
    return [*compose, "run", "--rm", "-T", "--no-deps",
            "-e", "ERP4US_NOVAMOTION_PROFILE=v2",
            "-e", f"ERP4US_NOVAMOTION_ARTICLES={total}",
            "-e", f"ERP4US_NOVAMOTION_CUSTOMERS={customers}",
            "-e", f"ERP4US_NOVAMOTION_SUPPLIERS={suppliers}",
            "master-data-catalog-seed"]


def apply_development_catalog(backend):
    """Replace only family descriptions in the disposable pinned checkout."""
    manifest = backend / MANIFEST
    data = json.loads(manifest.read_text(encoding="utf-8"))
    families = json.loads((HERE / "novamotion-development-families.json").read_text(encoding="utf-8"))
    if set(families) != {company["prefix"] for company in data["companies"]}:
        raise ValueError("Development families must cover exactly the pinned v2 companies")
    for company in data["companies"]:
        names = families[company["prefix"]]
        if (not isinstance(names, list) or len(names) != len(company["families"])
                or any(not isinstance(name, str) or not name.strip() for name in names)
                or len(set(names)) != len(names)):
            raise ValueError(f"{company['prefix']}: expected four distinct Article families")
        company["families"] = names
    manifest.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def seed_supplier_quotes(backend, manifest, env, per_company):
    # Keep the owner fixture's write grants in the synthetic issuer phase.
    # Verify the same exact keys and owner receipts after a same-store replay.
    command = ["python3", "tests/integration/novamotion_supplier_quotes.py",
               "--per-company", str(per_company)]
    options = dict(cwd=backend, env=env, text=True, timeout=180)
    subprocess.run([*command, "--empty"], check=True, **options)
    started = monotonic()
    initial = json.loads(subprocess.check_output([*command, "--seed"], **options))
    print(f"NovaMotion v2 quote sample seed and verification: {monotonic() - started:.2f}s",
          flush=True)
    repeated = json.loads(subprocess.check_output([*command, "--seed"], **options))
    if repeated != initial:
        raise RuntimeError("NovaMotion v2 quote or supplier binding receipts changed on replay")
    companies = json.loads(manifest.read_text(encoding="utf-8"))["companies"]
    goods = [company for company in companies if company["catalog"] == "goods"]
    expected = len(goods) * per_company
    if (len(goods) != 5 or initial["quote_drafts"] != expected
            or initial["supplier_mappings"] != expected
            or [row["organization"] for row in initial["companies"]]
            != [company["organization"] for company in goods]
            or any(row["quote_drafts"] != per_company or row["supplier_mappings"] != per_company
                   for row in initial["companies"])):
        raise RuntimeError("Unexpected NovaMotion v2 supplier quote sample counts")
    print(f"NovaMotion v2 supplier quote replay verified: {json.dumps(initial)}", flush=True)
    # The owner driver derives the first draft ID from this stable reference
    # in the company's UUID namespace. Carry just that read key into OIDC.
    return {
        company["organization"]: str(uuid5(UUID(company["organization"]), f"{company['prefix']}-Q-00001"))
        for company in goods
    }


def seed_bom_explorer(backend, env):
    """Run the pinned owner's design fixture against the existing source stores."""
    subprocess.run(
        ["python3", "-B", "-c", """
import os
import sys
sys.path.insert(0, "tests/integration")
from bom_structure import Client, machine_structures

machine_structures(
    Client(int(os.environ["ERP4US_MANUFACTURING_PORT"])),
    Client(int(os.environ["ERP4US_PORT"])),
)
"""],
        cwd=backend, env=env, check=True, timeout=120,
    )


def prepare_https_identity(backend, identity):
    # As in the upstream HTTPS fixture, supply exact origins at generation time.
    prepare = runpy.run_path(str(backend / "scripts/preview-identity.py"))["prepare"]
    prepare.__globals__.update(ORIGIN=WORKSPACE_ORIGIN, ISSUER=HTTPS_ISSUER)
    previous_umask = os.umask(0o077)
    try:
        prepare(identity)
        # Both endpoints bind only to loopback and use this disposable certificate.
        provider = identity / "provider"
        subprocess.run(
            ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
             "-subj", "/CN=login.novamotion.localhost",
             "-addext", "subjectAltName=DNS:login.novamotion.localhost,DNS:workspace.novamotion.localhost",
             "-out", str(provider / "localhost.crt"), "-keyout", str(provider / "localhost.key")],
            check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15,
        )
        (provider / "localhost.crt").chmod(0o644)
        (provider / "localhost.key").chmod(0o644)  # Keycloak reads through its fixture bind mount.
    finally:
        os.umask(previous_umask)


def prepare_memberships(backend, identity, issuer, company_reference=False, manual_draft=False,
                        company_history=False, source_workspace=False):
    manifest_path = backend / MANIFEST
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    policy_path = identity / "identity-policy.json"
    policy = json.loads(policy_path.read_text(encoding="utf-8"))
    if policy["issuer"] != issuer:
        raise RuntimeError("Company catalogs require the disposable Preview issuer")

    # Bind only the existing Keycloak production subject, by its unique
    # pinned Preview grant. Command grants are restricted to their proof scope.
    [production] = [
        entry for entry in policy["principals"].values()
        if any("master-data.article.register" in grant["permissions"] for grant in entry["grants"])
    ]
    companies = manifest["companies"]
    if len(companies) != 6 or len({company["organization"] for company in companies}) != 6:
        raise RuntimeError("The pinned catalog must contain six distinct organizations")
    production["grants"] = [
        {
            "tenant_id": manifest["tenant"],
            "organization_id": company["organization"],
            "permissions": PERMISSIONS + (
                ["procurement.supplier-quote-draft.read"] if company["catalog"] == "goods" else []
            ) + (
                ["procurement.manual-draft.read", "procurement.manual-draft.write"]
                if manual_draft and company["prefix"] == MANUAL_DRAFT_COMPANY else []
            ) + (
                REFERENCE_PERMISSIONS
                if company_reference and company["prefix"] == REFERENCE_COMPANY else []
            ) + (
                ["procurement.manual-draft.read", "procurement.manual-draft.write"]
                if company_history and company["prefix"] == REFERENCE_COMPANY else []
            ) + (
                ["master-data.article.rename", "inventory.material-plan.read", "inventory.material-plan.create",
                 "procurement.purchase-order.read", *LOCATED_OPERATE,
                 QUOTATION_READ, *QUOTATION_WRITE]
                if source_workspace and company["prefix"] == REFERENCE_COMPANY else []
            ) + (
                ["inventory.reservation.read", QUOTATION_READ]
                if source_workspace and company["prefix"] == "NM2-TIM" else []
            ) + (
                BOM_PERMISSIONS + ["sales.order.read", "procurement.manual-draft.read"]
                if company_history and company["catalog"] == "goods"
                and company["prefix"] != REFERENCE_COMPANY else []
            ),
        }
        for company in companies
    ]
    if source_workspace:
        production["grants"].append({
            "tenant_id": manifest["tenant"],
            "organization_id": LEGACY_ORGANIZATION,
            "permissions": PERMISSIONS + SALES_PERMISSIONS + LOCATED_OPERATE + [
                "manufacturing.plan.read", "inventory.warehouse-stock.place",
            ],
        })
        auditor = runpy.run_path(str(backend / "scripts/preview-identity.py"))["USERS"]["auditor"]
        policy["principals"][auditor]["grants"].append({
            "tenant_id": manifest["tenant"],
            "organization_id": LEGACY_ORGANIZATION,
            "permissions": ["master-data.article.read"],
        })
    policy_path.write_text(json.dumps(policy), encoding="utf-8")
    return manifest_path
