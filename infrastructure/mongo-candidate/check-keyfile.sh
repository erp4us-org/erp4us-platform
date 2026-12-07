#!/usr/bin/env bash
set -euo pipefail

dir=$(cd -- "$(dirname -- "$0")" && pwd)
base=registry.access.redhat.com/ubi9/ubi@sha256:0101e9eef89921460f0a0d35d32eac85f4197b184b7bf110ef49692d48ca5b90

# Test the wrapper in isolation with a stub: no MongoDB binary is started.
# shellcheck disable=SC2016
docker run --rm --platform linux/amd64 --network none --user 1000:1000 \
    --tmpfs /tmp:exec,uid=1000,gid=1000,mode=0700 --tmpfs /data/db:uid=1000,gid=1000,mode=0700 \
    -i "$base" bash -euo pipefail -c '
        cat > /tmp/start.sh
        printf "%s\n" "#!/bin/bash" \
            "test \"\$*\" = \"--dbpath /data/db --bind_ip 127.0.0.1 --replSet fixture --keyFile /data/db/.replica-key --auth\"" \
            > /tmp/mongod
        chmod 500 /tmp/mongod
        export PATH="/tmp:$PATH"
        bash /tmp/start.sh
        key=/data/db/.replica-key
        before=$(sha256sum "$key")
        [[ $(stat -c "%u:%g:%a:%s" "$key") == 1000:1000:400:672 ]]
        bash /tmp/start.sh
        [[ $(sha256sum "$key") == "$before" ]]

        chmod 600 "$key"
        status=0
        output=$(bash /tmp/start.sh 2>&1) || status=$?
        [[ $status == 1 && $output == "Invalid replica key ownership, mode or size" ]]

        touch /data/db/WiredTiger
        rm "$key"
        status=0
        output=$(bash /tmp/start.sh 2>&1) || status=$?
        [[ $status == 1 && $output == "Replica key missing from initialized fixture volume" && ! -e $key ]]
        echo "UID 1000 key creation/reuse: 0; wrong permissions/missing initialized key denied: 1 each (mongod stub)"
    ' < "$dir/start.sh"
