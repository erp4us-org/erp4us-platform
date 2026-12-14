#!/bin/sh
# Create each owner's MongoDB account once. OWNERS lists database:user:PASSWORD_VARIABLE.
set -eu
exec mongosh --quiet --norc 'mongodb://mongo:27017/admin?replicaSet=erp4us' \
    --username "$MONGO_INITDB_ROOT_USERNAME" --password "$MONGO_INITDB_ROOT_PASSWORD" \
    --eval '
        for (const owner of process.env.OWNERS.trim().split(/\s+/)) {
            const [name, user, variable] = owner.split(":");
            const pwd = process.env[variable];
            if (!pwd) throw new Error("No password for the " + name + " database");
            const database = db.getSiblingDB(name);
            if (database.getUser(user) === null) {
                database.createUser({user, pwd, roles: [{role: "readWrite", db: name}]});
            }
        }
    '
