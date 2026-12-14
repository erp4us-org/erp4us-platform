"""Fixture files shared by the private Workspace Registry rehearsals."""

import json


LEDGER = "/var/lib/erp4us/model-ledger.json"
# Registry validates the reviewed observer identity even without an observer route.
OBSERVER_BUNDLE = "2a1d0ad7b8ab85dd26e00d6f8123eedf2fedf7f39501bc9f2298a64be491e65f"


def write_json(path, data):
    path.write_text(json.dumps(data) + "\n", encoding="utf-8")
    path.chmod(0o644)


def prepare_registry(work, *, publisher, tenant, organization, operator, model):
    write_json(work / "approval.json", {
        "publisherId": publisher,
        "bundleSha256": OBSERVER_BUNDLE,
        "tenantId": tenant, "organizationId": organization, "operatorActorId": operator,
    })
    write_json(work / "workspace-models.json", {
        "master_data": "127.0.0.1:8080",
        "inventory": "127.0.0.1:8093",
        "model": model,
    })
    # The work directory is private on the host. Registry uses UID 10001 in
    # the container, which need not match the invoking user's UID.
    (work / "ledger").mkdir()
    (work / "ledger").chmod(0o777)
    prepare_registry_store(work)


def prepare_registry_store(work):
    init_registry = work / "init-registry.sh"
    init_registry.write_text("""#!/bin/sh
mongosh --quiet --norc --eval '
db.getSiblingDB("registry").createUser({
  user: "registry_fixture",
  pwd: process.env.ASSISTANT_MONGO_PASSWORD,
  roles: [{role: "readWrite", db: "registry"}]
});
'
""", encoding="utf-8")
    init_registry.chmod(0o644)
