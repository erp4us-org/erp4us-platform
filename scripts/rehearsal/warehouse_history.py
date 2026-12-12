"""Verify the warehouse API against stock from the disposable Automation journey."""

import json
from time import monotonic
from urllib.parse import urlencode


WAREHOUSES = "/v1/inventory/warehouses"
STEWARD = "synthetic-automation-allocator"
PERMISSIONS = ["inventory.warehouse.read", "inventory.warehouse.write",
               "inventory.warehouse-stock.read"]
CODE = "NM2-AUT-EXECUTION"


def verify(fixture, scope, timber):
    """Run after the pinned journey has restored Inventory's normal serve role."""
    origin = fixture.INVENTORY
    fixture.wait_until_ready(origin)
    started = monotonic()
    actor = {"subject": STEWARD, "scope": scope}
    warehouse = fixture.AUTOMATION_WAREHOUSE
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
        return layout, locations, stocks

    # Layout creation is keyed by scoped code, with conflict and readback
    # (rather than a command receipt) on an exact repeat.
    before = fixture.call(origin, browse, **actor)
    if not before["rows"]:
        fixture.call(origin, WAREHOUSES, **actor, body=command, expected=201)
    seeded = snapshot()
    fixture.call(origin, WAREHOUSES, **actor, body=command, expected=409)
    assert snapshot() == seeded

    fixture.manage("restart", "inventory")
    fixture.wait_until_ready(origin)
    assert snapshot() == seeded
    print("NovaMotion warehouse adoption/replay/restart: " + json.dumps({
        "warehouseCode": CODE, "layoutCount": 1, "locationCount": 1,
        "reconciledPoolItems": len(seeded[2]), "elapsedSeconds": monotonic() - started,
    }), flush=True)
