"""Seed the joined mail fixture before switching the stores to Keycloak."""

import json
import os
from pathlib import Path
import sys
from uuid import UUID, uuid5


def seed(work, compose):
    # This runs against the pinned Backend's disposable issuer and stores.
    sys.path.insert(0, str(Path.cwd() / "tests/integration"))
    from article_pim import Client
    from identity_fixture import ACTOR, ORGANIZATION, TENANT
    from smoke import mongo_eval

    def key(name):
        return str(uuid5(UUID(ORGANIZATION), "novamotion-supplier-mail:" + name))

    scope = (TENANT, ORGANIZATION)
    master_data = Client(int(os.environ["ERP4US_PORT"]))
    procurement = Client(int(os.environ["ERP4US_PROCUREMENT_PORT"]))
    writer = "synthetic-writer"
    partners = master_data.ok(200, "GET", "/v1/partners?role=supplier", subject=writer, scope=scope)
    [supplier] = [row for row in partners["items"] if row["code"] == "SUP-VECTORDRIVE"]
    plan = key("plan")
    material = {"sku": "MOTOR", "revision": None}
    requested_date = "2027-03-12"
    # As in the Backend owner test, preload only the inbound material-plan
    # draft. The quick source lane does not run its material-plan relay.
    # Terms, approval, numbering and the issued order are real owner writes.
    draft = {
        "_id": {"tenantId": TENANT, "organizationId": ORGANIZATION, "planId": plan},
        "proposalId": key("proposal"), "status": "draft", "schemaVersion": 1,
        "plan": {
            "planId": plan, "orderId": key("input-order"), "lineId": key("input-line"),
            "bom": {"sku": "MACHINE-A", "revision": "A"},
            "buyRows": [material | {"unit": "EA", "pieces": "2"}],
        },
        "sourceEventId": key("input-event"),
        "origin": {
            "actorId": ACTOR, "actorKind": "user", "correlationId": key("correlation"),
            "causationId": key("cause"), "timestamp": "2026-12-14T10:00:00Z", "serviceVersion": "0.1.0",
        },
        "createdAt": "2026-12-14T10:00:00Z",
    }
    if not mongo_eval(compose, f"""
        const row = {json.dumps(draft)};
        row.createdAt = new Date(row.createdAt);
        const drafts = db.getSiblingDB('procurement').material_plan_drafts;
        print(JSON.stringify(drafts.updateOne({{_id: row._id}}, {{$setOnInsert: row}}, {{upsert: true}}).acknowledged));
    """):
        raise RuntimeError("Could not stage the synthetic material-plan input")

    root = f"/v1/procurement/proposals/by-plan/{plan}"
    terms = procurement.ok(201, "POST", root + "/terms", {
        "command_id": key("terms"), "expected_revision": 0,
        "lines": [material | {
            "supplier_id": supplier["id"], "unit_price": "5.00", "requested_delivery_date": requested_date,
        }],
    }, subject=writer, scope=scope)
    approval = procurement.ok(200, "GET", root + "/approval", subject=writer, scope=scope)
    intent = {name: approval[name] for name in ("terms_revision", "policy_id", "policy_revision")}
    assert terms["revision"] == intent["terms_revision"] == 1
    procurement.ok(201, "POST", root + "/approval",
                   intent | {"command_id": key("approval"), "stage_key": "department"},
                   subject="synthetic-department-approver", scope=scope)
    command = intent | {"command_id": key("issue")}
    issuer = "synthetic-purchase-issuer"
    batch = procurement.ok(201, "POST", root + "/purchase-orders", command, subject=issuer, scope=scope)
    assert procurement.ok(200, "POST", root + "/purchase-orders", command, subject=issuer, scope=scope) == batch
    [order] = batch["purchase_orders"]
    [line] = order["lines"]
    saved = procurement.ok(200, "GET", f"/v1/procurement/purchase-orders/{order['purchase_order_id']}",
                           subject=issuer, scope=scope)
    assert (saved["state"], saved["purchase_order_number"], line["pieces"]) == ("issued", "PO-00000001", "2")
    assert (saved["plan_id"], saved["order"]) == (plan, order)
    (work / "documents-purchase.json").write_text(json.dumps({
        "plan": plan, "order": order["purchase_order_id"], "line": line["purchase_line_id"],
        "number": saved["purchase_order_number"], "supplier": order["supplier"], "pieces": line["pieces"],
        "requestedDate": requested_date, "confirmedDate": "2027-03-17", "confirmationCommand": key("confirm"),
    }), encoding="utf-8")


if __name__ == "__main__":
    seed(Path(sys.argv[1]), sys.argv[2:])
