#!/bin/sh
# Generate local secrets and configuration for compose.assistant.yaml and
# compose.documents.yaml. Run in the Compose project directory (the Backend
# checkout) after the Backend's scripts/init-dev.sh. Development only.
set -eu
here=$(cd -- "$(dirname -- "$0")/../infrastructure/local-services" && pwd)
dir=${ERP4US_LOCAL_DIR:-.dev-local}
env_file=${ERP4US_ENV_FILE:-.env}
host=model-gateway.erp4us.internal
# Synthetic scope, operator and ledger of the Backend identity fixture.
tenant=ddcae139-c1e8-47d2-8b48-349cb6f30ce5
organization=3e793fb5-75a7-45f6-8f66-45a58fcec674
actor=242a290f-4bbc-438e-aefe-e3697a8bcd16
observer_bundle=2a1d0ad7b8ab85dd26e00d6f8123eedf2fedf7f39501bc9f2298a64be491e65f

test -f "$env_file" || { echo "Missing $env_file: run sh scripts/init-dev.sh first" >&2; exit 1; }
test ! -e "$dir" || { echo "$dir exists; remove it (and the Compose volumes) to regenerate" >&2; exit 1; }
umask 077
mkdir "$dir"
printf '*\n' > "$dir/.gitignore"

hex() { openssl rand -hex "$1"; }
add_env() {
    grep -q "^$1=" "$env_file" || printf '%s=%s\n' "$1" "$2" >> "$env_file"
}

# Dev CA and the gateway certificate. Registry trusts only this CA (DER), and the
# CA key is deleted once the certificate is signed.
openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -noenc -days 825 \
    -subj "/CN=erp4us local model gateway CA" -keyout "$dir/ca.key" -out "$dir/ca.pem" \
    -addext basicConstraints=critical,CA:TRUE -addext keyUsage=critical,keyCertSign 2>/dev/null
openssl x509 -in "$dir/ca.pem" -outform DER -out "$dir/model-gateway-ca.der"
openssl req -new -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -noenc -subj "/CN=$host" \
    -keyout "$dir/model-gateway-tls.key" -out "$dir/model-gateway.csr" 2>/dev/null
printf 'subjectAltName=DNS:%s,IP:127.0.0.1\nextendedKeyUsage=serverAuth\nbasicConstraints=critical,CA:FALSE\n' "$host" \
    > "$dir/model-gateway.ext"
openssl x509 -req -in "$dir/model-gateway.csr" -CA "$dir/ca.pem" -CAkey "$dir/ca.key" -days 825 \
    -set_serial "0x$(hex 16)" -extfile "$dir/model-gateway.ext" -out "$dir/model-gateway.pem" 2>/dev/null
rm -f "$dir/ca.key" "$dir/model-gateway.csr" "$dir/model-gateway.ext"

printf 'sk-%s\n' "$(hex 24)" > "$dir/model-gateway.key"
hex 32 > "$dir/garage-admin-token"
hex 32 > "$dir/documents-s3-key"
hex 32 > "$dir/article-images-s3-key"
cat > "$dir/garage.toml" <<EOF
metadata_dir = "/var/lib/garage/meta"
data_dir = "/var/lib/garage/data"
db_engine = "sqlite"
replication_factor = 1
rpc_bind_addr = "127.0.0.1:3901"
rpc_public_addr = "127.0.0.1:3901"
rpc_secret = "$(hex 32)"

[s3_api]
s3_region = "garage"
api_bind_addr = "0.0.0.0:3900"

[admin]
api_bind_addr = "0.0.0.0:3903"
admin_token = "$(cat "$dir/garage-admin-token")"
EOF

cat > "$dir/approval.json" <<EOF
{"publisherId": "synthetic:local-assistant", "bundleSha256": "$observer_bundle",
 "tenantId": "$tenant", "organizationId": "$organization", "operatorActorId": "$actor"}
EOF
# Both profiles go through the TLS gateway with nominal prices, so the Registry
# budget ledger is exercised as with a real provider. Edit "cost" for a real one.
profile() {
    printf '{"capability": "text", "json_mode": true, "openai": {"endpoint": {"origin": "https://%s:4000", "connect_ip": "127.0.0.1", "ca_file": "/etc/erp4us/model-gateway-ca.der"}, "model": "%s", "max_input_tokens": 8192, "secret_file": "/run/erp4us/model-gateway.key"}, "cost": {"metered": {"input_micro_eur_per_million": %s, "output_micro_eur_per_million": %s}}}' \
        "$host" "$1" "$2" "$3"
}
cat > "$dir/workspace-models.json" <<EOF
{"master_data": "127.0.0.1:8080", "inventory": "127.0.0.1:8093",
 "model": {
  "scope": {"tenant": "$tenant", "organization": "$organization"},
  "egress": "trusted_https", "calls_per_minute": 12,
  "routes": {"assistant": "erp-assistant", "reasoning": "erp-reasoning"},
  "profiles": {
   "erp-assistant": $(profile erp-assistant 100000 300000),
   "erp-reasoning": $(profile erp-reasoning 150000 650000)},
  "assistant": {"limits": {"max_request_tokens": 36864, "session_token_limit": 262144}},
  "budget": {"monthly_limit_micro_eur": 20000000, "ledger_file": "/var/lib/erp4us/model-ledger.json"}}}
EOF

for file in model_mock.py bridge.py garage_init.py model-gateway.sh models.mock.yaml init-db.sh \
        documents-entity-owners.json; do
    cp -- "$here/$file" "$dir/$file"
done
# The directory stays private; containers with other UIDs read only their bind-mounted files.
chmod 0644 "$dir"/*

add_env DEV_REGISTRY_MONGO_PASSWORD "$(hex 32)"
add_env DEV_DOCUMENTS_MONGO_PASSWORD "$(hex 32)"
add_env DEV_DOCUMENTS_STORAGE_KEY_ID "GK$(hex 12)"
add_env DEV_ARTICLE_IMAGES_KEY_ID "GK$(hex 12)"
printf 'Created %s with local model gateway and object storage credentials.\n' "$dir"
