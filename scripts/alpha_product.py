"""Shared contract for reviewed AI-off product intake and rehearsal."""

BACKEND_ROLES = {
    "article-delivery", "diagnostics", "inventory", "manufacturing",
    "master-data", "procurement", "sales",
}
PRODUCT_ROLES = BACKEND_ROLES | {"workspace-ui", "preview-identity", "mongo", "nats"}
RESTRICTED_DEVELOPMENT_ALPHA = "restricted-development-alpha"
RESTRICTED_BROWSER_PROBE = "bd675bb1571e8e5acb6647fcd3b0d33461b27456"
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
