#!/usr/bin/env python3
"""Assemble unsigned alpha inputs from a pinned, independently reviewed intake."""

import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from zipfile import BadZipFile

import alpha3_candidate as alpha3
from alpha_domain import (ALPHA3_PRIVATE, DOMAIN_ALPHA, DOMAIN_PRIVATE, DOMAIN_PROFILES,
                           configure_model, edge_config)
from alpha_product import (BACKEND_ROLES, PRODUCT_ROLES, RESTRICTED_DEVELOPMENT_ALPHA,
                           STATIC_INPUTS, STORE_ROLES, alpha2_intake)
from candidate_receipts import (Archive, InvalidReceipt, backend_receipt, check_identity_evidence,
                                timestamp, unique_object, workspace_receipt)


PROFILE = Path(__file__).resolve().parents[1] / "infrastructure/alpha/restricted-compose.json"
PUBLICATIONS = PROFILE.with_name("product-intake-94.json")
HEX = r"[0-9a-f]{64}"
PART = r"[a-z0-9]+"
HOST_PART = rf"{PART}(?:-{PART})*"
PATH_PART = rf"{PART}(?:[._-]{PART})*"
SOURCE = rf"github\.com/{PATH_PART}/{PATH_PART}"
REFERENCE = rf"({HOST_PART}(?:\.{HOST_PART})+(?::[0-9]{{1,5}})?/{PATH_PART}(?:/{PATH_PART})*)@(sha256:{HEX})"
NUMBER = r"0|[1-9][0-9]{0,19}"
VERSION = (rf"({NUMBER})\.({NUMBER})\.({NUMBER})"
           r"(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?")
EVIDENCE = ("provenance_sha256", "sbom_sha256", "scan_sha256")
DOCUMENT_LIMIT = 1024 * 1024
ARTIFACT_LIMIT = 128 * DOCUMENT_LIMIT


class InvalidIntake(ValueError):
    """Public error message containing no input values."""


def require(condition, field):
    if not condition:
        raise InvalidIntake(field)


def read_document(path):
    with path.open("rb") as stream:
        data = stream.read(DOCUMENT_LIMIT + 1)
    require(len(data) <= DOCUMENT_LIMIT, "JSON document size")
    return data


def digest_file(path, limit=ARTIFACT_LIMIT):
    require(path.is_file() and not path.is_symlink(), "missing regular evidence file or erpctl")
    with path.open("rb") as stream:
        digest = hashlib.sha256()
        size = 0
        while chunk := stream.read(DOCUMENT_LIMIT):
            size += len(chunk)
            require(size <= limit, "evidence file or erpctl size")
            digest.update(chunk)
    require(size != 0, "empty evidence file or erpctl")
    return digest.hexdigest()


def fields(obj, *names):
    require(isinstance(obj, dict) and obj.keys() == set(names), "unexpected or missing intake fields")


def matches(pattern, value):
    return isinstance(value, str) and re.fullmatch(pattern, value)


def positive_int(value, bits):
    return type(value) is int and 0 < value < 2**bits


def valid_version(value):
    match = matches(VERSION, value)
    if not match or any(int(part) >= 2**64 for part in match.groups()[:3]):
        return False
    return not any(part.isdigit() and len(part) > 1 and part.startswith("0")
                   for part in (match[4] or "").split("."))


def json_bytes(value):
    return (json.dumps(value, indent=2, sort_keys=True) + "\n").encode()


def check_run_receipt(run, evidence_dir):
    digest = run["run_sha256"]
    require(matches(HEX, digest), "run receipt digest")
    path = evidence_dir / digest
    require(path.is_file() and not path.is_symlink(), "missing regular run receipt")
    data = read_document(path)
    require(hashlib.sha256(data).hexdigest() == digest, "run receipt SHA-256 mismatch")
    receipt = json.loads(data, object_pairs_hook=unique_object)
    require(isinstance(receipt, dict), "run receipt format")
    repository = run["source_repository"].removeprefix("github.com/").lower()
    for key in ("repository", "head_repository"):
        owner = receipt.get(key)
        require(isinstance(owner, dict) and isinstance(owner.get("full_name"), str)
                and owner["full_name"].lower() == repository, "run receipt repository")
    expected = {
        "id": run["run_id"], "run_attempt": run["run_attempt"], "path": run["workflow"],
        "head_sha": run["source_revision"], "head_branch": run["source_branch"],
        "status": "completed", "conclusion": "success",
    }
    require(all(type(receipt.get(key)) is type(value) and receipt[key] == value
                for key, value in expected.items())
            and receipt.get("event") in ("push", "workflow_dispatch"), "run receipt identity or result")


def registry_document(evidence_dir, digest):
    require(isinstance(digest, str) and digest.startswith("sha256:")
            and matches(HEX, digest[7:]), "registry document digest")
    path = evidence_dir / digest[7:]
    require(path.is_file() and not path.is_symlink(), "missing regular registry document")
    data = read_document(path)
    require(hashlib.sha256(data).hexdigest() == digest[7:], "registry document SHA-256 mismatch")
    document = json.loads(data, object_pairs_hook=unique_object)
    require(isinstance(document, dict), "registry document format")
    return document


def check_platform_manifest(evidence_dir, digest):
    manifest = registry_document(evidence_dir, digest)
    descriptor = manifest.get("config")
    require(type(manifest.get("schemaVersion")) is int and manifest["schemaVersion"] == 2
            and manifest.get("mediaType") in (
                "application/vnd.oci.image.manifest.v1+json",
                "application/vnd.docker.distribution.manifest.v2+json",
            ) and "manifests" not in manifest
            and isinstance(descriptor, dict) and isinstance(manifest.get("layers"), list),
            "expected a direct runtime manifest")
    config = registry_document(evidence_dir, descriptor.get("digest"))
    require(config.get("os") == "linux" and config.get("architecture") == "amd64",
            "runtime config platform")
    return descriptor["digest"]


def product_contract(review, evidence_dir):
    fields(review, "schema_version", "runs", "product")
    product = review["product"]
    fields(product, "profile", "release", "compatibility", "static_inputs")
    require(product["profile"] == "restricted-ai-off", "product profile")
    release = product["release"]
    fields(release, "platform_version", "git_commit", "created_at", "database_schemas",
           "protocol_versions", "demo_dataset_version", "min_erpctl_version", "release_notes")
    require(valid_version(release["demo_dataset_version"]), "product dataset version")
    compatibility = product["compatibility"]
    revisions = ("backend_revision", "ui_revision", "ui_backend_revision", "sdk_revision")
    fields(compatibility, *revisions, "migration", "migrations_sha256")
    require(all(matches(r"[0-9a-f]{40}", compatibility[key]) for key in revisions)
            and compatibility["backend_revision"] == compatibility["ui_backend_revision"]
            and compatibility["migration"] == "clean-install-only", "product compatibility pins")
    inputs = product["static_inputs"]
    fields(inputs, *STATIC_INPUTS)
    for digest in (compatibility["migrations_sha256"], *inputs.values()):
        require(matches(HEX, digest) and digest_file(evidence_dir / digest) == digest,
                "product migration or static input evidence")
    return product


def check_product_component(product, run, component, config_digest):
    role = component["role"]
    owner = run["source_repository"]
    revision = run["source_revision"]
    compatibility = product["compatibility"]
    image = component["image"]
    require(component["config_digest"] == config_digest, "product image config digest")
    if role in BACKEND_ROLES:
        require(owner == "github.com/erp4us-org/erp4us"
                and revision == compatibility["backend_revision"]
                and image.startswith(f"ghcr.io/erp4us-org/erp4us-runtime-{role}@"),
                "Backend product owner or pin")
    elif role == "workspace-ui":
        require(owner == "github.com/erp4us-org/erp4us-ui"
                and revision == compatibility["ui_revision"]
                and image.startswith("ghcr.io/erp4us-org/workspace-ui@"), "UI product owner or pin")
    elif role == "preview-identity":
        require(owner == "github.com/erp4us-org/erp4us"
                and image.startswith("ghcr.io/erp4us-org/preview-keycloak@"),
                "Preview identity product owner")
    else:
        require(image.startswith(f"docker.io/library/{role}@"), "official store image")


def read_review(document, pin, evidence_dir, required_roles):
    require(matches(HEX, pin) and hashlib.sha256(document).hexdigest() == pin, "review SHA-256")
    review = json.loads(document, object_pairs_hook=unique_object)
    require(isinstance(review, dict) and type(review.get("schema_version")) is int
            and review["schema_version"] in (1, 2), "review schema")
    product = None
    if review["schema_version"] == 2:
        require(required_roles == PRODUCT_ROLES, "product image roles")
        product = product_contract(review, evidence_dir)
    else:
        fields(review, "schema_version", "runs")
    require(isinstance(review["runs"], list) and review["runs"], "producer runs")
    seen_runs = set()
    checked_artifacts = set()
    checked_manifests = {}
    components = {}
    for run in review["runs"]:
        fields(run, "source_repository", "source_revision", "workflow", "run_id",
               "run_attempt", "source_branch", "run_sha256", "components")
        run_metadata = {key: value for key, value in run.items()
                        if key not in ("source_branch", "run_sha256", "components")}
        require(matches(SOURCE, run["source_repository"])
                and matches(r"[0-9a-f]{40}", run["source_revision"])
                and matches(r"\.github/workflows/[A-Za-z0-9_-]+\.ya?ml", run["workflow"])
                and positive_int(run["run_id"], 64) and positive_int(run["run_attempt"], 32)
                and matches(r"[A-Za-z0-9_-]+(?:/[A-Za-z0-9_.-]+)*", run["source_branch"]),
                "producer run identity")
        run_key = (run["source_repository"].lower(), run["run_id"])
        require(run_key not in seen_runs, "duplicate producer run")
        seen_runs.add(run_key)
        check_run_receipt(run, evidence_dir)
        require(isinstance(run["components"], list) and run["components"], "run components")
        for component in run["components"]:
            evidence_fields = EVIDENCE if product is None else (*EVIDENCE, "publication_sha256")
            fields(component, "role", "service_version", "image", "platform", "kind", *evidence_fields,
                   *(("config_digest",) if product is not None else ()))
            role = component["role"]
            require(isinstance(role, str) and role in required_roles and role not in components,
                    "unexpected or duplicate image role")
            require(component["kind"] == "registry_manifest" and component["platform"] == "linux/amd64",
                    "producer must supply a direct linux/amd64 registry manifest")
            reference = matches(REFERENCE, component["image"])
            require(reference and len(reference[1]) <= 255, "immutable registry reference")
            registry = reference[1].split("/", 1)[0]
            require(":" not in registry or 0 < int(registry.split(":")[1]) <= 65535, "registry port")
            if reference[2] not in checked_manifests:
                checked_manifests[reference[2]] = check_platform_manifest(evidence_dir, reference[2])
            if product is not None:
                check_product_component(product, run, component, checked_manifests[reference[2]])
            require(valid_version(component["service_version"]), "component version")
            for kind in evidence_fields:
                digest = component[kind]
                require(matches(HEX, digest), "evidence digest")
                if digest not in checked_artifacts:
                    require(digest_file(evidence_dir / digest) == digest, "evidence SHA-256 mismatch")
                    checked_artifacts.add(digest)
            image = {
                "service": role, "service_version": component["service_version"],
                "repository": reference[1], "digest": reference[2],
            }
            producer = {
                **run_metadata, "image_role": role, "image": reference[0],
                "evidence": {"kind": "candidate", "run_sha256": run["run_sha256"],
                             **{kind: component[kind] for kind in EVIDENCE}},
            }
            components[role] = (image, producer)
    require(components.keys() == required_roles, "incomplete image roles")
    return components, product


def plan(review, pin, evidence_dir, erpctl, minimum_free_bytes):
    profile, services, roles = compose_profile()
    components, product = read_review(review, pin, evidence_dir, roles)
    inventory = {
        "schema_version": 2, "review_sha256": pin,
        "images": [components[role][1] for role in sorted(roles)],
    }
    images = [components[role][0] for role in sorted(roles)]
    bundle_files, manifest_inputs = bind_bundle(profile, services, images, inventory,
                                               erpctl, minimum_free_bytes)
    if product is None:
        return {**bundle_files, "release-inputs.json": json_bytes(manifest_inputs)}
    manifest = product_manifest(product["release"], manifest_inputs)
    return {**bundle_files, "manifest.json": json_bytes(manifest), "review.json": review}


def compose_profile(domain=None, *, source=None):
    compose = json.loads(PROFILE.read_bytes() if source is None else source, object_pairs_hook=unique_object)
    if domain is not None:
        configure_model(compose, domain)
    services = [
        {"service": name, "image_role": service.pop("image_role")}
        for name, service in sorted(compose["services"].items())
    ]
    return compose, services, {service["image_role"] for service in services}


def bind_bundle(compose, services, images, inventory, erpctl, minimum_free_bytes):
    refs = {image["service"]: f'{image["repository"]}@{image["digest"]}' for image in images}
    for binding in services:
        compose["services"][binding["service"]]["image"] = refs[binding["image_role"]]
    bundle_files = {"compose.json": json_bytes(compose), "inventory.json": json_bytes(inventory)}
    manifest_inputs = {
        "images": images,
        "alpha_bundle": {
            "schema_version": 2, "minimum_free_bytes": minimum_free_bytes, "services": services,
            "erpctl_sha256": digest_file(erpctl),
            "compose_sha256": hashlib.sha256(bundle_files["compose.json"]).hexdigest(),
            "inventory_sha256": hashlib.sha256(bundle_files["inventory.json"]).hexdigest(),
        },
    }
    return bundle_files, manifest_inputs


def product_manifest(release, manifest_inputs):
    return {
        **release, **manifest_inputs, "schema_version": 2, "channel": "nightly",
        "compatible_architectures": ["amd64"], "upgrade_paths": [],
    }


def product_images(components, versions):
    images = []
    for role, component in sorted(components.items()):
        repository, digest = component["image"].split("@")
        require(valid_version(versions[role]), "restricted service version")
        images.append({"service": role, "service_version": versions[role],
                       "repository": repository, "digest": digest})
    return images


def alpha3_plan(decision, evidence, erpctl, minimum_free_bytes, platform_sha, *,
                propose, now, version=alpha3.RC1):
    intake, store_review, components = alpha3.frozen_inputs(version)
    corrected = version == alpha3.RC2
    alpha3.validate_decision(decision, store_review)
    require(matches(r"[0-9a-f]{40}", platform_sha), "Alpha.3 Platform revision")
    expires = datetime.fromisoformat(decision["expires_at"])
    reviewed = datetime.fromisoformat(store_review["reviewed_at"])
    require(reviewed <= datetime.fromisoformat(decision["created_at"]) <= now
            < expires <= reviewed + timedelta(days=7), "Alpha.3 review timestamps or store evidence expiry")
    require(decision["decision"] == ("review-only" if propose else "approved-private")
            and (not propose or decision["candidate_sha256"] is None), "Alpha.3 review disposition")
    domain = decision["origins"]
    edge = edge_config(domain, restricted=True, multi_company=corrected)
    compose = alpha3.compose_model(intake, domain, decision["edge_port"])
    services = [{"service": name, "image_role": service.pop("image_role")}
                for name, service in sorted(compose["services"].items())]
    require({binding["image_role"] for binding in services} == components.keys(), "Alpha.3 service bindings")
    metadata = json.loads(read_document(alpha3.ALPHA / "alpha3-owner-metadata.json"))
    versions = {**metadata["published_service_versions"], **{
        role: risk["service_version"] for role, risk in store_review["stores"].items()
    }}
    images = []
    for role, component in sorted(components.items()):
        repository, digest = component["image"].split("@")
        images.append({"service": role, "service_version": versions[role],
                       "repository": repository, "digest": digest})
    staged = dict(intake["static_inputs"])
    if corrected:
        staged.update(alpha3.SEED["source_sha256"])
        pin = intake["published"]["preview-identity"]
        require(check_platform_manifest(evidence, pin["manifest"]) == pin["config"],
                "Alpha.3 qualified Keycloak config")
    else:
        staged[alpha3.PRINCIPAL] = intake["identity"]["demo_principal_sha256"]
    for name, pin in staged.items():
        require(digest_file(evidence / "source" / name) == pin, "Alpha.3 static input hash")
    for role, risk in store_review["stores"].items():
        require(check_platform_manifest(evidence, risk["image"].split("@")[1]) == risk["config_digest"],
                "Alpha.3 store config")
        store_scan(evidence / f"{role}.json", risk, registry_document(evidence, risk["config_digest"]))

    identity = alpha3.identity_binding(intake, domain)
    rehearsal = {
        "profile": ALPHA3_PRIVATE, "origins": domain, "edge_port": decision["edge_port"],
        "edge_sha256": alpha3.sha256(edge), "identity": identity, "seed": alpha3.SEED,
        "components": components, "static_inputs": intake["static_inputs"],
        "workspace_publication": intake["workspace"]["publication"],
        "backend_publication": intake["backend"]["publication"],
        "ui_revision": intake["workspace"]["revision"], "backend_revision": intake["backend"]["revision"],
        "sdk_revision": intake["backend"]["sdk_revision"], "owner_source_sha256": metadata["source_sha256"],
        "store_evidence_sha256": intake["rehearsal_store_review_sha256"],
        "disabled_capabilities": ["receipt-proof", "production-proof", "dispatch-proof", "receipt-projection"],
    }
    if corrected:
        rehearsal["identity_qualification"] = intake["identity"]["qualification"]
    rehearsal = json_bytes(rehearsal)
    inventory = {
        "profile": ALPHA3_PRIVATE, "reviewed_at": store_review["reviewed_at"],
        "stores": {role: {**{key: risk[key] for key in ("image", "scan_sha256", "remediation")},
                          "expires_at": decision["expires_at"]}
                   for role, risk in store_review["stores"].items()},
        "rehearsal_sha256": alpha3.sha256(rehearsal), "edge_sha256": alpha3.sha256(edge),
        "edge_port": decision["edge_port"],
    }
    files, manifest_inputs = bind_bundle(compose, services, images, inventory, erpctl, minimum_free_bytes)
    binding = manifest_inputs["alpha_bundle"]
    binding["profile"] = ALPHA3_PRIVATE
    inventory["compose_sha256"] = binding["compose_sha256"]
    files["inventory.json"] = json_bytes(inventory)
    binding["inventory_sha256"] = alpha3.sha256(files["inventory.json"])
    manifest = product_manifest({
        "platform_version": intake["platform_version"], "git_commit": platform_sha,
        "created_at": decision["created_at"], "demo_dataset_version": "2.0.0",
        "min_erpctl_version": "0.1.0", "database_schemas": metadata["database_schemas"],
        "protocol_versions": metadata["protocol_versions"],
        "release_notes": ("Restricted private Alpha.3 candidate, six-company scoped reads, read-only Administration "
                          "and Automation-only non-binding Sales draft; clean install only." if corrected else
                          "Restricted private Alpha.3 candidate, synthetic scoped reads and non-binding Sales draft; clean install only."),
    }, manifest_inputs)
    # The reviewed digest is independent of the approval document that refers to it.
    proposal = json_bytes({
        "manifest": manifest, "inventory": inventory,
        "access": {key: value for key, value in decision.items()
                   if key not in ("decision", "candidate_sha256")},
    })
    files.update({"edge.conf": edge, "rehearsal.json": rehearsal, "proposal.json": proposal,
                  "demo-oidc.json": json_bytes(identity["public_config"])})
    if corrected:
        files[alpha3.CORRECTED_PRINCIPAL] = alpha3.corrected_principal(intake)
    if propose:
        return files
    require(decision["candidate_sha256"] == alpha3.sha256(proposal), "Alpha.3 approved proposal digest")
    files["access-review.json"] = json_bytes(decision)
    inventory["access_review_sha256"] = alpha3.sha256(files["access-review.json"])
    files["inventory.json"] = json_bytes(inventory)
    binding["inventory_sha256"] = alpha3.sha256(files["inventory.json"])
    files["manifest.json"] = json_bytes(manifest)
    return files


def restricted_review(document, pin, now, profile=RESTRICTED_DEVELOPMENT_ALPHA):
    require(matches(HEX, pin) and hashlib.sha256(document).hexdigest() == pin, "risk review SHA-256")
    review = json.loads(document, object_pairs_hook=unique_object)
    domain_fields = ("origins", "edge_sha256", "workspace") if profile in DOMAIN_PROFILES else ()
    if profile == DOMAIN_PRIVATE:
        domain_fields += ("access_review_sha256",)
    fields(review, "profile", "stores", "reviewed_at", "compose_sha256", "publications_sha256",
           *domain_fields)
    require(review["profile"] == profile, "restricted development profile")
    fields(review["stores"], *STORE_ROLES)
    utc = r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ"
    require(matches(utc, review["reviewed_at"]), "review timestamp")
    reviewed = datetime.fromisoformat(review["reviewed_at"])
    for store in review["stores"].values():
        fields(store, "image", "config_digest", "service_version", "scan_sha256",
               "expires_at", "remediation")
        require(matches(utc, store["expires_at"])
                and reviewed <= now < datetime.fromisoformat(store["expires_at"])
                <= reviewed + timedelta(days=7)
                and matches(r"https://github\.com/erp4us-org/[a-z0-9-]+/issues/[1-9][0-9]*",
                            store["remediation"]), "store risk expiry or remediation")
    return review


def store_scan(scan, store, config):
    require(scan.is_file() and not scan.is_symlink(), "regular store scan file")
    raw = read_document(scan)
    report = json.loads(raw, object_pairs_hook=unique_object)
    require(report["ArtifactName"] == store["image"]
            and report["Metadata"]["ImageID"] == store["config_digest"]
            and report["Metadata"]["DiffIDs"] == config["rootfs"]["diff_ids"]
            and report["Trivy"]["Version"] == "0.76.2"
            and report["Results"], "reviewed store scan subject or scanner")
    # Trivy writes a new timestamp and UUID on each run. Retain all other fields.
    del report["ReportID"], report["CreatedAt"]
    require(matches(HEX, store["scan_sha256"])
            and hashlib.sha256(json_bytes(report)).hexdigest() == store["scan_sha256"],
            "reviewed store scan digest")
    return hashlib.sha256(raw).hexdigest()


def reviewed_document(evidence, pin):
    require(matches(HEX, pin), "reviewed evidence SHA-256")
    path = evidence / pin
    require(path.is_file() and not path.is_symlink(), "missing regular evidence file")
    data = read_document(path)
    require(data and hashlib.sha256(data).hexdigest() == pin, "reviewed evidence SHA-256")
    return data


def candidate_identity(review, evidence, config_reader):
    fields(review, "manifest", "config", "backend_pin_sha256", "scan_sha256", "sbom_sha256",
           "verified_provenance_sha256")
    config = config_reader(review["manifest"], review["config"])
    reference = "ghcr.io/erp4us-org/preview-keycloak@" + review["manifest"]

    def document(key):
        return json.loads(reviewed_document(evidence, review[key]), object_pairs_hook=unique_object)

    pin = document("backend_pin_sha256")
    labels = config["config"]["Labels"]
    require(pin["image"] == reference and pin["source"] == labels["org.opencontainers.image.revision"],
            "reviewed Backend identity image")
    check_identity_evidence(reference, review["manifest"], review["config"], config, document("scan_sha256"),
                            document("sbom_sha256"), document("verified_provenance_sha256"))
    return {"image": reference, "config_digest": review["config"]}, labels["org.opencontainers.image.version"]


def candidate_stores(stores, access, evidence, config_reader, reviewed, now):
    fields(stores, *STORE_ROLES)
    fields(access["store_reachability"], *STORE_ROLES)
    expires = timestamp(access["expires_at"])
    require(reviewed <= now < expires <= reviewed + timedelta(days=7), "candidate access expiry")
    components, versions, inventory = {}, {}, {}
    for role, store in stores.items():
        fields(store, "image", "config_digest", "service_version", "scan_sha256", "expires_at", "remediation")
        risk = access["store_reachability"][role]
        fields(risk, "scan_sha256", "disposition", "reachability")
        require(risk["scan_sha256"] == store["scan_sha256"]
                and risk["disposition"] == "accept-restricted-reachability"
                and isinstance(risk["reachability"], str) and risk["reachability"].strip(),
                "candidate store reachability disposition")
        require(expires <= timestamp(store["expires_at"]) <= reviewed + timedelta(days=7)
                and matches(r"https://github\.com/erp4us-org/[a-z0-9-]+/issues/[1-9][0-9]*",
                            store["remediation"]), "candidate store expiry or remediation")
        ref = matches(rf"docker\.io/library/{role}@(sha256:{HEX})", store["image"])
        require(ref, "candidate store image reference")
        config = config_reader(ref[1], store["config_digest"])
        store_scan(evidence / f"{role}.json", store, config)
        components[role] = {key: store[key] for key in ("image", "config_digest")}
        versions[role] = store["service_version"]
        inventory[role] = {key: store[key] for key in ("image", "scan_sha256", "remediation")}
        inventory[role]["expires_at"] = access["expires_at"]
    return components, versions, inventory


def development_plan(review, pin, evidence, receipt_paths, erpctl, minimum_free_bytes, *, now):
    require(matches(HEX, pin) and hashlib.sha256(review).hexdigest() == pin, "candidate review SHA-256")
    review = json.loads(review, object_pairs_hook=unique_object)
    fields(review, "schema_version", "decision", "candidate_sha256", "receipts", "release", "backend_lock_sha256",
           "backend_revision", "ui_revision", "sdk_revision", "compose_sha256", "static_inputs",
           "migration", "migrations_sha256", "seed_sha256", "identity", "stores", "access", "reviewed_at",
           "signing_policy_sha256")
    require(type(review["schema_version"]) is int and review["schema_version"] == 1, "candidate review schema")
    proposal_only = review["decision"] == "review-only"
    require((proposal_only and review["candidate_sha256"] is None)
            or (review["decision"] == "approved-private" and matches(HEX, review["candidate_sha256"])),
            "candidate review disposition")
    require(review["migration"] == "clean-install-only", "candidate migration must be clean-install-only")
    reviewed_document(evidence, review["migrations_sha256"])
    seed = json.loads(reviewed_document(evidence, review["seed_sha256"]), object_pairs_hook=unique_object)
    base = read_document(PROFILE)
    require(review["compose_sha256"] == hashlib.sha256(base).hexdigest(), "reviewed base Compose SHA-256")
    inputs = review["static_inputs"]
    fields(inputs, *STATIC_INPUTS)
    for name, digest in inputs.items():
        require(matches(HEX, digest) and digest_file(evidence / "static" / name) == digest,
                "candidate static input SHA-256")

    def config_reader(manifest, config):
        require(check_platform_manifest(evidence, manifest) == config, "candidate image config digest")
        return registry_document(evidence, config)

    receipts = review["receipts"]
    fields(receipts, "backend", "qualification", "workspace")
    backend_path, qualification_path, workspace_path = receipt_paths
    with (Archive(backend_path, receipts["backend"]) as publication,
          Archive(qualification_path, receipts["qualification"]) as qualification,
          Archive(workspace_path, receipts["workspace"]) as workspace):
        backend = backend_receipt(publication, qualification, config_reader, now)
        ui = workspace_receipt(workspace, config_reader, now)
    require(backend["selection"]["commit"] == review["backend_revision"] == ui["compatibility_backend"]["commit"]
            and ui["build"]["commit"] == review["ui_revision"], "Workspace and Backend compatibility")
    sdk = review["sdk_revision"]
    require(matches(r"[0-9a-f]{40}", sdk)
            and f"https://github.com/erp4us-org/erp4us-sdk?rev={sdk}#{sdk}\"".encode()
            in reviewed_document(evidence, review["backend_lock_sha256"]), "selected Backend SDK lock")

    access = review["access"]
    fields(access, "origins", "stop_owner", "private_access", "expires_at", "store_reachability")
    require(all(isinstance(access[key], str) and access[key].strip() for key in ("stop_owner", "private_access")),
            "actual private access and named stop owner required")
    policy_bytes = reviewed_document(evidence, review["signing_policy_sha256"])
    require(len(policy_bytes) <= 64 * 1024, "signing policy size")
    policy = json.loads(policy_bytes, object_pairs_hook=unique_object)
    fields(policy, "schema_version", "valid_from", "expires_at", "signers")
    require(type(policy["schema_version"]) is int and policy["schema_version"] == 1
            and timestamp(policy["valid_from"]) <= now < timestamp(policy["expires_at"])
            and any(signer["channel"] == "nightly" and signer["revoked"] is False
                    for signer in policy["signers"]), "current nightly signing policy")
    reviewed = timestamp(review["reviewed_at"])
    components, store_versions, store_inventory = candidate_stores(
        review["stores"], access, evidence, config_reader, reviewed, now)
    components["preview-identity"], identity_version = candidate_identity(review["identity"], evidence, config_reader)
    components["workspace-ui"] = ui["component"]
    components.update({role: {key: item[key] for key in ("image", "config_digest")}
                       for role, item in backend["components"].items()})

    release = dict(review["release"])
    fields(release, "platform_version", "git_commit", "created_at", "database_schemas", "protocol_versions",
           "demo_dataset_version", "min_erpctl_version", "release_notes", "published_service_versions")
    require(matches(r"0\.1\.0-alpha\.[1-9][0-9]*", release["platform_version"])
            and reviewed <= timestamp(release["created_at"]) <= now
            and valid_version(release["demo_dataset_version"]), "development release metadata")
    require(positive_int(seed["version"], 64) and release["demo_dataset_version"] == f"{seed['version']}.0.0",
            "reviewed seed dataset version")
    versions = release.pop("published_service_versions")
    fields(versions, *(PRODUCT_ROLES - STORE_ROLES))
    require(versions["preview-identity"] == identity_version, "reviewed identity version")
    versions = {**versions, **store_versions}
    domain = access["origins"]
    edge = edge_config(domain)
    compose, services, roles = compose_profile(domain, source=base)
    require(roles == components.keys() == PRODUCT_ROLES, "candidate deployment roles")
    images = product_images(components, versions)
    rehearsal = json_bytes({
        "profile": DOMAIN_PRIVATE, "origins": domain, "edge_sha256": hashlib.sha256(edge).hexdigest(),
        "components": components, "static_inputs": inputs, "ui_revision": review["ui_revision"],
        "backend_revision": review["backend_revision"], "sdk_revision": review["sdk_revision"],
        "backend_lock_sha256": review["backend_lock_sha256"],
        "seed_sha256": review["seed_sha256"], "migrations_sha256": review["migrations_sha256"],
        "migration": review["migration"], "producer_receipts": receipts, "backend": backend, "workspace": ui,
        "identity": review["identity"], "signing_policy_sha256": review["signing_policy_sha256"],
    })
    inventory = {"profile": DOMAIN_PRIVATE, "stores": store_inventory, "reviewed_at": review["reviewed_at"],
                 "rehearsal_sha256": hashlib.sha256(rehearsal).hexdigest()}
    files, manifest_inputs = bind_bundle(compose, services, images, inventory, erpctl, minimum_free_bytes)
    binding = manifest_inputs["alpha_bundle"]
    binding["profile"] = DOMAIN_PRIVATE
    inventory["compose_sha256"] = binding["compose_sha256"]
    files["inventory.json"] = json_bytes(inventory)
    binding["inventory_sha256"] = hashlib.sha256(files["inventory.json"]).hexdigest()
    manifest = product_manifest(release, manifest_inputs)
    proposal = json_bytes({
        "disposition": "review-only", "manifest": manifest, "inventory": inventory,
        "inputs": {key: value for key, value in review.items() if key not in ("decision", "candidate_sha256")},
    })
    files.update({"proposal.json": proposal, "rehearsal.json": rehearsal, "edge.conf": edge})
    if proposal_only:
        return files, manifest
    require(review["candidate_sha256"] == hashlib.sha256(proposal).hexdigest(), "approved candidate proposal SHA-256")
    # Keep the existing private bundle's bound access-review filename.
    files["access-review.md"] = json_bytes({"decision": review["decision"], "access": access,
                                           "candidate_sha256": review["candidate_sha256"],
                                           "review_sha256": pin})
    inventory["access_review_sha256"] = hashlib.sha256(files["access-review.md"]).hexdigest()
    files["inventory.json"] = json_bytes(inventory)
    binding["inventory_sha256"] = hashlib.sha256(files["inventory.json"]).hexdigest()
    files["manifest.json"] = json_bytes(manifest)
    return files, manifest


def domain_workspace(workspace, published, evidence):
    fields(workspace, "manifest", "config", "revision", "backend_revision", "service_version",
           *EVIDENCE)
    require(workspace["backend_revision"] == published["backend"]["revision"]
            and matches(r"[a-f0-9]{40}", workspace["revision"])
            and workspace["revision"] != published["workspace"]["revision"]
            and workspace["manifest"] != published["published"]["workspace-ui"]["manifest"]
            and workspace["config"] != published["published"]["workspace-ui"]["config"]
            and check_platform_manifest(evidence, workspace["manifest"]) == workspace["config"],
            "domain-enabled Workspace image and compatible Backend pin required")
    config = registry_document(evidence, workspace["config"])
    require(config["config"]["Labels"]["org.opencontainers.image.revision"] == workspace["revision"],
            "Workspace OCI source revision")
    for key in EVIDENCE:
        digest = workspace[key]
        require(matches(HEX, digest) and digest_file(evidence / digest) == digest,
                "Workspace provenance, SBOM or scan evidence")
    return workspace


def restricted_plan(document, pin, evidence, erpctl, minimum_free_bytes, release,
                    profile=RESTRICTED_DEVELOPMENT_ALPHA, *, propose_review=False, exact_alpha2=False):
    require(not propose_review or profile in DOMAIN_PROFILES, "review proposal is domain-only")
    review = restricted_review(document, pin, datetime.now(timezone.utc), profile)
    if exact_alpha2:
        require(profile == DOMAIN_PRIVATE, "exact alpha.2 requires the private profile")
        intake, _, stores = alpha2_intake()
        require(all(review[key] == intake[key] for key in ("origins", "workspace", "publications_sha256"))
                and all(review["stores"][role][key] == stores["stores"][role][key]
                        for role in STORE_ROLES for key in ("image", "config_digest")),
                "private review does not match the exact alpha.2 intake")
    fields(release, "platform_version", "git_commit", "created_at", "database_schemas",
           "protocol_versions", "demo_dataset_version", "min_erpctl_version", "release_notes",
           "published_service_versions")
    versions = release.pop("published_service_versions")
    fields(versions, *(PRODUCT_ROLES - STORE_ROLES))
    require(valid_version(release["demo_dataset_version"]), "synthetic dataset version")

    publications = read_document(PUBLICATIONS)
    require(hashlib.sha256(publications).hexdigest() == review["publications_sha256"],
            "reviewed publications and static input pins")
    published = json.loads(publications, object_pairs_hook=unique_object)
    backend, ui = published["backend"], published["workspace"]
    require(ui["backend_revision"] == backend["revision"], "published pair compatibility")
    require(published["static_inputs"].keys() == STATIC_INPUTS, "published static inputs")
    for path, digest in published["static_inputs"].items():
        require(digest_file(evidence / "static" / path) == digest, "published static input digest")

    edge = None
    domain = None
    if profile in DOMAIN_PROFILES:
        require(release["platform_version"] == "0.1.0-alpha.2", "domain rehearsal version")
        release["release_notes"] = f"{profile}: HTTPS, synthetic data and clean install only."
        domain = review["origins"]
        edge = edge_config(domain)
        if not propose_review:
            require(hashlib.sha256(edge).hexdigest() == review["edge_sha256"], "domain edge review hash")
        ui = domain_workspace(review["workspace"], published, evidence)
        published["published"]["workspace-ui"] = ui
        versions["workspace-ui"] = ui["service_version"]

    components = {}
    for role, pins in published["published"].items():
        package = {"workspace-ui": "workspace-ui", "preview-identity": "preview-keycloak"}.get(
            role, f"erp4us-runtime-{role}")
        require(check_platform_manifest(evidence, pins["manifest"]) == pins["config"],
                "published image config")
        components[role] = {
            "image": f"ghcr.io/erp4us-org/{package}@{pins['manifest']}",
            "config_digest": pins["config"],
        }

    store_inventory = {}
    for role, store in review["stores"].items():
        ref = matches(rf"docker\.io/library/{role}@(sha256:{HEX})", store["image"])
        require(ref and check_platform_manifest(evidence, ref[1]) == store["config_digest"],
                "restricted store image config")
        config = registry_document(evidence, store["config_digest"])
        store_scan(evidence / f"{role}.json", store, config)
        components[role] = {key: store[key] for key in ("image", "config_digest")}
        store_inventory[role] = {key: store[key] for key in (
            "image", "scan_sha256", "expires_at", "remediation")}
        versions[role] = store["service_version"]

    compose, services, roles = compose_profile(domain)
    require(roles == components.keys() == PRODUCT_ROLES, "restricted deployment roles")
    images = product_images(components, versions)
    rehearsal = json_bytes({
        "profile": profile,
        "components": components,
        "static_inputs": published["static_inputs"],
        "ui_revision": ui["revision"],
        "backend_revision": backend["revision"],
        "sdk_revision": backend["sdk_revision"],
        "risk_review_sha256": pin,
        **({"origins": domain, "edge_sha256": review["edge_sha256"],
            "workspace_evidence": {key: ui[key] for key in EVIDENCE}} if domain else {}),
    })
    inventory = {"profile": profile, "stores": store_inventory,
                 "reviewed_at": review["reviewed_at"], "compose_sha256": review["compose_sha256"],
                 "rehearsal_sha256": hashlib.sha256(rehearsal).hexdigest()}
    attachments = {"edge.conf": edge} if edge else {}
    if profile == DOMAIN_PRIVATE and not propose_review:
        pin = review["access_review_sha256"]
        require(matches(HEX, pin), "private access review pin")
        access_review = read_document(evidence / "access-review.md")
        require(access_review and hashlib.sha256(access_review).hexdigest() == pin,
                "private access review digest")
        attachments["access-review.md"] = access_review
        inventory["access_review_sha256"] = pin
    files, manifest_inputs = bind_bundle(compose, services, images, inventory,
                                         erpctl, minimum_free_bytes)
    if propose_review:
        review["compose_sha256"] = manifest_inputs["alpha_bundle"]["compose_sha256"]
        review["edge_sha256"] = hashlib.sha256(edge).hexdigest()
        return {"review.json": json_bytes(review), "compose.json": files["compose.json"],
                "edge.conf": edge}
    require(manifest_inputs["alpha_bundle"]["compose_sha256"] == review["compose_sha256"],
            "risk review does not cover the rendered synthetic topology")
    manifest_inputs["alpha_bundle"]["profile"] = profile
    return {**files, "manifest.json": json_bytes(product_manifest(release, manifest_inputs)),
            "rehearsal.json": rehearsal, **attachments}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--review", type=Path, required=True)
    parser.add_argument("--review-sha256", required=True, help="independently obtained review pin")
    profiles = parser.add_mutually_exclusive_group()
    profiles.add_argument("--restricted-development-alpha", dest="profile", action="store_const",
                          const=RESTRICTED_DEVELOPMENT_ALPHA)
    profiles.add_argument("--domain-alpha-rehearsal", dest="profile", action="store_const",
                          const=DOMAIN_ALPHA)
    profiles.add_argument("--domain-alpha-private", dest="profile", action="store_const",
                          const=DOMAIN_PRIVATE)
    profiles.add_argument("--alpha3-restricted-private", dest="profile", action="store_const",
                          const=ALPHA3_PRIVATE)
    profiles.add_argument("--development-candidate", action="store_true",
                          help="assemble a private candidate from explicitly selected producer receipts")
    parser.add_argument("--backend-receipt", type=Path)
    parser.add_argument("--backend-qualification", type=Path)
    parser.add_argument("--workspace-receipt", type=Path)
    parser.add_argument("--platform-sha", help="reviewed Platform revision for the frozen Alpha.3 candidate")
    parser.add_argument("--candidate-version", choices=(alpha3.RC1, alpha3.RC2),
                        help="exact Alpha.3 candidate version (defaults to RC.1)")
    parser.add_argument("--release", type=Path, help="release metadata for the selected rehearsal")
    parser.add_argument("--propose-domain-review", action="store_true",
                        help="render a review and its topology without producing a signable manifest")
    parser.add_argument("--exact-alpha2", action="store_true",
                        help="bind a private plan to the merged alpha.2 origins, evidence and image pins")
    parser.add_argument("--evidence-dir", type=Path, required=True)
    parser.add_argument("--erpctl", type=Path, required=True)
    parser.add_argument("--verifier", type=Path, help="independently trusted erpctl for product manifest validation")
    parser.add_argument("--minimum-free-bytes", type=int, required=True)
    parser.add_argument("--output-dir", type=Path, required=True, help="new directory for unsigned inputs")
    args = parser.parse_args()
    try:
        require(positive_int(args.minimum_free_bytes, 64), "minimum free bytes")
        is_alpha3 = args.profile == ALPHA3_PRIVATE
        require(bool(args.profile and not is_alpha3) == (args.release is not None),
                "--release is specific to a rehearsal profile")
        require(is_alpha3 == (args.platform_sha is not None), "--platform-sha is required only for Alpha.3")
        require(is_alpha3 or args.candidate_version is None, "--candidate-version requires Alpha.3")
        require(not args.propose_domain_review or args.profile in (*DOMAIN_PROFILES, ALPHA3_PRIVATE),
                "--propose-domain-review requires a domain profile")
        require(not args.exact_alpha2 or args.profile == DOMAIN_PRIVATE,
                "--exact-alpha2 requires --domain-alpha-private")
        paths = (args.backend_receipt, args.backend_qualification, args.workspace_receipt)
        require(all(paths) if args.development_candidate else not any(paths),
                "development candidate requires all three explicit producer archive paths")
        review = read_document(args.review)
        draft = None
        if args.development_candidate:
            documents, draft = development_plan(
                review, args.review_sha256, args.evidence_dir, paths, args.erpctl, args.minimum_free_bytes,
                now=datetime.now(timezone.utc))
        elif is_alpha3:
            require(matches(HEX, args.review_sha256) and alpha3.sha256(review) == args.review_sha256,
                    "Alpha.3 decision SHA-256")
            documents = alpha3_plan(json.loads(review, object_pairs_hook=unique_object), args.evidence_dir,
                                    args.erpctl, args.minimum_free_bytes, args.platform_sha,
                                    propose=args.propose_domain_review, now=datetime.now(timezone.utc),
                                    version=args.candidate_version or alpha3.RC1)
        elif args.profile:
            release = json.loads(read_document(args.release), object_pairs_hook=unique_object)
            documents = restricted_plan(review, args.review_sha256, args.evidence_dir,
                                        args.erpctl, args.minimum_free_bytes, release, args.profile,
                                        propose_review=args.propose_domain_review, exact_alpha2=args.exact_alpha2)
        else:
            documents = plan(review, args.review_sha256, args.evidence_dir,
                             args.erpctl, args.minimum_free_bytes)
        if "manifest.json" in documents or draft is not None:
            require(args.verifier is not None and args.verifier.is_absolute(),
                    "product intake requires an absolute --verifier path")
            # Validate the completed manifest before publishing a completed plan.
            with tempfile.NamedTemporaryFile() as candidate:
                candidate.write(documents.get("manifest.json") or json_bytes(draft))
                candidate.flush()
                verified = subprocess.run(
                    [args.verifier, "release", "validate", candidate.name, "--channel", "nightly"],
                    capture_output=True, timeout=30,
                )
                require(verified.returncode == 0, "invalid completed product manifest")
        args.output_dir.mkdir(mode=0o700)
        for name, data in documents.items():
            with (args.output_dir / name).open("xb") as stream:
                stream.write(data)
    except (InvalidIntake, InvalidReceipt) as error:
        sys.exit(f"Invalid candidate intake: {error}")
    except (OSError, ValueError, KeyError, TypeError, AttributeError, BadZipFile, RecursionError,
            subprocess.TimeoutExpired):
        sys.exit("Cannot read or write candidate intake documents")


if __name__ == "__main__":
    main()
