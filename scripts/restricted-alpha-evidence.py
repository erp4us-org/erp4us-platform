#!/usr/bin/env python3
"""Reproduce the restricted alpha's public metadata and scan evidence; no images are run."""

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import subprocess
import tarfile
import tomllib
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener, urlopen
from zipfile import ZipFile

from alpha_product import PRODUCT_ROLES, STORE_ROLES, alpha2_intake

ROOT = Path(__file__).resolve().parents[1]
PLAN = runpy.run_path(str(ROOT / "scripts/plan-alpha-candidate.py"))
PUBLICATIONS = ROOT / "infrastructure/alpha/product-intake-94.json"
RISK = PUBLICATIONS.with_name("restricted-development-alpha.json")
TRIVY = "0.76.2"
TOOL_HASH = "bc0fc726e017b8927a62b2d3531d7a84ee01769daf5c99ed866dced54089fdbf"
DB = "mirror.gcr.io/aquasec/trivy-db@sha256:bdfb9e33927f1f67faa84b2cc94bd16023a80f829a9feef1733d3888aee5ae21"
DB_HASH = "ca3f53f24816cbbb815e3c8422463a17df32759d0b8095279eb9206428ddd91e"
MANIFEST_TYPES = (
    "application/vnd.oci.image.manifest.v1+json",
    "application/vnd.docker.distribution.manifest.v2+json",
)


class AnonymousRedirect(HTTPRedirectHandler):
    """Keep the public, repository-scoped token on its original registry."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        redirected = super().redirect_request(req, fp, code, msg, headers, newurl)
        if redirected is not None:
            redirected.remove_header("Authorization")
        return redirected


def get(url, limit, headers=None):
    with urlopen(Request(url, headers=headers or {}), timeout=45) as response:
        body = response.read(limit + 1)
    if not body or len(body) > limit:
        raise ValueError("empty or oversized public input")
    return body


def checked(data, expected):
    if hashlib.sha256(data).hexdigest() != expected.removeprefix("sha256:"):
        raise ValueError("public input digest mismatch")
    return data


def stage_workspace_receipt(receipt, out, intake):
    with receipt.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != intake["publication"]["zip_sha256"]:
            raise ValueError("Alpha.2 Workspace receipt ZIP digest mismatch")
        stream.seek(0)
        with ZipFile(stream) as archive:
            for name, field in (
                ("runtime/provenance.intoto.json", "provenance_sha256"),
                ("runtime/sbom.spdx.intoto.json", "sbom_sha256"),
                ("scan/trivy.json", "scan_sha256"),
            ):
                digest = intake["workspace"][field]
                member = archive.getinfo(name)
                if member.file_size > PLAN["ARTIFACT_LIMIT"]:
                    raise ValueError("oversized Workspace evidence")
                (out / digest).write_bytes(checked(archive.read(member), digest))


def registry_pair(out, image, config):
    host, name = image.split("/", 1)
    repo, digest = name.split("@")
    registry = "registry-1.docker.io" if host == "docker.io" else host
    auth = "https://auth.docker.io/token" if host == "docker.io" else "https://ghcr.io/token"
    query = urlencode({"service": "registry.docker.io" if host == "docker.io" else "ghcr.io",
                       "scope": f"repository:{repo}:pull"})
    # Public anonymous pull scope; no client configuration or login.
    bearer = json.loads(get(f"{auth}?{query}", 64 * 1024))["token"]
    headers = {"Authorization": f"Bearer {bearer}", "Accept": ", ".join(MANIFEST_TYPES)}
    opener = build_opener(AnonymousRedirect)
    for kind, subject in (("manifests", digest), ("blobs", config)):
        url = f"https://{registry}/v2/{repo}/{kind}/{subject}"
        with opener.open(Request(url, headers=headers), timeout=45) as response:
            data = response.read(PLAN["DOCUMENT_LIMIT"] + 1)
        if len(data) > PLAN["DOCUMENT_LIMIT"]:
            raise ValueError("oversized registry document")
        (out / subject[7:]).write_bytes(checked(data, subject))
    if PLAN["check_platform_manifest"](out, digest) != config:
        raise ValueError("registry manifest does not reference the expected config")


def run_trivy(work, image, result):
    tool = work / "trivy"
    cache = work / "cache"
    config = work / "anonymous-docker"
    env = {"PATH": os.environ["PATH"], "HOME": str(work), "DOCKER_CONFIG": str(config)}
    flags = [tool, "--cache-dir", cache, "--timeout", "8m", "image", "--skip-version-check"]
    if not tool.exists():
        config.mkdir()
        archive = work / "trivy.tgz"
        url = f"https://github.com/aquasecurity/trivy/releases/download/v{TRIVY}/trivy_{TRIVY}_Linux-64bit.tar.gz"
        archive.write_bytes(checked(get(url, 100 * 1024 * 1024), TOOL_HASH))
        with tarfile.open(archive, "r:gz") as payload:
            member = payload.getmember("trivy")
            if not member.isfile() or member.size > 256 * 1024 * 1024:
                raise ValueError("unexpected Trivy archive member")
            payload.extract(member, work, filter="data")
        subprocess.run([*flags, "--db-repository", DB, "--download-db-only", "--no-progress"],
                       env=env, check=True, timeout=360)
    if PLAN["digest_file"](cache / "db/trivy.db", 3 * 1024 * 1024 * 1024) != DB_HASH:
        raise ValueError("Trivy database digest mismatch")
    subprocess.run([*flags, "--skip-db-update", "--image-src", "remote", "--platform",
                    "linux/amd64", "--scanners", "vuln", "--severity", "HIGH,CRITICAL",
                    "--format", "json", "--output", result, image], env=env, check=True, timeout=520)


def owner_inputs(published, out, platform_sha, candidate):
    backend = published["backend"]["revision"]
    ui = published["workspace"]["revision"]
    sources = {}

    def source(repo, revision, path):
        body = get(f"https://raw.githubusercontent.com/erp4us-org/{repo}/{revision}/{path}", 1024 * 1024)
        sources[f"{repo}@{revision}/{path}"] = hashlib.sha256(body).hexdigest()
        return body

    for path, digest in published["static_inputs"].items():
        target = out / "static" / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(checked(source("erp4us", backend, path), digest))
    versions = {
        role: tomllib.loads(source("erp4us", backend, f"services/{role}/Cargo.toml").decode())["package"]["version"]
        for role in PRODUCT_ROLES - STORE_ROLES - {"workspace-ui", "preview-identity"}
    }
    versions["workspace-ui"] = json.loads(source("erp4us-ui", ui, "package.json"))["version"]
    identity = PLAN["registry_document"](out, published["published"]["preview-identity"]["config"])
    versions["preview-identity"] = identity["config"]["Labels"]["org.opencontainers.image.version"]
    protocols = []
    for name in ("master-data-v1", "manufacturing-v1", "inventory-v1", "sales-v1",
                 "procurement-v1", "procurement-v2", "diagnostics-v1"):
        definition = source("erp4us", backend, f"contracts/openapi/{name}.yaml")
        version, = re.findall(rb"^  version: ([0-9.]+)$", definition, re.M)
        protocols.append({"component": name, "version": version.decode()})
    wire = source("erp4us", backend, "services/procurement/src/material_plan.rs")
    version, = re.findall(rb'const SCHEMA_VERSION: &\'static str = "([0-9.]+)";', wire)
    protocols.append({"component": "procurement-material-plan-event", "version": version.decode()})
    schemas = []
    for name, path in (("sales-order", "sales/src/store.rs"),
                       ("master-data-partner", "master-data/src/partners.rs"),
                       ("procurement-manual-draft", "procurement/src/manual_drafts/store.rs")):
        definition = source("erp4us", backend, f"services/{path}")
        version, = re.findall(rb"^ *(?:const SCHEMA_VERSION: i32 = |schema_version: )([1-9][0-9]*)[,;]$",
                              definition, re.M)
        schemas.append({"component": name, "version": version.decode() + ".0.0"})
    for path in ("services/master-data/src/partners.rs", "services/manufacturing/src/main.rs",
                 "services/inventory/src/preview.rs"):
        source("erp4us", backend, path)
    dataset = json.loads(source("erp4us", backend, "tests/integration/fixtures/novamotion/v1/scenario.json"))
    return {
        "platform_version": f"0.1.0-alpha.{candidate}", "git_commit": platform_sha,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "database_schemas": schemas, "protocol_versions": protocols,
        "demo_dataset_version": f"{dataset['version']}.0.0", "min_erpctl_version": "0.1.0",
        "release_notes": "Disposable restricted-development-alpha; NovaMotion v1 reference scenario, "
                         "the profile stages only the three default seed jobs; clean install only.",
        "published_service_versions": versions,
    }, sources


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--platform-sha", required=True)
    parser.add_argument("--candidate", type=int, required=True)
    parser.add_argument("--alpha2-receipt", type=Path, help="verified Alpha.2 Workspace publication ZIP")
    args = parser.parse_args()
    if (args.candidate < 1 or not re.fullmatch(r"[a-f0-9]{40}", args.platform_sha)
            or subprocess.check_output(["git", "-C", ROOT, "rev-parse", "HEAD"], text=True).strip()
            != args.platform_sha):
        parser.error("exact checked-out Platform SHA and positive candidate number required")
    if args.alpha2_receipt and args.candidate != 2:
        parser.error("--alpha2-receipt requires --candidate 2")
    args.out.mkdir(mode=0o700)
    published = json.loads(PUBLICATIONS.read_bytes())
    risk_data = RISK.read_bytes()
    risk = json.loads(risk_data)
    checked(PUBLICATIONS.read_bytes(), risk["publications_sha256"])
    if args.alpha2_receipt:
        intake, published, risk = alpha2_intake()
        stage_workspace_receipt(args.alpha2_receipt, args.out, intake)
        published["workspace"] = intake["workspace"]
        published["published"]["workspace-ui"] = intake["workspace"]
    subjects = {}
    for role, pins in published["published"].items():
        package = {"workspace-ui": "workspace-ui", "preview-identity": "preview-keycloak"}.get(
            role, f"erp4us-runtime-{role}")
        subjects[role] = {"image": f"ghcr.io/erp4us-org/{package}@{pins['manifest']}",
                          "config_digest": pins["config"]}
    subjects.update(risk["stores"])
    for entry in subjects.values():
        registry_pair(args.out, entry["image"], entry["config_digest"])
    release, sources = owner_inputs(published, args.out, args.platform_sha, args.candidate)
    release_data = PLAN["json_bytes"](release)
    (args.out / "release-metadata.json").write_bytes(release_data)
    work = args.out.parent / f".{args.out.name}-scanner"
    work.mkdir(mode=0o700)
    scans = {}
    for role, store in risk["stores"].items():
        scan = args.out / f"{role}.json"
        run_trivy(work, store["image"], scan)
        config = PLAN["registry_document"](args.out, store["config_digest"])
        scans[role] = {"raw_sha256": PLAN["store_scan"](scan, store, config),
                       "reviewed_sha256": store["scan_sha256"]}
    (args.out / "evidence-index.json").write_bytes(PLAN["json_bytes"]({
        "scope": "public-registry-metadata-and-remote-scan-only",
        "platform_sha": args.platform_sha, "risk_review_sha256": hashlib.sha256(risk_data).hexdigest(),
        "release_metadata_sha256": hashlib.sha256(release_data).hexdigest(),
        "trivy": TRIVY, "trivy_archive_sha256": TOOL_HASH, "db": DB, "db_sha256": DB_HASH,
        "images": subjects, "owner_inputs": sources, "scans": scans,
    }))


if __name__ == "__main__":
    main()
