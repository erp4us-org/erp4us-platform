"""Private Article Documents phase for the quick NovaMotion source Workspace."""

from base64 import b64encode
from hashlib import sha256
import json
from pathlib import Path
import runpy
import secrets
import shutil
import signal
import subprocess
from time import monotonic, sleep

from article_pim import garage_setup, report_images, wait_https
from novamotion_v2 import (
    HERE, HTTPS_ISSUER, LEGACY_ORGANIZATION, REFERENCE_COMPANY, WORKSPACE_HTTPS_PORT, WORKSPACE_ORIGIN,
    prepare_https_identity, prepare_memberships,
)
from workspace_model_fixture import write_json


BACKEND = "167fd072d1d9a66a45126f02c9aa65ccb6281b2d"
UI = "bb333663d0e280d786908181f21d963aaac91754"
STORE_OVERLAY = HERE / "compose.source-documents-store.yaml"
OWNERS = ("master-data", "manufacturing", "procurement", "sales", "inventory")
BUCKET = "article-documents"


def prepare(work, backend, ui, identity, manifest, env):
    from fixture_s3 import CONFIG, IMAGE, REGION
    from identity_fixture import OTHER_TENANT

    # This upstream Docker allowlist predates the new workspace member. Include
    # its manifest and sources for Cargo Chef in this disposable checkout only.
    with (backend / ".dockerignore").open("a", encoding="utf-8") as output:
        output.write("\n!services/documents/\n!services/documents/Cargo.toml\n"
                     "!services/documents/src/\n!services/documents/src/**\n")
    prepare_https_identity(backend, identity)
    prepare_memberships(backend, identity, HTTPS_ISSUER, company_reference=True,
                        company_history=True, source_workspace=True)
    catalog = json.loads(manifest.read_text())
    tenant = catalog["tenant"]
    [neighbor] = [company["organization"] for company in catalog["companies"]
                  if company["prefix"] == REFERENCE_COMPANY]
    users = runpy.run_path(str(backend / "scripts/preview-identity.py"))["USERS"]
    policy_path = identity / "identity-policy.json"
    policy = json.loads(policy_path.read_text())
    for role, extra in (
        ("production", ["master-data.article.rename", "documents.upload"]),
        ("auditor", []),
    ):
        [grant] = [grant for grant in policy["principals"][users[role]]["grants"]
                   if (grant["tenant_id"], grant["organization_id"]) == (tenant, LEGACY_ORGANIZATION)]
        grant["permissions"] += ["documents.document.read", "documents.version.read", *extra]
    write_json(policy_path, policy)
    write_json(work / "documents-scope.json", {
        "tenant": tenant, "organization": LEGACY_ORGANIZATION,
        "otherOrganization": neighbor, "otherTenant": OTHER_TENANT,
    })
    write_json(work / "demo-oidc.json", {
        "workspaceOrigin": WORKSPACE_ORIGIN, "issuer": HTTPS_ISSUER, "clientId": "erp4us-workspace",
    })
    write_json(work / "entity-owners.json", {
        "article": {
            "host": "master-data", "port": 8080, "path": "/v1/articles/{id}",
            "attach_path": "/v1/articles/{id}/document-attach-check",
        },
    })
    (work / "garage.toml").write_text(CONFIG.format(rpc=secrets.token_hex(32), region=REGION))
    return env | {
        "DOCUMENTS_WORK": str(work), "DOCUMENTS_UI_SOURCE": str(ui),
        "DOCUMENTS_BACKEND_REVISION": BACKEND, "DOCUMENTS_UI_REVISION": UI,
        "DOCUMENTS_INIT_SCRIPT": str(HERE / "init-source-documents-db.sh"),
        "DOCUMENTS_HTTPS_CONFIG": str(HERE / "source-documents-nginx.conf"),
        "DOCUMENTS_ROUTES_CONFIG": str(HERE / "source-documents-routes-nginx.conf"),
        "DOCUMENTS_GARAGE_IMAGE": IMAGE, "DOCUMENTS_STORAGE_KEY_ID": "GK" + secrets.token_hex(12),
        "DOCUMENTS_FIXTURE_MONGO_PASSWORD": secrets.token_hex(32),
        "ERP4US_UI_PUBLIC_OIDC_FILE": str(work / "demo-oidc.json"),
        "ERP4US_UI_RUNTIME_IMAGE": f"{env['COMPOSE_PROJECT_NAME']}-workspace",
    }


def https_model(compose, ui):
    return [*compose, "-f", str(HERE / "compose.manual-draft.yaml"),
            "-f", str(ui / "runtime/compose.yaml"), "-f", str(ui / "runtime/compose.oidc.yaml"),
            "-f", str(HERE / "compose.source-documents.yaml")]


def check_networks(compose, env, cwd):
    model = json.loads(subprocess.check_output(
        [*compose, "config", "--format", "json"], cwd=cwd, env=env, timeout=30,
    ))
    services = model["services"]
    ports = sorted(
        (name, port.get("host_ip"), str(port["published"]))
        for name, service in services.items() for port in service.get("ports", [])
    )
    expected = [("preview-identity", "127.0.0.1", "9443"),
                ("workspace-https", "127.0.0.1", str(WORKSPACE_HTTPS_PORT))]
    attachments = {
        network: {name for name, service in services.items() if network in service.get("networks", {})}
        for network in ("ingress", "document-objects")
    }
    if (ports != expected or attachments != {
        "ingress": {"preview-identity", "workspace-https"},
        "document-objects": {"documents", "document-objects"},
    } or set(services["document-objects"]["networks"]) != {"document-objects"}
            or any(not model["networks"][network].get("internal") for network in ("default", "document-objects"))):
        raise RuntimeError("The Documents profile must keep owners, Mongo and Garage private")


def prepare_browser(ui):
    shutil.copyfile(HERE / "source-documents.ts", ui / "tests/platform-source-documents.spec.ts")
    shutil.copyfile(HERE / "source-documents.playwright.ts", ui / "playwright.source-documents.ts")


def rehearse(work, backend, ui, execution, compose, env, artifacts, serve):
    from fixture_s3 import REGION

    identity = Path(env["ERP4US_IDENTITY_DIR"])
    check_networks(compose, env, cwd=backend)
    key = secrets.token_hex(32)
    secret_file = work / "s3-key"
    secret_file.write_text(key + "\n")
    # The temporary parent is private; only the non-root owner mounts the file.
    secret_file.chmod(0o444)

    def run(*args, timeout=180):
        execution.run([*compose, *args], env, timeout=timeout)

    def wait_documents():
        deadline = monotonic() + 90
        while monotonic() < deadline:
            probe = subprocess.run(
                [*compose, "exec", "-T", "workspace-https", "curl", "--noproxy", "*",
                 "--max-time", "3", "-fsS", "-o", "/dev/null", "--write-out", "%{http_code}",
                 "http://documents:8100/health/ready"],
                cwd=backend, env=env, capture_output=True, timeout=10,
            )
            if probe.returncode == 0 and probe.stdout == b"204":
                return
            sleep(1)
        raise RuntimeError("Documents did not become ready with private Mongo and Garage")

    try:
        for service in ("documents", "workspace-ui"):
            run("build", service, timeout=2400)
        run("up", "-d", "--no-build", "preview-identity", "document-objects")
        garage_setup(compose, env, env["DOCUMENTS_STORAGE_KEY_ID"], key, REGION,
                     service="document-objects", bucket=BUCKET, key_name="erp4us-documents", cwd=backend)
        jwks = json.loads(wait_https(identity, HTTPS_ISSUER + "/protocol/openid-connect/certs"))
        if not any(key.get("alg") == "RS256" and key.get("use") == "sig" for key in jwks["keys"]):
            raise RuntimeError("The disposable Keycloak realm returned no RS256 signing key")
        write_json(identity / "issuer-jwks.json", jwks)
        run("up", "--no-build", "--wait", "--wait-timeout", "90", *OWNERS, "workspace-ui")
        run("up", "-d", "--no-build", "documents", "workspace-https")
        wait_documents()
        if b"<app-root" not in wait_https(identity, WORKSPACE_ORIGIN + "/"):
            raise RuntimeError("The HTTPS endpoint did not serve the built Workspace")
        wait_https(identity, WORKSPACE_ORIGIN + "/v1/documents", status=401)
        report_images(execution, compose, env, cwd=backend,
                      services=("documents", "document-objects", "master-data", "mongo",
                                "preview-identity", "workspace-ui", "workspace-https"))

        certificate = identity / "provider/localhost.crt"
        pem = subprocess.check_output(
            ["openssl", "x509", "-in", str(certificate), "-pubkey", "-noout"], timeout=15,
        )
        spki = subprocess.check_output(["openssl", "pkey", "-pubin", "-outform", "DER"], input=pem, timeout=15)
        artifacts = artifacts / "article-documents"
        artifacts.mkdir(parents=True, exist_ok=True)
        browser_env = {
            name: value for name, value in env.items()
            if name not in ("DOCUMENTS_FIXTURE_MONGO_PASSWORD", "DOCUMENTS_STORAGE_KEY_ID")
        } | {
            "DOCUMENTS_TLS_SPKI": b64encode(sha256(spki).digest()).decode(),
            "DOCUMENTS_SCOPE": str(work / "documents-scope.json"),
            "DOCUMENTS_BOOKMARK": str(work / "documents-bookmark"),
            "DOCUMENTS_ARTIFACTS": str(artifacts),
        }

        def browser(phase):
            subprocess.run(
                ["npm", "run", "test:e2e", "--", "--config", "playwright.source-documents.ts", "--grep", phase],
                cwd=ui, env=browser_env, check=True, timeout=180,
            )

        browser("@publish")
        run("restart", "mongo", "document-objects", "documents")
        wait_documents()
        browser("@readback")
        if serve:
            print(f"Workspace: {WORKSPACE_ORIGIN}/local-access (Ctrl-C to tear down).\n"
                  f"Disposable Preview login file: {identity}/credentials.json\n"
                  f"Disposable TLS certificate: {certificate}", flush=True)
            try:
                signal.pause()
            except KeyboardInterrupt:
                pass
    finally:
        run("down", "--volumes", "--remove-orphans")
