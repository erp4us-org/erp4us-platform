"""Idempotently initialise the single-node local Garage store through its admin API.

Same steps as the Backend's integration fixture (layout, bucket, imported key, bucket
grant), then a signed write/read/delete with each key proves the store is usable.
Environment: GARAGE_BUCKETS="bucket=KEY_ID:/path/to/secret ...". Prints no secrets.
"""

from datetime import datetime, timezone
from hashlib import sha256
import hmac
from http.client import HTTPConnection
import json
import os
import sys
from time import monotonic, sleep
from urllib.parse import quote

ADMIN = ("object-storage", 3903)
S3 = ("object-storage", 3900)
REGION = "garage"


def read(path):
    with open(path, encoding="utf-8") as file:
        return file.read().strip()


def request(address, method, path, body=None, headers=None):
    connection = HTTPConnection(*address, timeout=10)
    try:
        connection.request(method, path, body, headers or {})
        response = connection.getresponse()
        return response.status, response.read()
    finally:
        connection.close()


def admin(method, path, body=None, ok=(200,)):
    headers = {"Authorization": f"Bearer {read('/run/erp4us/garage-admin-token')}"}
    if body is not None:
        body = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    status, data = request(ADMIN, method, path, body, headers)
    if status not in ok:
        raise RuntimeError(f"Garage admin {method} {path.split('?')[0]} returned HTTP {status}")
    return status, json.loads(data) if data else None


def signed(method, bucket, key, access_key, secret_key, body=b""):
    now = datetime.now(timezone.utc)
    stamp, day = now.strftime("%Y%m%dT%H%M%SZ"), now.strftime("%Y%m%d")
    digest = sha256(body).hexdigest()
    headers = {"host": f"{S3[0]}:{S3[1]}", "x-amz-content-sha256": digest, "x-amz-date": stamp}
    names = ";".join(sorted(headers))
    path = quote(f"/{bucket}/{key}", safe="/")
    canonical = "\n".join([method, path, "", "".join(f"{k}:{headers[k]}\n" for k in sorted(headers)),
                           names, digest])
    scope = f"{day}/{REGION}/s3/aws4_request"
    to_sign = "\n".join(["AWS4-HMAC-SHA256", stamp, scope, sha256(canonical.encode()).hexdigest()])
    signing = ("AWS4" + secret_key).encode()
    for part in (day, REGION, "s3", "aws4_request"):
        signing = hmac.new(signing, part.encode(), sha256).digest()
    signature = hmac.new(signing, to_sign.encode(), sha256).hexdigest()
    headers["authorization"] = (f"AWS4-HMAC-SHA256 Credential={access_key}/{scope}, "
                                f"SignedHeaders={names}, Signature={signature}")
    return request(S3, method, path, body or None, headers)


def wait(check, what, seconds=60):
    deadline = monotonic() + seconds
    while True:
        try:
            if check():
                return
        except (OSError, RuntimeError, ValueError):
            pass
        if monotonic() > deadline:
            raise RuntimeError(f"Garage did not become {what}")
        sleep(1)


def main():
    buckets = []
    for entry in os.environ["GARAGE_BUCKETS"].split():
        bucket, _, credential = entry.partition("=")
        key_id, _, secret_path = credential.partition(":")
        buckets.append((bucket, key_id, read(secret_path)))

    status = {}
    wait(lambda: status.update(admin("GET", "/v1/status")[1]) or True, "reachable")
    if status["layoutVersion"] == 0:
        admin("POST", "/v1/layout", [{"id": status["node"], "zone": "dc1", "capacity": 10**9, "tags": []}])
        admin("POST", "/v1/layout/apply", {"version": 1})
    wait(lambda: admin("GET", "/v1/health")[1]["status"] == "healthy", "healthy")

    for bucket, key_id, secret in buckets:
        admin("POST", "/v1/key/import", {"accessKeyId": key_id, "secretAccessKey": secret, "name": bucket},
              ok=(200, 409))
        code, info = admin("GET", f"/v1/bucket?globalAlias={quote(bucket)}", ok=(200, 404))
        if code == 404:
            _, info = admin("POST", "/v1/bucket", {"globalAlias": bucket})
        admin("POST", "/v1/bucket/allow", {"bucketId": info["id"], "accessKeyId": key_id,
                                           "permissions": {"read": True, "write": True, "owner": False}})
        probe = ".erp4us-init-probe"

        def round_trip():
            if signed("PUT", bucket, probe, key_id, secret, b"ok")[0] != 200:
                return False
            if signed("GET", bucket, probe, key_id, secret) != (200, b"ok"):
                return False
            return signed("DELETE", bucket, probe, key_id, secret)[0] == 204

        wait(round_trip, f"writable for bucket {bucket}")
        print(f"Object storage bucket ready: {bucket}", flush=True)


if __name__ == "__main__":
    try:
        main()
    except (KeyError, OSError, RuntimeError, ValueError) as error:
        print(f"Object storage initialisation failed: {error}", file=sys.stderr)
        sys.exit(1)
