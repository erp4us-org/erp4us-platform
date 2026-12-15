"""Give Registry its Keycloak client for user management, on every start.

Creates or updates the confidential client `erp4us-users` in the erp4us realm with the
secret from compose.env and the `kc-admin-api` client scope, gives its service account
only the realm-management roles that user management needs (view-users, manage-users,
view-events), records sign-in events for "last sign-in" and sets the sign-in session times
(signed out after 2 hours without activity, at the latest after 12 hours). New and existing installations take this same path, and running it
again changes nothing. Signs in with the bootstrap Keycloak administrator.
Environment: KEYCLOAK_URL, KEYCLOAK_ADMIN_PASSWORD, USERS_CLIENT_SECRET. Prints no secret.
"""

import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

BASE = os.environ["KEYCLOAK_URL"].rstrip("/")
REALM = "erp4us"
CLIENT = "erp4us-users"
ROLES = ("view-users", "manage-users", "view-events")
ADMIN_API_SCOPE = "kc-admin-api"
SECRET = os.environ["USERS_CLIENT_SECRET"].strip()
DEADLINE = time.monotonic() + int(os.environ.get("WAIT_SECONDS", "300"))
EVENTS_KEPT_SECONDS = 365 * 24 * 60 * 60
SESSION = {"ssoSessionIdleTimeout": 2 * 60 * 60, "ssoSessionMaxLifespan": 12 * 60 * 60}


def call(method, path, token=None, body=None, form=None):
    headers = {"Accept": "application/json"}
    data = None
    if token:
        headers["Authorization"] = "Bearer " + token
    if body is not None:
        data, headers["Content-Type"] = json.dumps(body).encode(), "application/json"
    if form is not None:
        data = urllib.parse.urlencode(form).encode()
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    request = urllib.request.Request(BASE + path, data=data, headers=headers, method=method)
    with urllib.request.urlopen(request, timeout=10) as response:
        text = response.read()
    return json.loads(text) if text else None


def admin_token():
    return call("POST", "/realms/master/protocol/openid-connect/token", form={
        "grant_type": "password", "client_id": "admin-cli", "username": "admin",
        "password": os.environ["KEYCLOAK_ADMIN_PASSWORD"]})["access_token"]


def setup(token):
    admin = f"/admin/realms/{REALM}"
    wanted = {"clientId": CLIENT, "name": "erp4us user management", "protocol": "openid-connect",
              "enabled": True, "publicClient": False, "serviceAccountsEnabled": True,
              "standardFlowEnabled": False, "implicitFlowEnabled": False,
              "directAccessGrantsEnabled": False, "clientAuthenticatorType": "client-secret",
              "secret": SECRET}
    found = call("GET", f"{admin}/clients?clientId={CLIENT}", token)
    if found:
        client = found[0]["id"]
        call("PUT", f"{admin}/clients/{client}", token, {**found[0], **wanted})
    else:
        call("POST", f"{admin}/clients", token, wanted)
        client = call("GET", f"{admin}/clients?clientId={CLIENT}", token)[0]["id"]

    # Keycloak accepts a token at its Admin API only with the audience that the built-in
    # `kc-admin-api` client scope adds; without it every call answers 401.
    scopes = call("GET", f"{admin}/client-scopes", token)
    admin_api = next(scope["id"] for scope in scopes if scope["name"] == ADMIN_API_SCOPE)
    defaults = {scope["id"] for scope in call("GET", f"{admin}/clients/{client}/default-client-scopes", token)}
    if admin_api not in defaults:
        call("PUT", f"{admin}/clients/{client}/default-client-scopes/{admin_api}", token)

    account = call("GET", f"{admin}/clients/{client}/service-account-user", token)["id"]
    management = call("GET", f"{admin}/clients?clientId=realm-management", token)[0]["id"]
    roles = [call("GET", f"{admin}/clients/{management}/roles/{name}", token) for name in ROLES]
    mapped = f"{admin}/users/{account}/role-mappings/clients/{management}"
    held = {role["name"] for role in call("GET", mapped, token)}
    missing = [role for role in roles if role["name"] not in held]
    if missing:
        call("POST", mapped, token, missing)
    extra = [role for role in call("GET", mapped, token) if role["name"] not in ROLES]
    if extra:
        call("DELETE", mapped, token, extra)

    realm = call("GET", admin, token)
    if any(realm.get(key) != value for key, value in SESSION.items()):
        call("PUT", admin, token, SESSION)

    events = call("GET", f"{admin}/events/config", token)
    types = set(events.get("enabledEventTypes") or [])
    if not events.get("eventsEnabled") or "LOGIN" not in types:
        events.update({"eventsEnabled": True, "enabledEventTypes": sorted(types | {"LOGIN"}),
                       "eventsExpiration": events.get("eventsExpiration") or EVENTS_KEPT_SECONDS})
        call("PUT", f"{admin}/events/config", token, events)


if not SECRET:
    sys.exit("USERS_CLIENT_SECRET is empty; run erpctl update")
while True:
    try:
        setup(admin_token())
        break
    except (OSError, ValueError, KeyError, IndexError, StopIteration, urllib.error.HTTPError) as error:
        if time.monotonic() > DEADLINE:
            sys.exit(f"Keycloak user management client not set up: {type(error).__name__}"
                     f"{f' HTTP {error.code}' if isinstance(error, urllib.error.HTTPError) else ''}")
        time.sleep(3)
print(f"Keycloak client {CLIENT} ready with {', '.join(ROLES)}; sessions idle 2 h, max 12 h")
