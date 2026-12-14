#!/bin/sh
# Start the local LiteLLM gateway with TLS. Adapted from the infrastructure model-gateway.
set -eu
LITELLM_MASTER_KEY=$(cat /run/erp4us/model-gateway.key)
: "${LITELLM_MASTER_KEY:?Run scripts/init-local-services.sh first}"
export LITELLM_MASTER_KEY
# Only the provider overlay mounts an operator-supplied upstream key.
if test -s /run/erp4us/model-provider.key; then
    MODEL_PROVIDER_API_KEY=$(cat /run/erp4us/model-provider.key)
    export MODEL_PROVIDER_API_KEY
fi
test -s /etc/erp4us/models.yaml
exec /app/docker-entrypoint.sh proxy --host 0.0.0.0 --port 4000 --num_workers 1 \
    --config /etc/erp4us/models.yaml \
    --ssl_certfile_path /etc/erp4us/tls/model-gateway.pem \
    --ssl_keyfile_path /etc/erp4us/tls/model-gateway.key
