"""Restricted Alpha.3 topology and scope shared by the planner and runner."""

import copy
import hashlib
import json
from pathlib import Path
import re

from alpha_domain import AUDIENCE, CLIENT, SCOPED_DEMO_REALM, configure_model, origins
from alpha_product import PRODUCT_ROLES, STORE_ROLES

ALPHA = Path(__file__).resolve().parents[1] / "infrastructure/alpha"
PRINCIPAL = "contracts/examples/identity/alpha3-scoped-demo-principal.json"
RC1 = "0.1.0-alpha.3-rc.1"
RC2 = "0.1.0-alpha.3-rc.2"
FROZEN_INTAKE = ALPHA / "alpha3-intake-169.json"
CORRECTED_INTAKE = ALPHA / "alpha3-intake-195.json"
CORRECTED_PRINCIPAL = "multi-company-demo-principal.json"
QUALIFIED_PIN = "qualified-keycloak-pin.json"
SCOPE = "scoped-reads-read-only-admin-sales-draft"
BOM_AUTHOR = "60ce9553-ef7c-4c96-b7e8-5499755409fc"
TENANT = "ddcae139-c1e8-47d2-8b48-349cb6f30ce5"
ORGANIZATION = "feb9ba8d-4caa-458d-9f07-fa3aa38e2ea1"
CATALOG = "demo-catalog-seed"
PRICE = "demo-priced-product-seed"
BOM = {"sku": "NM2-AUT-00002", "revision": "A",
       "components": [{"sku": "NM2-AUT-00001", "pieces": 2}]}
SEED = {
    "order": [CATALOG, "operator-authored-bom", PRICE],
    "counts": {"articles": 120, "customers": 24, "suppliers": 24},
    "bom": BOM, "sales_unit_price_eur": "1290.00",
    "source_sha256": {
        "services/master-data/src/novamotion-companies-v2.json":
            "4ecf77cf9ac74d04b5255eb7d0a087fdb0f2c8753586cf3f3f8be3fadf84a271",
        "services/manufacturing/src/priced_product_seed.rs":
            "81437eca0a32fc6c9e9ff2aa0ac6d518c67af0d1d522743c467b5d16a034aea3",
    },
}


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def pinned_document(name, pin):
    data = (ALPHA / name).read_bytes()
    if sha256(data) != pin:
        raise ValueError("Alpha.3 frozen input hash mismatch")
    return json.loads(data)


def frozen_inputs(version=RC1):
    intake = json.loads(FROZEN_INTAKE.read_bytes())
    if version == RC2:
        corrected = json.loads(CORRECTED_INTAKE.read_bytes())
        intake["platform_version"] = corrected["platform_version"]
        intake["published"]["preview-identity"] = corrected["preview_identity"]
        intake["identity"].update(demo_principal_sha256=corrected["demo_principal_sha256"],
                                  qualification=corrected["identity_qualification"])
    if intake["platform_version"] != version:
        raise ValueError("unknown Alpha.3 candidate revision")
    store_review = pinned_document("restricted-development-alpha.json",
                                   intake["rehearsal_store_review_sha256"])
    stores = store_review["stores"]
    packages = {"workspace-ui": "workspace-ui", "preview-identity": "preview-keycloak"}
    components = {
        role: {"image": f"ghcr.io/erp4us-org/{packages.get(role, 'erp4us-runtime-' + role)}@{pin['manifest']}",
               "config_digest": pin["config"]}
        for role, pin in intake["published"].items()
    }
    if components.keys() != PRODUCT_ROLES - STORE_ROLES or stores.keys() != STORE_ROLES:
        raise ValueError("Alpha.3 frozen image roles")
    components.update({role: {key: store[key] for key in ("image", "config_digest")}
                       for role, store in stores.items()})
    return intake, store_review, components


def corrected_principal(intake):
    data = (ALPHA / CORRECTED_PRINCIPAL).read_bytes()
    if sha256(data) != intake["identity"]["demo_principal_sha256"]:
        raise ValueError("Alpha.3 Demo principal hash mismatch")
    return data


def compose_model(intake, domain, port):
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError("invalid IPv4 loopback port")
    model = pinned_document("restricted-compose.json", intake["base_compose_sha256"])
    configure_model(model, domain, port=port)
    services = model["services"]
    complete = {"condition": "service_completed_successfully"}
    catalog = copy.deepcopy(services["master-data-seed"])
    catalog["command"] = ["seed-preview-catalog-v1"]
    catalog["environment"].update(ERP4US_DISPOSABLE_CATALOG_SEED="1", ERP4US_NOVAMOTION_PROFILE="v2",
                                  **{f"ERP4US_NOVAMOTION_{entity.upper()}": str(count)
                                     for entity, count in SEED["counts"].items()})
    catalog["depends_on"]["master-data-seed"] = complete
    services[CATALOG] = catalog
    services["master-data"]["depends_on"][CATALOG] = complete
    services["manufacturing"]["depends_on"]["manufacturing-seed"] = complete
    price = copy.deepcopy(services["manufacturing-seed"])
    price["command"] = ["seed-preview-automation-product"]
    price["environment"].update(ERP4US_SEED_TENANT=TENANT, ERP4US_SEED_ORGANIZATION=ORGANIZATION)
    price["depends_on"][CATALOG] = complete
    services[PRICE] = price
    services["workspace-ui"]["depends_on"][PRICE] = complete
    # Keep optional receipt projection, execution profiles, Registry and AI out.
    # The pinned base contains no switches for any of these capabilities.
    return model


def identity_binding(intake, domain):
    workspace, identity = origins(domain)
    return {
        "realm": SCOPED_DEMO_REALM,
        "public_config": {"workspaceOrigin": workspace,
                          "issuer": f"{identity}/realms/{SCOPED_DEMO_REALM}", "clientId": CLIENT},
        "audience": AUDIENCE,
        "demo_principal_sha256": intake["identity"]["demo_principal_sha256"],
        "bom_author": {"actor_id": BOM_AUTHOR, "grants": [{
            "tenant_id": TENANT, "organization_id": ORGANIZATION,
            "permissions": ["manufacturing.bom-revision.create", "manufacturing.plan.read",
                            "master-data.article.read"],
        }]},
    }


def validate_decision(decision, store_review):
    if not isinstance(decision, dict) or decision.keys() != {
            "scope", "decision", "origins", "edge_port", "expires_at", "stop_owner",
            "private_access", "store_reachability", "candidate_sha256", "created_at"}:
        raise ValueError("missing or unexpected candidate review fields")
    origins(decision["origins"])
    if (decision["scope"] != SCOPE or type(decision["edge_port"]) is not int
            or not 1 <= decision["edge_port"] <= 65535
            or decision["decision"] not in ("review-only", "approved-private")
            or not all(isinstance(decision[key], str) and decision[key].strip()
                       for key in ("stop_owner", "private_access"))
            or not isinstance(decision["store_reachability"], dict)
            or decision["store_reachability"].keys() != STORE_ROLES):
        raise ValueError("invalid scope, IPv4 bind or private access decision")
    for role, risk in decision["store_reachability"].items():
        if (not isinstance(risk, dict) or risk.keys() != {"scan_sha256", "disposition", "reachability"}
                or risk["scan_sha256"] != store_review["stores"][role]["scan_sha256"]
                or risk["disposition"] != "accept-restricted-reachability"
                or not isinstance(risk["reachability"], str) or not risk["reachability"].strip()):
            raise ValueError("missing candidate store reachability disposition")
    if (not all(isinstance(decision[key], str)
                and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", decision[key])
                for key in ("created_at", "expires_at"))
            or any(decision["expires_at"] > store["expires_at"]
                   for store in store_review["stores"].values())):
        raise ValueError("candidate expiry exceeds the reviewed store evidence")
