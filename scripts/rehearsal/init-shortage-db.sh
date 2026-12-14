#!/bin/sh
set -eu

mongosh --quiet --norc --eval '
db.getSiblingDB("inventory").createUser({
  user: "inventory_fixture",
  pwd: process.env.INVENTORY_FIXTURE_PASSWORD,
  roles: [{role: "readWrite", db: "inventory"}]
});
'
