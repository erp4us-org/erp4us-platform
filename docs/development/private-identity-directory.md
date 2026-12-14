# Private Keycloak directory for Master Data

The [Backend directory owner](https://github.com/erp4us-org/erp4us/pull/616)
resolves accounts only for existing ERP memberships in the requested tenant
and company. This optional Compose recipe targets a dedicated **private**
Master Data project and a reviewed Backend image containing
[`366a66be9f99`](https://github.com/erp4us-org/erp4us/tree/366a66be9f992b7a0814423adadce677c88dc3e8).
See the pinned [directory API](https://github.com/erp4us-org/erp4us/blob/366a66be9f992b7a0814423adadce677c88dc3e8/contracts/openapi/master-data-identity-directory-v1.yaml).

## Provision the private path

1. Use a confidential OIDC client dedicated to the adapter in the **same**
   Keycloak realm configured in the ERP identity policy. Enable service
   accounts; disable browser login, direct access grants, and full scope
   allowance. Give its service account only fine-grained user `view`
   permissions for eligible directory subjects on the reviewed Keycloak
   deployment. Scope any necessary role mappings to this client. Do not assign
   management, impersonation, or session privileges. The disposable proof
   below uses `realm-management:view-users` because its realm contains only
   synthetic accounts; that role can read across the realm and is not the
   deployment recommendation.
2. With the pinned Keycloak 26.8.2 reference, assign the built-in
   `kc-admin-api` default client scope and leave Admin API audience checking
   enabled. This service token is for Keycloak Admin REST only. ERP callers
   use a separate user access token with the exact ERP owner audience (e.g.
   `erp4us-master-data`, as configured in `identity-policy.json`). Match the
   issuer byte-for-byte to OIDC discovery and the verifier policy, including
   scheme, host, port, context path and realm. Master Data derives HTTPS
   token and Admin API URLs from that issuer without following redirects.
   Resolve the same hostname privately from Master Data and use its trusted
   TLS certificate chain. If the realm also serves sign-in elsewhere, limit
   Keycloak's `/admin/` path at ingress to the authorized internal callers.
3. Keep the owner private. Use `compose.yaml` followed by
   [`compose.private-identity-directory.yaml`](../../compose.private-identity-directory.yaml)
   without a public edge or preview/demo overlay. It removes the owner's
   host port, uses the explicitly selected image and mounts a project-local
   input volume read-only. A private administration edge, if needed, must
   route `/v1/admin/identity/*` only from the designated private ingress;
   omit those routes at every public edge. Limit network access to Master
   Data, its database peers and the reviewed HTTPS identity path. Network
   placement alone grants no directory access.
4. Grant `master-data.identity-directory.read` to each intended principal
   only in its exact tenant/company bindings in the **existing** verifier
   policy. Keep it out of public demo grants. The usual bearer and both
   `X-Erp4us-Tenant` and `X-Erp4us-Organization` selectors still apply. The
   Backend decides which Keycloak UUIDs can be looked up; the service account
   is never an ERP administrator.

Set `ERP4US_MASTER_DATA_IMAGE` to the reviewed `repository@sha256:…` and
`ERP4US_KEYCLOAK_DIRECTORY_CLIENT_ID` to the dedicated ID in the Compose
environment. From the selected checkout, use the same explicit private
Compose project, inputs and file list for every operation:

```sh
docker compose --env-file "$PRIVATE_COMPOSE_ENV" \
  -f compose.yaml -f compose.private-identity-directory.yaml config --quiet
docker compose --env-file "$PRIVATE_COMPOSE_ENV" \
  -f compose.yaml -f compose.private-identity-directory.yaml \
  create --no-build --pull never master-data
```

Stage the files below into the resulting
`${COMPOSE_PROJECT_NAME}_private-identity-directory` volume using an
operator-controlled, pinned, offline staging container. Give only the
Master Data runtime UID access to the files (`10001` for the referenced
Backend image, e.g. files mode `0400` and a traversable directory). Remove
the staging container before starting the owner. Never put the secret value
in the Compose environment, a command argument, an image, or logs.

| Volume file | Input |
|---|---|
| `identity-policy.json` | The existing immutable policy snapshot, including the exact issuer, audience and explicit directory grants. Backend bounds the directory policy read to 16 MiB. |
| `issuer-jwks.json` | Public signing keys from that issuer, provisioned using the existing verifier process. |
| `client-secret` | Read-only file, at most **4096 bytes** including any trailing whitespace. UTF-8, nonempty after trimming, and no embedded control characters. |
| `ca.pem` | Trusted PEM roots for the HTTPS issuer. Never accept an unverified certificate. |

For example, on an amd64 host with the pinned BusyBox staging image already
available, use regular files (no symlinks) from a private input directory.
The following streams the file bytes only into the local project volume:

```sh
tar --directory="$DIRECTORY_INPUTS" --owner=10001 --group=10001 --mode=0400 \
  -cf - identity-policy.json issuer-jwks.json client-secret ca.pem |
  docker run --rm -i --network none --pull never --platform linux/amd64 \
    --mount "type=volume,source=${COMPOSE_PROJECT_NAME}_private-identity-directory,target=/inputs" \
    docker.io/library/busybox@sha256:66a6306db78bf2dbf3487f293aa8d6990d8e506fdffab9cc43fe422becf886e4 \
    tar -xpf - -C /inputs
```

Start the private stack with `up -d --no-build --pull never` after staging
and validating the reviewed inputs. Recreate Master Data on policy, key or
client secret changes; provision the updated files before recreation and
coordinate changes with other owners using the snapshot. Backend returns
`503` if the provider cannot be consulted. Roll back by removing both
adapter settings and its secret mount and recreating with the prior private
ingress and identity inputs. Keep the public route exclusion during rollback;
withdraw the ERP directory grant to disable both directory endpoints. There
is no identity data migration.

## Session timing evidence

[`GET /v1/session/timing`](https://github.com/erp4us-org/erp4us/blob/366a66be9f992b7a0814423adadce677c88dc3e8/contracts/openapi/master-data-v1.yaml)
returns the verified access token's `exp` in epoch seconds.
Keycloak 26.8.2's
[`UserSessionRepresentation`](https://github.com/keycloak/keycloak/blob/26.8.2/core/src/main/java/org/keycloak/representations/idm/UserSessionRepresentation.java)
exposes start, last access, remember-me and client IDs. It supplies neither
authoritative expiry instants nor the authenticated client timestamps used by
[`AuthenticationManager`](https://github.com/keycloak/keycloak/blob/26.8.2/services/src/main/java/org/keycloak/services/managers/AuthenticationManager.java).
The validator also uses live realm/client policy, offline/remember-me state,
and behavior that depends on persistence features. Consequently the Backend's
SSO idle/max and client idle/max remain `unknown`. A policy default, zero,
or token expiry cannot establish unlimited or drive a session countdown.
No directory operation changes accounts, ERP grants, or sessions.

## Disposable owner rehearsal

On Linux amd64, build `master-data` with `cargo build --locked -p master-data`
from a read-only source checkout at the pinned Backend revision. Use the
assigned per-project daemon and `COMPOSE_PROJECT_NAME`, with `TMPDIR` for
the source checkout, Cargo cache/target and synthetic files. Run:

```sh
python3 -B tests/integration/private_identity_directory.py \
  --backend-checkout "$BACKEND_CHECKOUT" \
  --master-data "$BACKEND_TARGET/debug/master-data"
```

The source rehearsal reuses the pinned Backend fixture and the published
Keycloak and MongoDB image pins. It uses no host ingress, real infrastructure
or registry login. It checks exact ERP scope, audience and grant denial,
account visibility and status, read-only service-client permissions, session
timing, provider outage and recovery, and tears down its Compose volumes.
It does not qualify a Master Data distribution image or a deployment's
fine-grained Keycloak permissions. The [existing login theme candidate](../../infrastructure/keycloak/README.md)
from [#41](https://github.com/erp4us-org/erp4us-platform/issues/41) remains
opt-in, pending the local UI design handoff.
