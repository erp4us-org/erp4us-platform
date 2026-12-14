#!/usr/bin/env python3
"""Rehearse the private directory overlay with the pinned Backend owner and Keycloak."""

import argparse
import base64
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import tarfile
import tempfile
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import ProxyHandler, Request, build_opener


BACKEND_SHA = "366a66be9f992b7a0814423adadce677c88dc3e8"
FIXTURE = Path("/probe")
WRONG_AUDIENCE_CLIENT = "wrong-audience-test"


def run(*args, timeout=180, **kwargs):
    return subprocess.run(args, check=True, timeout=timeout, **kwargs)


def token_claims(token):
    payload = token.split(".")[1]
    return json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))


def token(client, issuer, **grant):
    request = Request(issuer + "/protocol/openid-connect/token", data=urlencode(grant).encode())
    with client.open(request, timeout=5) as response:
        return json.load(response)["access_token"]


def verify_client(owner):
    client = owner.keycloak_http(FIXTURE)
    issuer = owner.ISSUER
    with client.open(issuer + "/.well-known/openid-configuration", timeout=5) as response:
        assert json.load(response)["issuer"] == issuer
    password = json.loads((FIXTURE / "passwords.json").read_text())["avery"]
    wrong = token(client, issuer, grant_type="password", client_id=WRONG_AUDIENCE_CLIENT,
                  username="avery", password=password)
    assert token_claims(wrong)["iss"] == issuer
    for path in ("/v1/admin/identity/users", "/v1/session/timing"):
        assert owner.owner_http(path, wrong)[0] == 401

    reader = token(client, issuer, grant_type="client_credentials", client_id=owner.DIRECTORY_CLIENT,
                   client_secret=(FIXTURE / "directory-secret").read_text())
    claims = token_claims(reader)
    admin = f"https://keycloak:8443/admin/realms/{owner.REALM}"
    assert claims["iss"] == issuer and claims["azp"] == owner.DIRECTORY_CLIENT
    audiences = claims.get("aud", [])
    if isinstance(audiences, str):
        audiences = [audiences]
    assert admin in audiences and owner.AUDIENCE not in audiences
    assert "kc-admin-api" in claims["scope"].split()
    # Keycloak 26.8 expands view-users to its read-only query roles.
    assert set(claims["resource_access"]["realm-management"]["roles"]) == {
        "view-users", "query-users", "query-groups",
    }
    assert owner.owner_http("/v1/admin/identity/users", reader)[0] == 401
    headers = {"Authorization": f"Bearer {reader}", "Content-Type": "application/json"}
    user = admin + f"/users/{owner.READER}"
    with client.open(Request(user, headers=headers), timeout=5) as response:
        assert json.load(response)["id"] == owner.READER
    # This request would preserve the existing profile even if erroneously
    # allowed. The service credential must be denied.
    for request in (
        Request(admin + "/clients", headers=headers),
        Request(user, headers=headers, method="PUT", data=b'{"enabled":true}'),
    ):
        try:
            with client.open(request, timeout=5):
                raise AssertionError("Directory credential obtained administrative access")
        except HTTPError as error:
            assert error.code == 403
            error.close()


def probe(action):
    # Reuse the pinned owner's generated grant model and endpoint assertions.
    import identity_directory as owner

    if action == "jwks":
        print(json.dumps(owner.wait_jwks(FIXTURE)))
    elif action == "verify":
        owner.wait_jwks(FIXTURE)
        client = build_opener(ProxyHandler({}))
        deadline = time.monotonic() + 40
        while True:
            try:
                # This endpoint is private but doesn't require a bearer.
                with client.open(owner.OWNER + "/health/ready", timeout=3) as reply:
                    assert reply.status == 204
                break
            except (URLError, TimeoutError):
                if time.monotonic() >= deadline:
                    raise RuntimeError("Master Data did not become ready") from None
                time.sleep(1)
        verify_client(owner)
        owner.verify(FIXTURE)
    elif action == "outage":
        bearer = (FIXTURE / "admin-bearer").read_text()
        assert owner.owner_http("/v1/admin/identity/users", bearer)[0] == 503


def stage(compose, work, files):
    def metadata(entry, uid, mode):
        entry.uid = entry.gid = uid
        entry.uname = entry.gname = ""
        entry.mode = mode
        return entry

    data = work / "staging.tar"
    with tarfile.open(data, "w") as archive:
        for path, target, uid, mode in files:
            archive.add(path, arcname=target, recursive=False,
                        filter=lambda entry: metadata(entry, uid, mode))
    with data.open("rb") as stream:
        run(*compose, "run", "--rm", "-T", "--no-deps", "--pull", "never", "stage", stdin=stream)
    data.unlink()


def rehearse(work, owner_checkout, binary):
    root = Path(__file__).resolve().parents[2]
    project = os.environ["COMPOSE_PROJECT_NAME"]
    # Refuse to stage into or tear down an existing Compose installation.
    for resource, flags in (("container", ["--all"]), ("network", []), ("volume", [])):
        existing = subprocess.check_output(
            ["docker", resource, "ls", "--quiet", *flags,
             "--filter", f"label=com.docker.compose.project={project}"],
            timeout=10,
        )
        if existing.strip():
            raise RuntimeError("The disposable Compose project must be empty")
    if subprocess.check_output(
        ["docker", "volume", "ls", "--quiet", "--filter", f"name=^{project}_"], timeout=10,
    ).strip():
        raise RuntimeError("An existing named volume conflicts with the disposable project")
    if subprocess.check_output(["git", "-C", owner_checkout, "rev-parse", "HEAD"], text=True).strip() != BACKEND_SHA:
        raise ValueError(f"Use the exact Backend owner revision {BACKEND_SHA}")
    upstream = owner_checkout / "tests" / "integration"
    inputs = work / "inputs"
    run(sys.executable, "-B", upstream / "identity_directory.py", "prepare", inputs)
    realm_path = inputs / "realm.json"
    realm = json.loads(realm_path.read_text())
    reader, bearer_client = realm["clients"]
    reader["fullScopeAllowed"] = False
    realm["clientScopeMappings"] = {"realm-management": [
        {"client": reader["clientId"], "roles": ["view-users"]},
    ]}
    realm["clients"].append({
        **bearer_client, "clientId": WRONG_AUDIENCE_CLIENT, "protocolMappers": [],
    })
    realm_path.write_text(json.dumps(realm))

    # Keep the trust anchor distinct from the server leaf. Only Keycloak
    # receives the leaf key, and the fixture CA key stays on the host.
    run("openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
        "-subj", "/CN=Directory proof CA", "-addext", "basicConstraints=critical,CA:TRUE",
        "-addext", "keyUsage=critical,keyCertSign,cRLSign",
        "-keyout", inputs / "ca.key", "-out", inputs / "ca.crt", stderr=subprocess.DEVNULL)
    run("openssl", "req", "-new", "-newkey", "rsa:2048", "-nodes", "-subj", "/CN=keycloak",
        "-keyout", inputs / "server.key", "-out", inputs / "server.csr", stderr=subprocess.DEVNULL)
    extensions = inputs / "leaf-extensions"
    extensions.write_text(
        "basicConstraints=critical,CA:FALSE\n"
        "keyUsage=critical,digitalSignature,keyEncipherment\n"
        "extendedKeyUsage=serverAuth\n"
        "subjectAltName=DNS:keycloak\n"
    )
    run("openssl", "x509", "-req", "-in", inputs / "server.csr", "-days", "1",
        "-CA", inputs / "ca.crt", "-CAkey", inputs / "ca.key", "-CAcreateserial",
        "-extfile", extensions, "-out", inputs / "server.crt", stderr=subprocess.DEVNULL)
    env_file = work / "compose.env"
    env_file.write_text(
        f"DEV_MONGO_ROOT_PASSWORD={secrets.token_hex(24)}\n"
        f"DEV_MASTER_DATA_PASSWORD={secrets.token_hex(24)}\n"
        f"ERP4US_KEYCLOAK_DIRECTORY_CLIENT_ID={reader['clientId']}\n"
        # The proof overlay supplies the pinned native runner instead.
        "ERP4US_MASTER_DATA_IMAGE=private-directory-owner-proof\n"
    )
    base = ("docker", "compose", "--env-file", env_file, "--project-directory", root,
            "-f", root / "infrastructure/compose/legacy/compose.yaml",
            "-f", root / "infrastructure/compose/legacy/compose.private-identity-directory.yaml",
            "-f", root / "tests/integration/compose.private-identity-directory.yaml")
    scripts = root / "infrastructure" / "compose"
    files = [
        (realm_path, f"keycloak/{realm['realm']}-realm.json", 1000, 0o400),
        (inputs / "server.key", "keycloak/server.key", 1000, 0o400),
        (inputs / "server.crt", "keycloak/server.crt", 1000, 0o400),
        (inputs / "ca.crt", "owner/ca.pem", 10001, 0o400),
        (inputs / "ca.crt", "probe/ca.crt", 10001, 0o400),
        (inputs / "policy.json", "owner/identity-policy.json", 10001, 0o400),
        (inputs / "directory-secret", "owner/client-secret", 10001, 0o400),
        (inputs / "directory-secret", "probe/directory-secret", 10001, 0o400),
        (inputs / "passwords.json", "probe/passwords.json", 10001, 0o400),
        (inputs / "scope-names.json", "owner/scope-names.json", 10001, 0o400),
        (binary, "owner-bin/master-data", 10001, 0o500),
        (Path(__file__), "probe/private_identity_directory.py", 10001, 0o400),
        (upstream / "identity_directory.py", "probe/identity_directory.py", 10001, 0o400),
        (upstream / "identity_fixture.py", "probe/identity_fixture.py", 10001, 0o400),
        (scripts / "start-mongo.sh", "mongo/start-mongo", 0, 0o444),
        (scripts / "init-replica-set.sh", "mongo/init-replica-set", 0, 0o444),
        (scripts / "init-master-data.sh", "mongo/init-master-data.sh", 0, 0o444),
    ]
    up = (*base, "up", "-d", "--no-build", "--pull", "never")
    check = (*base, "run", "--rm", "-T", "--no-deps", "--pull", "never", "probe")
    try:
        run(*base, "config", "--quiet")
        run(*base, "pull", "mongo", "keycloak", "probe")
        stage(base, work, files)
        # Compose named volumes are root-owned by default. Only the probe
        # writes its own short-lived synthetic bearer.
        run(*base, "run", "--rm", "-T", "--no-deps", "--pull", "never",
            "--entrypoint", "chown", "stage", "10001:10001", "/inputs/probe")
        run(*up, "keycloak")
        jwks = work / "jwks.json"
        with jwks.open("wb") as stream:
            run(*check, "jwks", stdout=stream)
        stage(base, work, [(jwks, "owner/issuer-jwks.json", 10001, 0o400)])
        run(*up, "master-data")
        for service in ("master-data", "keycloak", "mongo"):
            container = subprocess.check_output([*base, "ps", "-q", service], text=True).strip()
            ports = subprocess.check_output(
                ["docker", "inspect", "--format", "{{json .HostConfig.PortBindings}}", container],
                text=True,
            )
            assert not json.loads(ports)
        run(*check, "verify", timeout=230)
        run(*base, "stop", "keycloak")
        run(*check, "outage")
        run(*base, "start", "keycloak")
        run(*check, "verify", timeout=230)
    finally:
        run(*base, "down", "--volumes", "--remove-orphans")
    print("Private directory, provider credential limits, ingress, outage and recovery verified")


if __name__ == "__main__":
    os.umask(0o077)
    if len(sys.argv) == 2 and sys.argv[1] in {"jwks", "verify", "outage"}:
        probe(sys.argv[1])
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("--backend-checkout", type=Path, required=True)
        parser.add_argument("--master-data", type=Path, required=True,
                            help="native Master Data binary built with --locked from the pinned checkout")
        args = parser.parse_args()
        project = os.environ.get("COMPOSE_PROJECT_NAME", "")
        if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,62}", project) or project in {"erp4us", "erp4us-preview"}:
            parser.error("Use the assigned disposable COMPOSE_PROJECT_NAME")
        with tempfile.TemporaryDirectory(prefix="private-identity-directory-") as directory:
            rehearse(Path(directory), args.backend_checkout.resolve(), args.master_data.resolve())
