#!/usr/bin/env python3
"""Review partial alpha intake against downloaded evidence without producing a bundle."""

import argparse
import hashlib
from io import BytesIO
import json
from pathlib import Path
import re
import sys
from zipfile import BadZipFile, ZipFile

from alpha_domain import AUDIENCE, CLIENT, origins
from alpha_product import BACKEND_ROLES, PRODUCT_ROLES, STATIC_INPUTS, STORE_ROLES


ROOT = Path(__file__).resolve().parents[1]
PROFILE = ROOT / "infrastructure/alpha/restricted-compose.json"
INTAKE = ROOT / "infrastructure/alpha/product-intake-94.json"
ALPHA3_INTAKE = INTAKE.with_name("alpha3-intake-169.json")
STORE_REVIEW = INTAKE.with_name("restricted-development-alpha.json")
IDENTITY = "preview-identity"
WORKSPACE = "workspace-ui"
SCOPED_DEMO_REALM = "erp4us-alpha3-demo"
SCOPED_DEMO_PRINCIPAL = "contracts/examples/identity/alpha3-scoped-demo-principal.json"
PACKAGES = {IDENTITY: "preview-keycloak", WORKSPACE: WORKSPACE}
STATEMENTS = {
    "provenance.intoto.json": "https://slsa.dev/provenance/v1",
    "sbom.spdx.intoto.json": "https://spdx.dev/Document",
}


def require(condition, field):
    if not condition:
        raise ValueError(f"Mismatch: {field}")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def checked(data, expected, field):
    require(digest(data) == expected, f"{field} SHA-256")
    return data


def bindings(intake, profile):
    """Map only immutable registry observations to roles in the AI-off profile."""
    require(intake["profile"] == "restricted-ai-off"
            and intake["disposition"] == "partial-review-only", "partial intake disposition")
    published = intake["published"]
    services = profile["services"]
    require({service["image_role"] for service in services.values()} == PRODUCT_ROLES,
            "restricted product roles")
    require(published.keys() == BACKEND_ROLES | PACKAGES.keys(), "published role set")
    require(intake["blocked_roles"].keys() == PRODUCT_ROLES - published.keys(), "blocked role set")
    require(intake["static_inputs"].keys() == STATIC_INPUTS, "static input set")
    require(intake["workspace"]["backend_revision"] == intake["backend"]["revision"],
            "Workspace Backend revision")
    images = {}
    for role, pins in published.items():
        require(all(re.fullmatch(r"sha256:[0-9a-f]{64}", pins[key])
                    for key in ("manifest", "config")), f"{role} digest")
        package = PACKAGES.get(role, f"erp4us-runtime-{role}")
        images[role] = f"ghcr.io/erp4us-org/{package}@{pins['manifest']}"
    return {name: images[spec["image_role"]] for name, spec in services.items()
            if spec["image_role"] in images}


def registry_config(evidence, pins):
    manifest_hash = pins["manifest"].removeprefix("sha256:")
    config_hash = pins["config"].removeprefix("sha256:")
    manifest = json.loads(checked((evidence / manifest_hash).read_bytes(), manifest_hash, "manifest"))
    require(manifest["schemaVersion"] == 2 and "manifests" not in manifest
            and manifest["mediaType"] in ("application/vnd.oci.image.manifest.v1+json",
                                          "application/vnd.docker.distribution.manifest.v2+json")
            and manifest["config"]["digest"] == pins["config"] and manifest["layers"],
            "direct manifest and config binding")
    config = json.loads(checked((evidence / config_hash).read_bytes(), config_hash, "config"))
    require((config["os"], config["architecture"]) == ("linux", "amd64"), "image platform")
    return config


def check_scan(report):
    require(report["Results"], "scan results")
    require(not any(finding.get("FixedVersion") for target in report["Results"]
                    for finding in (target.get("Vulnerabilities") or [])), "fixed-version gate")


def check_subject(statement, kind, manifest):
    require(statement["predicateType"] == STATEMENTS[kind]
            and {subject["digest"]["sha256"] for subject in statement["subject"]}
            == {manifest.removeprefix("sha256:")}, f"{kind} subject")


def check_backend(intake, publication, archive, configs):
    backend = intake["backend"]
    require(publication["disposition"] == "development-backend-ghcr-readback",
            "Backend publication disposition")
    promotion = publication["promotion"]
    require((promotion["repository"], promotion["run_id"], promotion["run_attempt"])
            == ("erp4us-org/erp4us", str(backend["promotion_run"]), str(backend["promotion_attempt"])),
            "Backend promotion identity")
    handoff = json.loads(checked(archive.read("handoff.json"),
                                 publication["handoff_digest"][7:], "handoff"))
    qualification = json.loads(checked(archive.read("qualification.json"),
                                       publication["qualification_digest"][7:], "qualification"))
    require(qualification == publication["qualification"]
            and qualification["handoff_digest"] == publication["handoff_digest"]
            and qualification["workflow_run"] == promotion
            and handoff["artifacts"] == publication["artifacts"], "qualification binding")
    source = handoff["artifacts"]["backend"]["source"]
    require(source == {
        "commit": backend["revision"], "event": "push", "ref": "refs/heads/main",
        "repository": "erp4us-org/erp4us", "run_attempt": "1", "run_id": str(backend["producer_run"]),
    }, "Backend producer identity")
    for role in sorted(BACKEND_ROLES):
        pins = intake["published"][role]
        candidate, = (image for image in handoff["images"] if image["role"] == role)
        published, = (image for image in publication["images"] if image["role"] == role)
        reference = f"ghcr.io/erp4us-org/erp4us-runtime-{role}@{pins['manifest']}"
        readback = {
            "reference": reference, "manifest_digest": pins["manifest"], "config_digest": pins["config"],
        }
        require(candidate["expected_reference"] == reference and not candidate["optional"]
                and candidate["artifact"] == "backend" and candidate["platform"] == "linux/amd64"
                and candidate["manifest_digest"] == pins["manifest"]
                and candidate["config_digest"] == pins["config"]
                and published == {**candidate, "registry_readback": readback}, f"{role} readback")
        path = f"{role}/receipt.json"
        receipt = json.loads(checked(archive.read(f"producer-evidence/{path}"),
                                     candidate["sha256"][path], path))
        require(receipt["source"] == source and receipt["role"] == role
                and receipt["manifest_digest"] == pins["manifest"]
                and receipt["config_digest"] == pins["config"], f"{role} producer receipt")
        for kind in STATEMENTS:
            data = checked(archive.read(f"producer-evidence/{role}/{kind}"),
                           candidate["sha256"][f"{role}/{kind}"], f"{role} {kind}")
            check_subject(json.loads(data), kind, pins["manifest"])
        scan_name = f"{role}.trivy.json"
        report = json.loads(checked(archive.read(scan_name),
                                    qualification["reports"][scan_name][7:], scan_name))
        require(report["Metadata"]["ImageID"] == pins["config"]
                and report["Metadata"]["DiffIDs"] == configs[role]["rootfs"]["diff_ids"],
                f"{role} scan identity")
        check_scan(report)


def check_workspace(intake, archive, config):
    workspace = intake["workspace"]
    require("publication.json" in archive.namelist(), "Workspace immutable publication receipt")
    publication = json.loads(archive.read("publication.json"))
    require(publication["disposition"] == "registry-readback-verified",
            "Workspace publication disposition")
    preflight = json.loads(checked(archive.read("preflight.json"), publication["preflight_sha256"], "preflight"))
    run = f"{workspace['promotion_run']}/attempts/{workspace['promotion_attempt']}"
    require(publication["workflow_sha"] == workspace["promotion_revision"]
            and publication["workflow_run"] ==
            f"https://github.com/erp4us-org/erp4us-ui/actions/runs/{run}", "Workspace promotion identity")
    image = preflight["image"]
    pins = intake["published"][WORKSPACE]
    expected = pins["manifest"], pins["config"]
    require((image["manifest_digest"], image["config_digest"]) == expected
            and (publication["manifest_digest"], publication["config_digest"]) == expected
            and preflight["expected_reference"] == "ghcr.io/erp4us-org/workspace-ui@" + expected[0]
            and publication["reference"] == preflight["expected_reference"]
            and image["platform"] == "linux/amd64", "Workspace candidate identity")
    require(preflight["compatibility_backend"]["commit"] == workspace["backend_revision"]
            and preflight["candidate"]["source"]["commit"] == workspace["revision"]
            and preflight["candidate"]["source"]["run_id"] == str(workspace["compatibility_run"])
            and preflight["quality"]["run_id"] == workspace["quality_run"], "Workspace compatibility")
    for kind in STATEMENTS:
        name = f"runtime/{kind}"
        data = checked(archive.read(name), image["sha256"][name], name)
        check_subject(json.loads(data), kind, pins["manifest"])
    name = "scan/trivy.json"
    report = json.loads(checked(archive.read(name), image["sha256"][name], name))
    require(report["Metadata"]["DiffIDs"] == config["rootfs"]["diff_ids"], "Workspace scan identity")
    check_scan(report)
    return preflight


def check_identity(intake, evidence, config):
    identity = intake["identity"]
    pins = intake["published"][IDENTITY]
    reference = "ghcr.io/erp4us-org/preview-keycloak@" + pins["manifest"]
    identity_pin = json.loads(checked((evidence / "static/infrastructure/preview-identity-image.json").read_bytes(),
                                      identity["backend_pin_sha256"], "Backend identity pin"))
    require(identity_pin["source"] == identity["revision"] and identity_pin["image"] == reference,
            "Backend identity image")
    reviews = {}
    for kind in ("scan", "sbom", "verified_provenance"):
        filename = f"keycloak-{kind.replace('_', '-')}.json"
        reviews[kind] = json.loads(checked((evidence / filename).read_bytes(),
                                           identity[f"{kind}_sha256"], filename))
    scan = reviews["scan"]
    require(scan["ArtifactName"] == reference and scan["Metadata"]["ImageID"] == pins["config"]
            and scan["Metadata"]["DiffIDs"] == config["rootfs"]["diff_ids"], "Keycloak scan identity")
    check_scan(scan)
    locator = f"pkg:oci/preview-keycloak@{pins['manifest']}?arch=amd64&"
    require(any(entry["referenceType"] == "purl" and entry["referenceLocator"].startswith(locator)
                for package in reviews["sbom"]["packages"] if package["name"] == reference
                for entry in package.get("externalRefs", [])), "Keycloak SPDX subject")
    provenance, = reviews["verified_provenance"]
    check_subject(provenance["verificationResult"]["statement"], "provenance.intoto.json", pins["manifest"])


def verify(intake, evidence):
    """The input directory is local, with byte-for-byte copies of pinned evidence."""
    backend = intake["backend"]
    for path, sha256 in intake["static_inputs"].items():
        checked((evidence / "static" / path).read_bytes(), sha256, path)
    lock = checked((evidence / "static/Cargo.lock").read_bytes(), backend["lock_sha256"], "Cargo.lock")
    sdk = backend["sdk_revision"]
    require(f"https://github.com/erp4us-org/erp4us-sdk?rev={sdk}#{sdk}\"".encode() in lock,
            "Backend SDK lock")
    configs = {role: registry_config(evidence, pins) for role, pins in intake["published"].items()}
    check_identity(intake, evidence, configs[IDENTITY])
    for filename, pin in (("backend.zip", backend["publication"]),
                          ("backend-qualification.zip", backend["qualification"]),
                          ("ui-publication.zip", intake["workspace"]["publication"])):
        checked((evidence / filename).read_bytes(), pin["sha256"], filename)
    with ZipFile(evidence / "backend.zip") as receipt, ZipFile(evidence / "backend-qualification.zip") as archive:
        check_backend(intake, json.loads(receipt.read("backend-promotion.json")), archive, configs)
    with ZipFile(evidence / "ui-publication.zip") as archive:
        check_workspace(intake, archive, configs[WORKSPACE])


def check_alpha3_workspace(intake, evidence, profile):
    workspace = intake["workspace"]
    require(workspace["backend_revision"] == intake["backend"]["revision"],
            "Workspace Backend revision")
    config = registry_config(evidence, intake["published"][WORKSPACE])
    runtime = config["config"]
    require(runtime["Labels"]["org.opencontainers.image.revision"] == workspace["revision"],
            "Workspace OCI revision")
    require(runtime["Entrypoint"] == ["nginx"] and runtime["User"] == "101:101"
            and "8080/tcp" in runtime["ExposedPorts"]
            and runtime["Healthcheck"]["Test"] == profile["services"][WORKSPACE]["healthcheck"]["test"],
            "Workspace nginx runtime contract")
    publication = workspace["publication"]
    with ZipFile(BytesIO(checked((evidence / "ui-publication.zip").read_bytes(),
                                 publication["sha256"], "Workspace publication ZIP"))) as archive:
        checked(archive.read("publication.json"), publication["receipt_sha256"], "Workspace receipt")
        review = json.loads(checked(archive.read("review.json"), workspace["review_sha256"],
                                    "Workspace promotion review"))
        preflight = check_workspace(intake, archive, config)
        require(preflight["review_sha256"] == workspace["review_sha256"], "Workspace review binding")
        candidate = preflight["candidate"]
        require(candidate["id"] == review["ui"]["artifact_id"]
                and candidate["digest"] == review["ui"]["artifact_digest"]
                and candidate["source"]["run_attempt"] == str(review["ui"]["run_attempt"])
                and preflight["quality"]["run_attempt"] == review["quality"]["run_attempt"],
                "Workspace reviewed producer and quality attempts")
        for kind in ("runtime", "scan"):
            artifact = preflight["original_artifacts"][kind]
            require(all(artifact[key] == review[kind][key] for key in ("id", "digest")),
                    f"Workspace reviewed {kind} artifact")


def alpha3_operator_plan(profile, observed, stores, principal, parameters):
    """Project the hashed base topology into an unsigned review record, never Compose."""
    workspace_origin, identity_origin, port = parameters
    workspace, identity = origins({"workspace": workspace_origin, "identity": identity_origin})
    require(re.fullmatch(r"[1-9][0-9]{0,4}", port) and int(port) <= 65535, "edge loopback port")
    issuer = f"{identity}/realms/{SCOPED_DEMO_REALM}"
    services = profile["services"]
    one_shots = {
        dependency for spec in services.values()
        for dependency, rule in spec.get("depends_on", {}).items()
        if rule["condition"] == "service_completed_successfully"
    }
    image_pairs = {**observed, **{
        role: {"image": store["image"], "config_digest": store["config_digest"]}
        for role, store in stores.items()
    }}
    return {
        "disposition": "unsigned-review-only",
        "upgrade_paths": [],
        "private_edge": {
            "proposed_tcp_bind": f"127.0.0.1:{port}",
            "container_port": 8443,
            "workspace_upstream": "http://workspace-ui:8080",
            "identity_upstream": "https://preview-identity:8443",
            "image_binding": observed[WORKSPACE],
            "admin_reads": ["GET /v1/admin/application-health", "GET /v1/admin/runtime"],
        },
        "scoped_demo_oidc": {
            "public_config": {"workspaceOrigin": workspace, "issuer": issuer, "clientId": CLIENT},
            "audience": AUDIENCE,
            "callback": f"{workspace}/auth/callback",
            "post_logout": f"{workspace}/local-access",
            "principals": {principal["actor_id"]: principal},
        },
        "base_services": {
            name: {
                **image_pairs[spec["image_role"]],
                "base_command": spec.get("command"),
                "one_shot": name in one_shots,
            }
            for name, spec in services.items()
        },
        "base_store_review_applies_to_candidate": False,
    }


def alpha3_report(intake, evidence, operator_parameters=None):
    require(intake["disposition"] == "partial-review-only" and intake["platform"] == "linux/amd64"
            and intake["upgrade_paths"] == [], "Alpha.3 partial intake")
    backend = intake["backend"]
    publication = backend["publication"]
    with ZipFile(BytesIO(checked((evidence / "backend.zip").read_bytes(),
                                 publication["sha256"], "Backend publication ZIP"))) as archive:
        receipt = json.loads(checked(archive.read("backend-promotion.json"),
                                     publication["receipt_sha256"], "Backend publication receipt"))
    producer = receipt["artifacts"]["backend"]
    require(receipt["disposition"] == "development-backend-ghcr-readback"
            and producer["id"] == backend["producer_artifact"]
            and all(producer["source"][field] == value for field, value in {
                "repository": "erp4us-org/erp4us", "ref": "refs/heads/main", "event": "push",
                "commit": backend["revision"], "run_id": str(backend["producer_run"]),
                "run_attempt": str(backend["producer_attempt"]),
            }.items())
            and receipt["promotion"]["repository"] == "erp4us-org/erp4us"
            and receipt["promotion"]["run_id"] == str(backend["promotion_run"])
            and receipt["promotion"]["run_attempt"] == str(backend["promotion_attempt"]),
            "Alpha.3 Backend producer or promotion")
    published = intake["published"]
    require(published.keys() == BACKEND_ROLES | PACKAGES.keys(), "Alpha.3 observed roles")
    images = {image["role"]: image for image in receipt["images"] if not image["optional"]}
    require(images.keys() == BACKEND_ROLES, "Alpha.3 receipt role set")
    observed = {}
    for role, pins in published.items():
        require(all(re.fullmatch(r"sha256:[0-9a-f]{64}", pins[key])
                    for key in ("manifest", "config")), f"Alpha.3 {role} digest")
        package = PACKAGES.get(role, f"erp4us-runtime-{role}")
        reference = f"ghcr.io/erp4us-org/{package}@{pins['manifest']}"
        if role in BACKEND_ROLES:
            require(images[role]["platform"] == intake["platform"]
                    and images[role]["registry_readback"] == {
                        "reference": reference, "manifest_digest": pins["manifest"],
                        "config_digest": pins["config"],
                    }, f"Alpha.3 {role} registry readback")
        observed[role] = {"image": reference, "config_digest": pins["config"]}

    profile = json.loads(checked(PROFILE.read_bytes(), intake["base_compose_sha256"], "base Compose"))
    stores = json.loads(checked(STORE_REVIEW.read_bytes(), intake["rehearsal_store_review_sha256"],
                               "rehearsal store review"))["stores"]
    require({spec["image_role"] for spec in profile["services"].values()} == PRODUCT_ROLES
             and stores.keys() == STORE_ROLES, "Alpha.3 base topology roles")
    check_alpha3_workspace(intake, evidence, profile)
    require(intake["static_inputs"].keys() == STATIC_INPUTS, "Alpha.3 static input set")
    for path, expected in {
        **intake["static_inputs"], **intake["automation_source_references"],
        "Cargo.lock": backend["lock_sha256"],
        "infrastructure/preview-identity-image.json": intake["identity"]["backend_pin_sha256"],
    }.items():
        checked((evidence / "source" / path).read_bytes(), expected, path)
    principal = checked((evidence / "source" / SCOPED_DEMO_PRINCIPAL).read_bytes(),
                        intake["identity"]["demo_principal_sha256"], SCOPED_DEMO_PRINCIPAL)
    report = {
        "disposition": intake["disposition"],
        "observed_base_services": {
            name: observed[spec["image_role"]] for name, spec in profile["services"].items()
            if spec["image_role"] in observed
        },
        "domain_edge_image_binding": observed[WORKSPACE],
        "rehearsal_store_pins_not_approved_for_install": stores,
    }
    if operator_parameters is not None:
        report["operator_plan"] = alpha3_operator_plan(
            profile, observed, stores, json.loads(principal), operator_parameters)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence-dir", required=True, type=Path)
    parser.add_argument("--alpha3", action="store_true", help="review the partial #169 intake")
    parser.add_argument("--operator-plan", nargs=3, metavar=("WORKSPACE_ORIGIN", "IDENTITY_ORIGIN", "PORT"),
                        help="include unsigned private bindings; requires --alpha3")
    args = parser.parse_args()
    if args.operator_plan and not args.alpha3:
        parser.error("--operator-plan requires --alpha3")
    try:
        if args.alpha3:
            report = alpha3_report(json.loads(ALPHA3_INTAKE.read_bytes()), args.evidence_dir,
                                   args.operator_plan)
        else:
            intake = json.loads(INTAKE.read_bytes())
            services = bindings(intake, json.loads(PROFILE.read_bytes()))
            verify(intake, args.evidence_dir)
            report = {"disposition": intake["disposition"], "observed_service_images": services,
                      "blocked_roles": intake["blocked_roles"]}
    except (OSError, ValueError, KeyError, TypeError, BadZipFile) as error:
        sys.exit(f"Partial alpha intake failed: {error}")
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
