"""Read independently verified development producer archives without contacting a registry."""

from datetime import datetime
import hashlib
from io import BytesIO
import json
import re
import stat
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

from alpha_product import BACKEND_ROLES


SHA = r"[0-9a-f]{64}"
DIGEST = rf"sha256:{SHA}"
REVISION = r"[0-9a-f]{40}"
BACKEND = "erp4us-org/erp4us"
UI = "erp4us-org/erp4us-ui"
WORKSPACE = "workspace-ui"
STATEMENTS = {
    "provenance.intoto.json": "https://slsa.dev/provenance/v1",
    "sbom.spdx.intoto.json": "https://spdx.dev/Document",
}


class InvalidReceipt(ValueError):
    """A fixed diagnostic safe to report without input contents."""


def require(condition, field):
    if not condition:
        raise InvalidReceipt(field)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, "duplicate JSON key")
        result[key] = value
    return result


def checked(data, expected, field):
    require(digest(data) == expected, f"{field} SHA-256")
    return data


def timestamp(value):
    require(isinstance(value, str) and re.fullmatch(
        r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,9})?(?:Z|\+00:00)", value
    ), "expected UTC evidence timestamp")
    return datetime.fromisoformat(value)


class Archive(ZipFile):
    """Validate a pinned snapshot and bound decompression of each requested member."""

    def __init__(self, path, pin):
        require(path.is_file() and not path.is_symlink(), "missing regular producer archive")
        limit = 128 * 1024 * 1024
        with path.open("rb") as stream:
            data = stream.read(limit + 1)
        require(len(data) <= limit, "producer archive size")
        super().__init__(BytesIO(checked(data, pin, "producer archive")))
        names = self.namelist()
        if len(names) != len(set(names)):
            self.close()
            raise InvalidReceipt("duplicate producer archive member")

    def document(self, name, pin=None):
        entry = self.getinfo(name)
        require(0 < entry.file_size <= 16 * 1024 * 1024 and not entry.is_dir()
                and not (entry.flag_bits & 1) and entry.compress_type in (ZIP_DEFLATED, ZIP_STORED)
                and stat.S_IFMT(entry.external_attr >> 16) in (0, stat.S_IFREG),
                "producer archive member size, type or encryption")
        data = self.read(entry)
        if pin is not None:
            checked(data, pin, name)
        return json.loads(data, object_pairs_hook=unique_object)


def check_scan(report):
    require(report["Results"], "scan results")
    require(not any(finding.get("FixedVersion") for target in report["Results"]
                    for finding in (target.get("Vulnerabilities") or [])), "fixed-version gate")


def check_subject(statement, kind, manifest):
    require(statement["predicateType"] == STATEMENTS[kind]
            and {subject["digest"]["sha256"] for subject in statement["subject"]}
            == {manifest.removeprefix("sha256:")}, f"{kind} subject")


def check_identity_evidence(reference, manifest, config_digest, config, scan, sbom, provenance):
    require(scan["ArtifactName"] == reference and scan["Metadata"]["ImageID"] == config_digest
            and scan["Metadata"]["DiffIDs"] == config["rootfs"]["diff_ids"], "Keycloak scan identity")
    check_scan(scan)
    locator = f"pkg:oci/preview-keycloak@{manifest}?arch=amd64&"
    require(any(entry["referenceType"] == "purl" and entry["referenceLocator"].startswith(locator)
                for package in sbom["packages"] if package["name"] == reference
                for entry in package.get("externalRefs", [])), "Keycloak SPDX subject")
    verified, = provenance
    check_subject(verified["verificationResult"]["statement"], "provenance.intoto.json", manifest)


def producer(artifact, repository, workflow, now):
    source = artifact["source"]
    require(source["repository"] == repository and source["event"] == "push"
            and source["ref"] == "refs/heads/main" and re.fullmatch(REVISION, source["commit"])
            and all(re.fullmatch(r"[1-9][0-9]*", source[key]) for key in ("run_id", "run_attempt"))
            and artifact["workflow"] == workflow, "canonical main producer identity")
    unexpired(artifact, now)
    return source


def unexpired(artifact, now):
    require(now < timestamp(artifact["expires_at"]), "expired producer artifact")


def registry_binding(image, reference, config_reader):
    manifest, config = image["manifest_digest"], image["config_digest"]
    require(image["platform"] == "linux/amd64" and re.fullmatch(DIGEST, manifest)
            and re.fullmatch(DIGEST, config), "direct linux/amd64 image")
    return {"image": f"{reference}@{manifest}", "config_digest": config}, config_reader(manifest, config)


def backend_receipt(publication, archive, config_reader, now, *, fixture_schema2=False):
    receipt = publication.document("backend-promotion.json")
    schema = receipt["schema_version"]
    require(type(schema) is int and (schema == 1 or (schema == 2 and fixture_schema2))
            and receipt["disposition"] == "development-backend-ghcr-readback",
            "Backend publication schema or disposition")
    handoff = archive.document("handoff.json", receipt["handoff_digest"].removeprefix("sha256:"))
    qualification = archive.document("qualification.json", receipt["qualification_digest"].removeprefix("sha256:"))
    promotion = receipt["promotion"]
    require(promotion["repository"] == BACKEND and promotion["workflow_ref"] ==
            f"{BACKEND}/.github/workflows/promote-backend-runtime.yml@refs/heads/main"
            and re.fullmatch(REVISION, promotion["sha"])
            and all(re.fullmatch(r"[1-9][0-9]*", promotion[key]) for key in ("run_id", "run_attempt"))
            and qualification == receipt["qualification"]
            and qualification["handoff_digest"] == receipt["handoff_digest"]
            and qualification["workflow_run"] == promotion
            and timestamp(qualification["completed_at"]) <= timestamp(receipt["readback_completed_at"]) <= now,
            "Backend promotion or qualification binding")
    require(handoff["disposition"] == "backend-preflight-only"
            and {key: value for key, value in handoff.items() if key not in ("images", "disposition")}
            == {key: receipt[key] for key in handoff if key not in ("images", "disposition")},
            "Backend reviewed handoff")
    selected = producer(handoff["artifacts"]["backend"], BACKEND, ".github/workflows/ci.yml", now)
    require(all(type(image["optional"]) is bool for image in receipt["images"]),
            "Backend role optionality")
    standard = [image for image in receipt["images"] if not image["optional"]]
    require(len(standard) == len(BACKEND_ROLES) and {image["role"] for image in standard} == BACKEND_ROLES,
            "Backend standard role set")
    selection = handoff.get("candidate_selection")
    if schema == 2:
        require(selection["source"] == selected and selection["roles"].keys() == BACKEND_ROLES,
                "Backend selected source")
    else:
        require(selection is None, "unexpected Backend selection in schema 1")
    components = {}
    for image in standard:
        role = image["role"]
        build = producer(handoff["artifacts"][image["artifact"]], BACKEND, ".github/workflows/ci.yml", now)
        binding, config = registry_binding(image, f"ghcr.io/{BACKEND}-runtime-{role}", config_reader)
        manifest = image["manifest_digest"]
        candidate, = (item for item in handoff["images"] if item["role"] == role)
        tag = f"dev-{build['commit']}-run-{build['run_id']}-{build['run_attempt']}"
        require(candidate["expected_reference"] == binding["image"]
                and image["candidate_tag"] == tag
                and image == {**candidate, "registry_readback": {
                    "reference": binding["image"], "manifest_digest": manifest,
                    "config_digest": binding["config_digest"],
                }}, "Backend registry readback")
        tested = manifest
        if selection:
            decision = selection["roles"][role]
            tested = decision["selected_attempt_manifest_digest"]
            require(re.fullmatch(DIGEST, tested), "Backend tested manifest")
            if decision["decision"] == "reuse":
                previous = selection["requested_previous"]
                artifact = handoff["artifacts"]["reuse_backend"]
                require(image["artifact"] == "reuse_backend" and build != selected
                        and all(str(previous[key]) == build[key] for key in ("run_id", "run_attempt"))
                        and previous["artifact_id"] == artifact["id"]
                        and previous["artifact_digest"] == artifact["digest"]
                        and re.fullmatch(DIGEST, selection["matching_build_inputs_digest"]),
                        "Backend reuse attribution")
            else:
                require(decision["decision"] in ("inputs-differ", "runtime-differs")
                        and image["artifact"] == "backend" and tested == manifest,
                        "Backend fallback attribution")
        else:
            require(image["artifact"] == "backend", "Backend schema 1 build")
        path = f"{role}/receipt.json"
        original = archive.document(f"producer-evidence/{path}", image["sha256"][path])
        require(original["source"] == build and original["role"] == role
                and original["manifest_digest"] == manifest
                and original["config_digest"] == binding["config_digest"], "Backend original build receipt")
        for kind in STATEMENTS:
            path = f"{role}/{kind}"
            check_subject(archive.document(f"producer-evidence/{path}", image["sha256"][path]), kind, manifest)
        scan_name = f"{role}.trivy.json"
        scan = archive.document(scan_name, qualification["reports"][scan_name].removeprefix("sha256:"))
        require(scan["Metadata"]["ImageID"] == binding["config_digest"]
                and scan["Metadata"]["DiffIDs"] == config["rootfs"]["diff_ids"], "Backend scan identity")
        check_scan(scan)
        components[role] = {**binding, "build": build, "build_tag": image["candidate_tag"],
                            "selected_attempt_manifest_digest": tested}
    return {"receipt_schema": schema, "selection": selected, "promotion": promotion,
            "handoff_digest": receipt["handoff_digest"], "qualification_digest": receipt["qualification_digest"],
            "components": components}


def workspace_receipt(archive, config_reader, now):
    publication = archive.document("publication.json")
    preflight = archive.document("preflight.json", publication["preflight_sha256"])
    review = archive.document("review.json", preflight["review_sha256"])
    require(publication["schema_version"] == preflight["schema_version"] == 1
            and publication["disposition"] == "registry-readback-verified"
            and preflight["disposition"] == "preflight-only"
            and re.fullmatch(REVISION, publication["workflow_sha"])
            and re.fullmatch(rf"https://github\.com/{UI}/actions/runs/[1-9][0-9]*/attempts/[1-9][0-9]*",
                             publication["workflow_run"]), "Workspace publication identity")
    source = producer(preflight["candidate"], UI, ".github/workflows/backend-compatibility.yml", now)
    require(int(source["run_id"]) == review["ui"]["run_id"]
            and int(source["run_attempt"]) == review["ui"]["run_attempt"]
            and preflight["candidate"]["id"] == review["ui"]["artifact_id"]
            and preflight["candidate"]["digest"] == review["ui"]["artifact_digest"]
            and all(preflight["quality"][key] == review["quality"][key]
                    for key in ("run_id", "run_attempt")), "Workspace reviewed attempts")
    for kind in ("runtime", "scan"):
        artifact = preflight["original_artifacts"][kind]
        unexpired(artifact, now)
        require(all(artifact[key] == review[kind][key] for key in ("id", "digest")),
                "Workspace reviewed original artifact")
    image = preflight["image"]
    binding, config = registry_binding(image, f"ghcr.io/erp4us-org/{WORKSPACE}", config_reader)
    manifest = image["manifest_digest"]
    compatibility = preflight["compatibility_backend"]
    tag = f"ghcr.io/erp4us-org/{WORKSPACE}:dev-{source['commit']}-{source['run_id']}-{source['run_attempt']}"
    require(image["role"] == WORKSPACE and binding["image"] == publication["reference"] == preflight["expected_reference"]
            and publication["tag_reference"] == preflight["tag_reference"] == tag
            and all(publication[key] == image[key] for key in ("manifest_digest", "config_digest"))
            and compatibility["repository"] == BACKEND and re.fullmatch(REVISION, compatibility["commit"])
            and config["config"]["Labels"]["org.opencontainers.image.revision"] == source["commit"],
            "Workspace image, source or compatibility identity")
    for kind in STATEMENTS:
        path = f"runtime/{kind}"
        check_subject(archive.document(path, image["sha256"][path]), kind, manifest)
    path = "scan/trivy.json"
    scan = archive.document(path, image["sha256"][path])
    require(scan["Metadata"]["DiffIDs"] == config["rootfs"]["diff_ids"], "Workspace scan identity")
    check_scan(scan)
    return {"component": binding, "build": source, "quality": preflight["quality"],
            "compatibility_backend": compatibility, "preflight_sha256": publication["preflight_sha256"],
            "publication": {key: publication[key] for key in ("workflow_run", "workflow_sha", "tag_reference")}}
