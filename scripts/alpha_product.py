"""Shared contract for reviewed AI-off product intake and rehearsal."""

BACKEND_ROLES = {
    "article-delivery", "diagnostics", "inventory", "manufacturing",
    "master-data", "procurement", "sales",
}
PRODUCT_ROLES = BACKEND_ROLES | {"workspace-ui", "preview-identity", "mongo", "nats"}
RESTRICTED_DEVELOPMENT_ALPHA = "restricted-development-alpha"
RESTRICTED_BROWSER_PROBE = "8b566e779d4a1366a001f362d3fe3d229601634f"
STORE_ROLES = {"mongo", "nats"}
STATIC_VOLUMES = {
    "mongo-bootstrap": ("init-master-data.sh",),
    "mongo-scripts": (
        "start-mongo.sh", "init-replica-set.sh", "init-receipts-db.sh",
        "init-manufacturing-db.sh", "init-sales-db.sh", "init-inventory-db.sh",
        "init-procurement-db.sh",
    ),
    "nats-config": ("article-nats.conf",),
}
IDENTITY_SCRIPT = "scripts/preview-identity.py"
STATIC_INPUTS = {f"infrastructure/compose/{name}" for names in STATIC_VOLUMES.values()
                 for name in names} | {IDENTITY_SCRIPT}
