"""Copy the realm's public signing keys from Keycloak into the shared JWKS file.

The owners verify access tokens offline against this file and re-read it when a token
names an unknown key, so running this again after a key rotation is enough.
Environment: KEYCLOAK_CERTS (URL), JWKS_FILE (output path). Prints no key material.
"""

import json
import os
import sys
import time
import urllib.request

URL = os.environ["KEYCLOAK_CERTS"]
TARGET = os.environ["JWKS_FILE"]
DEADLINE = time.monotonic() + int(os.environ.get("WAIT_SECONDS", "300"))


def signing_keys():
    with urllib.request.urlopen(URL, timeout=5) as response:
        data = json.load(response)
    keys = [key for key in data.get("keys", [])
            if key.get("kty") == "RSA" and key.get("alg") == "RS256" and key.get("use") == "sig"
            and key.get("kid")]
    return {"keys": keys} if keys else None


while True:
    try:
        jwks = signing_keys()
    except (OSError, ValueError):
        jwks = None
    if jwks:
        break
    if time.monotonic() > DEADLINE:
        sys.exit("Keycloak published no RS256 signing key for the realm")
    time.sleep(2)

pending = TARGET + ".new"
with open(pending, "w", encoding="utf-8") as file:
    json.dump(jwks, file)
os.chmod(pending, 0o644)
os.replace(pending, TARGET)
print(f"Published {len(jwks['keys'])} realm signing key(s) to the owners")
