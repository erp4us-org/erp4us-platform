"""Inputs for the isolated NovaMotion company catalog rehearsal."""

import json
import subprocess
from time import monotonic
from uuid import UUID, uuid5


# Exact main CI: Backend 48409812084; UI 48420589496 and 48420589651.
BACKEND = "6aa1fdfe4fdb1cd5608896b4fd23eef504223178"
UI = "963a155f5c9ea0eaeddd3d4a728c614fa3de15c9"
WORKSPACE_ORIGIN = "https://127.0.0.1:4200"
DEFAULT_ARTICLES = 120
MAX_ARTICLES = 10_000
CUSTOMERS = 500
SUPPLIERS = 250
QUOTES_PER_COMPANY = 4
REFERENCE_COMPANY = "NM2-AUT"
MANUAL_DRAFT_COMPANY = "NM2-TRD"
REFERENCE_PERMISSIONS = [
    "manufacturing.bom-revision.create",
    "manufacturing.plan.read",
    "sales.order.draft.create",
    "sales.order.read",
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


def seed_command(compose, total):
    return [*compose, "run", "--rm", "-T", "--no-deps",
            "-e", "ERP4US_NOVAMOTION_PROFILE=v2",
            "-e", f"ERP4US_NOVAMOTION_ARTICLES={total}",
            "-e", f"ERP4US_NOVAMOTION_CUSTOMERS={CUSTOMERS}",
            "-e", f"ERP4US_NOVAMOTION_SUPPLIERS={SUPPLIERS}",
            "master-data-catalog-seed"]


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


def prepare_memberships(backend, identity, issuer, company_reference=False):
    manifest_path = backend / "services/master-data/src/novamotion-companies-v2.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    policy_path = identity / "identity-policy.json"
    policy = json.loads(policy_path.read_text(encoding="utf-8"))
    if policy["issuer"] != issuer:
        raise RuntimeError("Company catalogs require the disposable Preview issuer")

    # Bind only the existing Keycloak production subject, by its unique
    # pinned Preview grant. Add reference command grants only in Automation.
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
                if company["prefix"] == MANUAL_DRAFT_COMPANY else []
            ) + (
                REFERENCE_PERMISSIONS
                if company_reference and company["prefix"] == REFERENCE_COMPANY else []
            ),
        }
        for company in companies
    ]
    policy_path.write_text(json.dumps(policy), encoding="utf-8")
    return manifest_path
