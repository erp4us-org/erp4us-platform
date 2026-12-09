"""Inputs for the isolated NovaMotion company catalog rehearsal."""

import json


BACKEND = "bc2ac1b3de7bfdf72723c217b0b48067428696ed"
UI = "76b6b8b25530edd8262d595d8adb797b4ecbaf4c"
DEFAULT_ARTICLES = 120
MAX_ARTICLES = 10_000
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
            "master-data-catalog-seed"]


def prepare_memberships(backend, identity, issuer):
    manifest_path = backend / "services/master-data/src/novamotion-companies-v2.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    policy_path = identity / "identity-policy.json"
    policy = json.loads(policy_path.read_text(encoding="utf-8"))
    if policy["issuer"] != issuer:
        raise RuntimeError("Company catalogs require the disposable Preview issuer")

    # Bind only the existing Keycloak production subject, by its unique
    # pinned Preview grant. Replace execution grants with catalog-only reads.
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
            "permissions": PERMISSIONS,
        }
        for company in companies
    ]
    policy_path.write_text(json.dumps(policy), encoding="utf-8")
    return manifest_path
