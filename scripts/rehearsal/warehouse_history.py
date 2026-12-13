"""Read Automation postings and exercise transfers through the scoped warehouse API."""

from collections import Counter
import json
import re
from time import monotonic
from urllib.parse import urlencode
from uuid import UUID, uuid5


WAREHOUSES = "/v1/inventory/warehouses"
PURCHASE_DIRECTORY = "/v1/procurement/purchase-orders"
STEWARD = "synthetic-automation-allocator"
PERMISSIONS = ["inventory.warehouse.read", "inventory.warehouse.write",
               "inventory.warehouse-stock.read", "inventory.warehouse-stock.journal.read"]
TRANSFER_PERMISSIONS = ["inventory.warehouse-stock.place", "inventory.warehouse-stock.transfer",
                        "inventory.warehouse-stock.reverse"]
CODE = "NM2-AUT-EXECUTION"


def read_numbered_purchase(call, origin, batch, order, status, issuer):
    """Reopen the same frozen purchase by technical ID and issued number."""
    order_id = order["purchase_order_id"]
    by_id = call(origin, f"{PURCHASE_DIRECTORY}?purchase_order_id={order_id}", **issuer)
    entry, = by_id["items"]
    number = entry["purchase_order_number"]
    assert re.fullmatch(r"PO-[0-9]{8,19}", number)
    assert by_id["next_cursor"] is None
    expected_evidence = {key: status[key] for key in (
        "purchase_line_id", "state", "received_pieces", "through_receipt_sequence", "projected_at",
    )}
    assert entry == {
        "plan_id": batch["plan_id"], "batch_id": batch["batch_id"], "state": "issued",
        "issued_at": batch["issued_at"], "currency": batch["currency"], "order": order,
        "purchase_order_number": number, "receipt_evidence": [expected_evidence],
    }
    assert call(origin, f"{PURCHASE_DIRECTORY}?purchase_order_number={number}", **issuer) == by_id
    return entry


def reconcile_numbered_receipts(checkpoints, lots, rows):
    """Join the Procurement checkpoints to the durable rows by owner receipt UUID."""
    (issued, _), *observed = checkpoints
    assert (issued["state"], issued["received_pieces"], issued["open_pieces"],
            issued["through_receipt_sequence"]) == ("unknown", None, None, None)

    receipt_rows = [row for row in rows if row["kind"] == "purchase-receipt"]
    assert len(receipt_rows) == len(lots) == len(observed) == 2, "Expected exactly two journaled receipt lots"
    received = 0
    reconciled = []
    for (status, entry), lot in zip(observed, lots, strict=True):
        order = entry["order"]
        line, = order["lines"]
        allocation = lot["allocation_after"]
        assert (allocation["plan_id"], allocation["purchase_order_id"], allocation["purchase_line_id"]) == (
            entry["plan_id"], order["purchase_order_id"], line["purchase_line_id"],
        )
        matches = [row for row in receipt_rows if row["references"] == {
            "plan_id": entry["plan_id"], "receipt_id": lot["receipt_id"],
        }]
        assert len(matches) == 1, "Expected one journal row for the posted plan and receipt"
        movement, = matches
        assert movement["item"] == {key: line[key] for key in ("sku", "revision")}
        assert movement["unit"] == status["unit"] == line["unit"] == "EA"
        assert movement["warehouse_delta"] == movement["quantity"] == lot["pieces"]
        assert int(lot["pieces"]) > 0
        received += int(lot["pieces"])
        assert status["ordered_pieces"] == line["pieces"]
        assert status["received_pieces"] == allocation["receipt_allocated_pieces"] == str(received)
        assert status["open_pieces"] == allocation["line_open_pieces"] == str(int(line["pieces"]) - received)
        assert status["through_receipt_sequence"] == allocation["through_receipt_sequence"] == len(reconciled) + 1
        reconciled.append({"receipt_status": status, "journal_row": movement})
    assert len({lot["receipt_id"] for lot in lots}) == len(receipt_rows)
    assert int(observed[0][0]["open_pieces"]) > 0 and observed[-1][0]["open_pieces"] == "0"
    return reconciled


def journal(read, detail):
    rows = []
    after = None
    cursors = set()
    # Both single-order journals fit comfortably in ten two-row pages.
    for _ in range(10):
        query = {"limit": 2}
        if after is not None:
            query["after"] = after
        page = read(f"{detail}/stock-movements?{urlencode(query)}")
        rows.extend(page["rows"])
        after = page["next_after"]
        if after is None:
            return rows
        assert page["rows"] and after not in cursors
        cursors.add(after)
    raise AssertionError("Unexpected number of fixture movement pages")


def verify_postings(rows, fixture, plan, lots, production, dispatch):
    def movement(kind, sku, revision, delta, references):
        pool = {"location_id": None}
        return (kind, sku, revision, str(delta), str(delta),
                pool if delta < 0 else None, pool if delta > 0 else None, references)

    posting = {"plan_id": plan["id"], "posting_id": production["postingId"]}
    expected = [
        movement("preview-opening", fixture.COMPONENT, None, 2, {}),
        movement("production-posting", fixture.COMPONENT, None, -6, posting),
        movement("production-posting", fixture.SKU, fixture.REVISION, 3, posting),
        movement("dispatch-posting", fixture.SKU, fixture.REVISION, -int(dispatch["pieces"]),
                 {"dispatch_id": dispatch["dispatch_id"], "posting_id": dispatch["posting_id"]}),
    ]
    expected.extend(movement("purchase-receipt", fixture.COMPONENT, None, int(lot["pieces"]),
                             {"plan_id": plan["id"], "receipt_id": lot["receipt_id"]}) for lot in lots)
    actual = [
        (row["kind"], row["item"]["sku"], row["item"]["revision"], row["quantity"],
         row["warehouse_delta"], row["source"], row["destination"], row["references"])
        for row in rows
    ]
    assert sorted(actual, key=str) == sorted(expected, key=str)
    assert all(row["recorded_at"] and row["actor"] and row["unit"] == "EA" for row in rows)
    net = Counter()
    for row in rows:
        net[row["item"]["sku"]] += int(row["warehouse_delta"])
    assert net == {fixture.COMPONENT: 0, fixture.SKU: 0}


def verify_transfer(fixture, legacy, automation):
    # The Automation line used and shipped all its stock. A separate legacy
    # warehouse has a verified free pool; no opening is added for this proof.
    warehouse = fixture.WAREHOUSE
    detail = f"{WAREHOUSES}/{warehouse}"

    def read(path, **request):
        return fixture.call(fixture.INVENTORY, path, **legacy, **request)

    code = "NM-LEGACY-EXECUTION"
    command = {"code": code, "name": "NovaMotion Legacy Execution", "adopt_warehouse_id": warehouse}
    browse = f"{WAREHOUSES}?prefix={code}"
    if not read(browse)["rows"]:
        read(WAREHOUSES, body=command, expected=201)
    layout, = read(browse)["rows"]
    assert layout["id"] == warehouse and layout["linked_existing"]

    locations = detail + "/locations"
    listed = read(locations)
    assert listed["next_after"] is None
    bins = {row["code"]: row for row in listed["rows"]}
    if "TRANSFER" not in bins:
        read(locations, body={"code": "TRANSFER", "name": "Transfer Bin",
                              "expected_revision": listed["warehouse_revision"]}, expected=201)
    listed = read(locations)
    bins = {row["code"]: row for row in listed["rows"]}
    source, destination = (bins[code]["id"] for code in ("GENERAL", "TRANSFER"))
    assert source != destination and all(bins[code]["active"] for code in ("GENERAL", "TRANSFER"))

    item = {"sku": "NM-2000", "revision": "A"}
    stock_path = f"{detail}/stock?{urlencode(item)}"
    opening = read(stock_path)
    pool, = [bucket for bucket in opening["buckets"] if bucket["location_id"] is None]
    assert int(pool["available"]) >= 2
    base = {**item, "expected_revision": listed["warehouse_revision"], "quantity": "2"}
    reference = "NM-LEGACY-TRANSFER"
    paths = (detail + "/stock-placements", detail + "/stock-transfers")

    def post(path, key, **fields):
        command = {**fields, "movement_id": str(uuid5(UUID(warehouse), f"{reference}/{key}"))}
        acknowledgment = {"movement_id": command["movement_id"]}
        assert read(path, body=command, expected=201) == acknowledgment
        assert read(path, body=command) == acknowledgment
        return command

    def check_stock(at):
        stock = read(stock_path)
        assert stock["total"] == opening["total"]
        assert stock["warehouse_id"] == warehouse and stock["unit"] == "EA"
        buckets = {bucket["location_id"]: bucket for bucket in stock["buckets"]}
        assert buckets[None] == (pool if at is None else {
            **pool, "physical": str(int(pool["physical"]) - 2), "available": str(int(pool["available"]) - 2),
        })
        for bin_id in (source, destination):
            quantity = "2" if at == bin_id else "0"
            zero = {"location_id": bin_id, "physical": "0", "reserved": "0", "available": "0"}
            assert buckets.get(bin_id, zero) == {**zero, "physical": quantity, "available": quantity}
        return stock

    putaway = post(paths[0], "putaway", **base, location_id=source, direction="put_away")
    check_stock(source)
    transfer = post(paths[1], "transfer", **base, source_location_id=source, destination_location_id=destination,
                    business_reference=reference)
    read(paths[1], body={**transfer, "quantity": "1"}, expected=409)
    check_stock(destination)
    reversals = f"{paths[1]}/{transfer['movement_id']}/reversals"
    reason = "Return fixture stock to its original bin"
    reversal = post(reversals, "reverse", expected_revision=base["expected_revision"], reason=reason)
    check_stock(source)
    returned = post(paths[0], "return", **base, location_id=source, direction="return_to_pool")
    final = check_stock(None)

    rows = journal(read, detail)
    internal = [row for row in rows if row["kind"].startswith("location-")]
    expected = [
        ("location-placement", source, None, {"movement_id": returned["movement_id"]}),
        ("location-transfer-reversal", destination, source, {"movement_id": reversal["movement_id"],
         "reverses": transfer["movement_id"], "business_reference": reference, "reason": reason}),
        ("location-transfer", source, destination,
         {"movement_id": transfer["movement_id"], "business_reference": reference}),
        ("location-placement", None, source, {"movement_id": putaway["movement_id"]}),
    ]
    actual = [(row["kind"], row["source"]["location_id"], row["destination"]["location_id"],
               row["references"]) for row in internal]
    assert sorted(actual, key=str) == sorted(expected, key=str)
    assert all(row["item"] == item and row["recorded_at"] and row["actor"] and row["unit"] == "EA"
               and row["quantity"] == "2" and row["warehouse_delta"] == "0" for row in internal)
    assert len({row["actor"] for row in internal}) == 1
    # The Automation grant cannot read or transfer in the legacy company.
    fixture.call(fixture.INVENTORY, detail + "/stock-movements",
                 **{**automation, "scope": legacy["scope"]}, expected=403)
    fixture.call(fixture.INVENTORY, paths[1], **{**automation, "scope": legacy["scope"]},
                 body=transfer, expected=403)

    def readback():
        assert read(stock_path) == final
        assert journal(read, detail) == rows
        assert read(paths[1], body=transfer) == {"movement_id": transfer["movement_id"]}
        assert read(reversals, body=reversal) == {"movement_id": reversal["movement_id"]}
        assert read(stock_path) == final and journal(read, detail) == rows

    print("NovaMotion legacy warehouse transfer: " + json.dumps({
        "warehouseCode": code, "reference": reference, "transferredEA": 2,
        "locationMovements": len(internal),
    }), flush=True)
    return readback


def execution_snapshot(fixture, scope, plan, production, dispatch, selection, receipt_status, *, numbered):
    """Reconcile the independent owners' final records by their saved references."""
    order_id, line_id = plan["order_id"], plan["line_id"]
    buyer = {"subject": STEWARD, "scope": scope}
    issuer = {"subject": "synthetic-automation-purchase-issuer", "scope": scope}
    reader = {"subject": "synthetic-automation-confirmer", "scope": scope}
    completer = fixture.production_actor("completer", scope)
    purchase_path = f"/v1/procurement/proposals/by-plan/{plan['id']}/purchase-orders"
    sales_path = f"{fixture.ORDERS}/{order_id}"
    reservation, _, _, completion_path = fixture.production_paths(plan)
    order = fixture.call(fixture.SALES, sales_path, **reader)
    assert order["id"] == order_id and order["line"]["id"] == line_id
    assert order["confirmation_event_id"] == plan["source_event_id"]
    assert fixture.call(fixture.SALES, f"{sales_path}/lines/{line_id}/dispatch", **reader) == dispatch
    assert fixture.call(fixture.INVENTORY, f"{reservation}/material-plan", **buyer) == plan

    batch = fixture.call(fixture.PROCUREMENT, purchase_path, **issuer)
    purchase, = batch["purchase_orders"]
    line, = purchase["lines"]
    assert (batch["batch_id"], batch["state"], batch["plan_id"], batch["order_id"], batch["line_id"]) == (
        selection["batch"], "issued", plan["id"], order_id, line_id,
    )
    purchase_id, purchase_line_id = purchase["purchase_order_id"], line["purchase_line_id"]
    assert (purchase_id, purchase_line_id) == (selection["order"], selection["line"])
    status_path = f"{purchase_path}/{purchase_id}/lines/{purchase_line_id}/receipt-status"
    status = fixture.call(fixture.PROCUREMENT, status_path, **issuer)
    assert status == receipt_status
    assert status["ordered_pieces"] == status["received_pieces"] == line["pieces"]
    assert status["open_pieces"] == "0"
    completion = fixture.call(fixture.MANUFACTURING, completion_path, **completer)
    assert (completion["run_id"], completion["completion_id"], completion["plan_id"]) == (
        production["runId"], production["completionId"], plan["id"],
    )
    assert completion["output_pieces"] == dispatch["pieces"] == order["line"]["pieces"]
    material, = completion["inputs"]
    assert material["sku"] == line["sku"] == fixture.COMPONENT
    assert int(material["pieces"]) == int(status["received_pieces"]) + 2  # verified opening stock
    snapshot = {"sales": order, "batch": batch, "receipt_status": status, "completion": completion}
    if numbered:
        directory = "/v1/sales/order-directory"
        page = fixture.call(fixture.SALES, f"{directory}?order_id={order_id}", **reader)
        entry, = page["items"]
        number = entry["order_number"]
        assert re.fullmatch(r"SO-[0-9]{8,19}", number)
        assert page == {"items": [{"order_number": number, "order": order}], "next_after": None}
        assert fixture.call(fixture.SALES, f"{directory}?order_number={number}", **reader) == page
        snapshot["sales_number"] = number
        snapshot["purchase"] = read_numbered_purchase(fixture.call, fixture.PROCUREMENT, batch, purchase, status, issuer)
    return snapshot


def verify(fixture, scope, timber, plan, lots, production, dispatch, legacy, selection, receipt_status,
           *, purchase_checkpoints=()):
    """Run after the pinned journey has restored Inventory's normal serve role."""
    origin = fixture.INVENTORY
    fixture.wait_until_ready(origin)
    started = monotonic()
    actor = {"subject": STEWARD, "scope": scope}
    warehouse = plan["warehouse_id"]
    detail = f"{WAREHOUSES}/{warehouse}"
    browse = f"{WAREHOUSES}?prefix={CODE}"
    command = {"code": CODE, "name": "NovaMotion Automation Execution",
               "adopt_warehouse_id": warehouse}

    def snapshot():
        layout = fixture.call(origin, detail, **actor)
        assert layout == {"id": warehouse, "code": CODE, "name": command["name"],
                          "active": True, "revision": 1, "linked_existing": True}
        assert fixture.call(origin, browse, **actor) == {"rows": [layout], "next_after": None}
        locations = fixture.call(origin, detail + "/locations", **actor)
        assert locations["warehouse_revision"] == layout["revision"]
        assert locations["next_after"] is None
        root, = locations["rows"]
        assert root == {"id": root["id"], "code": "GENERAL", "name": "General",
                        "parent_id": None, "active": True}

        stocks = []
        zero = {"physical": "0", "reserved": "0", "available": "0"}
        for sku, revision in ((fixture.COMPONENT, None), (fixture.SKU, fixture.REVISION)):
            query = {"sku": sku}
            if revision is not None:
                query["revision"] = revision
            stock = fixture.call(origin, f"{detail}/stock?{urlencode(query)}", **actor)
            assert stock == {"warehouse_id": warehouse, "sku": sku, "revision": revision,
                             "location_id": None, "unit": "EA", "total": zero,
                             "buckets": [{"location_id": None, **zero}]}
            query["location_id"] = root["id"]
            unobserved = fixture.call(origin, f"{detail}/stock?{urlencode(query)}", **actor)
            assert unobserved == {**stock, "location_id": root["id"], "total": None, "buckets": []}
            stocks.append(stock)
        fixture.call(origin, detail, **{**actor, "scope": timber}, expected=403)
        fixture.call(origin, detail, **{**actor, "scope": (fixture.OTHER_TENANT, scope[1])}, expected=403)
        fixture.call(origin, detail + "/stock-movements", **{**actor, "scope": timber}, expected=403)
        fixture.call(origin, detail + "/stock-movements",
                     **{**actor, "scope": (fixture.OTHER_TENANT, scope[1])}, expected=403)
        if purchase_checkpoints:
            fixture.call(origin, detail + "/stock-movements",
                         subject="synthetic-automation-receiver", scope=scope, expected=403)
        rows = journal(lambda path: fixture.call(origin, path, **actor), detail)
        return layout, locations, stocks, rows

    # Layout creation is keyed by scoped code, with conflict and readback
    # (rather than a command receipt) on an exact repeat.
    before = fixture.call(origin, browse, **actor)
    if not before["rows"]:
        fixture.call(origin, WAREHOUSES, **actor, body=command, expected=201)
    seeded = snapshot()
    verify_postings(seeded[3], fixture, plan, lots, production, dispatch)
    fixture.call(origin, WAREHOUSES, **actor, body=command, expected=409)
    assert snapshot() == seeded

    verify_legacy_readback = verify_transfer(fixture, legacy, actor)

    def read_execution():
        return execution_snapshot(fixture, scope, plan, production, dispatch, selection, receipt_status,
                                  numbered=bool(purchase_checkpoints))

    execution = read_execution()
    if purchase_checkpoints:
        assert execution["purchase"] == purchase_checkpoints[-1][1]
        receipts = reconcile_numbered_receipts(purchase_checkpoints, lots, seeded[3])
    owners = ("inventory", "sales", "procurement", "manufacturing")
    restart_started = monotonic()
    fixture.automation_compose("restart", *owners)
    for api in (origin, fixture.SALES, fixture.PROCUREMENT, fixture.MANUFACTURING):
        fixture.wait_until_ready(api)
    assert read_execution() == execution
    assert snapshot() == seeded
    verify_legacy_readback()
    if purchase_checkpoints:
        purchase = execution["purchase"]
        line, = purchase["order"]["lines"]
        print("NovaMotion numbered purchase and stock history: " + json.dumps({
            "tenant_id": scope[0], "organization_id": scope[1],
            "sales_order_number": execution["sales_number"], "sales_order_id": plan["order_id"],
            "sales_line_id": plan["line_id"], "plan_id": plan["id"],
            "proposal_id": execution["batch"]["proposal_id"], "batch_id": purchase["batch_id"],
            "purchase_order_number": purchase["purchase_order_number"],
            "purchase_order_id": purchase["order"]["purchase_order_id"],
            "purchase_line_id": line["purchase_line_id"],
            "supplier_id": purchase["order"]["supplier"]["id"],
            "supplier_code": purchase["order"]["supplier"]["code"],
            "warehouse_id": warehouse, "warehouse_code": CODE,
            "stock_journal_path": detail + "/stock-movements",
            "issued_purchase_count": len(execution["batch"]["purchase_orders"]),
            "receipt_status_at_issue": purchase_checkpoints[0][0], "receipts": receipts,
            "receipt_movement_count": len(receipts), "warehouse_journal_count": len(seeded[3]),
            "recovered_owner_count": len(owners), "restart_readback_seconds": monotonic() - restart_started,
        }), flush=True)
    print("NovaMotion warehouse adoption/replay/restart: " + json.dumps({
        "warehouseCode": CODE, "layoutCount": 1, "locationCount": 1,
        "reconciledPoolItems": len(seeded[2]), "stockMovementsIncludingOpening": len(seeded[3]),
        "movementKinds": Counter(row["kind"] for row in seeded[3]),
        "elapsedSeconds": monotonic() - started,
    }), flush=True)
