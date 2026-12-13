#!/bin/sh
set -eu
mongosh --quiet --norc --eval '
db.getSiblingDB("documents").createUser({
  user: "documents_app",
  pwd: process.env.DOCUMENTS_FIXTURE_MONGO_PASSWORD,
  roles: [{role: "readWrite", db: "documents"}]
});
'
