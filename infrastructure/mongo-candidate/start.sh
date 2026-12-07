#!/usr/bin/env bash
set -euo pipefail
umask 077

data=/data/db
key=$data/.replica-key
[[ $(id -u):$(id -g) == 1000:1000 ]]
if [[ ! -e $key && ! -L $key ]]; then
    if [[ -e $data/WiredTiger ]]; then
        echo 'Replica key missing from initialized fixture volume' >&2
        exit 1
    fi
    temporary=$(mktemp "$data/.replica-key.XXXXXX")
    trap 'rm -f -- "$temporary"' EXIT
    head -c 504 /dev/urandom | base64 -w0 > "$temporary"
    chmod 400 "$temporary"
    # Publish atomically without replacing a key created by another start.
    ln -- "$temporary" "$key"
    rm -- "$temporary"
    trap - EXIT
fi
if [[ -L $key || ! -f $key || $(stat -c '%u:%g:%a:%s' "$key") != 1000:1000:400:672 ]]; then
    echo 'Invalid replica key ownership, mode or size' >&2
    exit 1
fi

exec mongod --dbpath "$data" --bind_ip 127.0.0.1 --replSet fixture --keyFile "$key" --auth
