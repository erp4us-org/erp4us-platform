#!/bin/sh
set -eu

mongosh --quiet --norc --eval '
db.getSiblingDB("registry").createUser({
  user: "registry_fixture",
  pwd: process.env.WORKSPACE_SHORTAGE_MONGO_PASSWORD,
  roles: [{role: "readWrite", db: "registry"}]
});
db.getSiblingDB("inventory").createUser({
  user: "inventory_fixture",
  pwd: process.env.INVENTORY_FIXTURE_PASSWORD,
  roles: [{role: "readWrite", db: "inventory"}]
});
'
