#!/bin/sh
# Create one owner's MongoDB account: DB_NAME, DB_USER and DB_PASSWORD from Compose.
set -eu
exec mongosh --quiet --norc 'mongodb://mongo:27017/admin?replicaSet=erp4us' \
    --username "$MONGO_INITDB_ROOT_USERNAME" --password "$MONGO_INITDB_ROOT_PASSWORD" \
    --eval '
        const owner = db.getSiblingDB(process.env.DB_NAME);
        if (owner.getUser(process.env.DB_USER) === null) {
            owner.createUser({
                user: process.env.DB_USER,
                pwd: process.env.DB_PASSWORD,
                roles: [{role: "readWrite", db: process.env.DB_NAME}]
            });
        }
    '
