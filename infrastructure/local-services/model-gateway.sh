#!/bin/sh
# Start the local LiteLLM gateway with TLS. Adapted from the infrastructure model-gateway.
set -eu
LITELLM_MASTER_KEY=$(cat /run/nabs/model-gateway.key)
: "${LITELLM_MASTER_KEY:?Run nabsctl init first}"
export LITELLM_MASTER_KEY
# Only the provider overlay mounts an operator-supplied upstream key.
if test -s /run/nabs/model-provider.key; then
    MODEL_PROVIDER_API_KEY=$(cat /run/nabs/model-provider.key)
    export MODEL_PROVIDER_API_KEY
fi
test -s /etc/nabs/models.yaml
exec /app/docker-entrypoint.sh proxy --host 0.0.0.0 --port 4000 --num_workers 1 \
    --config /etc/nabs/models.yaml \
    --ssl_certfile_path /etc/nabs/tls/model-gateway.pem \
    --ssl_keyfile_path /etc/nabs/tls/model-gateway.key
