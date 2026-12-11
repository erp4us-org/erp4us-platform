"""Exercise receipt assembly and the existing signed bundle interface offline."""

import argparse
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
import unittest
from zipfile import ZipFile

from erpctl_signing import new_key, sign_statement, write_trust_policy


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from candidate_receipts import (Archive, BACKEND, UI, STATEMENTS, backend_receipt, digest)

PLANNER = ROOT / "scripts/plan-alpha-candidate.py"
PLAN = runpy.run_path(str(PLANNER))
ENCODE = PLAN["json_bytes"]
REV = "1" * 40
UI_REV = "2" * 40
PREVIOUS = "3" * 40
SDK = "4" * 40
DIGEST = "sha256:" + "d" * 64


def source(repo, commit, run):
    return {"repository": repo, "commit": commit, "run_id": str(run), "run_attempt": "1",
            "event": "push", "ref": "refs/heads/main"}


class Fixture:
    def __init__(self, path):
        self.path = path
        self.now = datetime.now(timezone.utc).replace(microsecond=0)
        self.reviewed = (self.now - timedelta(minutes=5)).isoformat()
        self.expiry = (self.now + timedelta(hours=1)).isoformat()
        self.diff_ids = [DIGEST]
        self.base_config = self.config()
        self.manifest = self.image(self.base_config)
        self.scan = {"Metadata": {"ImageID": self.base_config, "DiffIDs": self.diff_ids},
                     "Results": [{"Vulnerabilities": []}]}
        self.review = {
            "schema_version": 1, "decision": "review-only", "candidate_sha256": None,
            "receipts": {}, "backend_revision": REV, "ui_revision": UI_REV, "sdk_revision": SDK,
            "compose_sha256": digest(PLAN["PROFILE"].read_bytes()), "migration": "clean-install-only",
            "migrations_sha256": self.blob(b"fixture database bootstraps")[7:],
            "seed_sha256": self.blob(ENCODE({"version": 1}))[7:],
            "backend_lock_sha256": self.blob(f'source = "git+https://github.com/erp4us-org/erp4us-sdk?rev={SDK}#{SDK}"'.encode())[7:],
            "static_inputs": {}, "stores": {}, "reviewed_at": self.reviewed,
            "access": {"origins": {"workspace": "https://workspace.test", "identity": "https://auth.test"},
                       "private_access": "Synthetic authenticated forwarding on local loopback",
                       "stop_owner": "Fixture Operator", "expires_at": self.expiry, "store_reachability": {}},
            "release": {
                "platform_version": "0.1.0-alpha.42", "git_commit": "a" * 40, "created_at": self.now.isoformat(),
                "database_schemas": [{"component": "sales-order", "version": "1.0.0"}],
                "protocol_versions": [{"component": "sales-v1", "version": "2.0.0"}],
                "demo_dataset_version": "1.0.0", "min_erpctl_version": "0.1.0",
                "release_notes": "Synthetic private clean-install fixture.",
                "published_service_versions": dict.fromkeys(PLAN["PRODUCT_ROLES"] - PLAN["STORE_ROLES"], "1.0.0"),
            },
        }
        for name in PLAN["STATIC_INPUTS"]:
            target = path / "static" / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(name.encode())
            self.review["static_inputs"][name] = digest(target.read_bytes())
        self.identity()
        self.stores()
        self.backend()
        self.workspace()

    def blob(self, content):
        pin = digest(content)
        (self.path / pin).write_bytes(content)
        return "sha256:" + pin

    def config(self, revision=REV, *, architecture="amd64"):
        return self.blob(ENCODE({"os": "linux", "architecture": architecture, "rootfs": {"diff_ids": self.diff_ids},
                                "config": {"Labels": {"org.opencontainers.image.revision": revision,
                                                      "org.opencontainers.image.version": "1.0.0"}}}))

    def image(self, config):
        return self.blob(ENCODE({"schemaVersion": 2, "mediaType": "application/vnd.oci.image.manifest.v1+json",
                                 "config": {"digest": config}, "layers": [{"digest": DIGEST}]}))

    def archive(self, name, members):
        target = self.path / f"{name}.zip"
        with ZipFile(target, "w") as archive:
            for filename, content in members.items():
                archive.writestr(filename, ENCODE(content))
        self.review["receipts"][name] = digest(target.read_bytes())

    def statement(self, kind, manifest):
        return {"predicateType": STATEMENTS[kind], "subject": [{"digest": {"sha256": manifest[7:]}}]}

    def backend(self, *, reuse=False, expiry=None):
        selected = source(BACKEND, REV, 20)
        previous = source(BACKEND, PREVIOUS, 10)
        artifacts = {"backend": {"source": selected, "workflow": ".github/workflows/ci.yml",
                                 "expires_at": expiry or self.expiry, "id": 20, "digest": DIGEST}}
        if reuse:
            artifacts["reuse_backend"] = {**artifacts["backend"], "source": previous, "id": 10}
        handoff = {"schema_version": 2 if reuse else 1, "artifacts": artifacts, "images": [],
                   "disposition": "backend-preflight-only"}
        promotion = {"repository": BACKEND, "workflow_ref": f"{BACKEND}/.github/workflows/promote-backend-runtime.yml@refs/heads/main",
                     "sha": REV, "run_id": "21", "run_attempt": "1"}
        qualification = {"workflow_run": promotion, "completed_at": self.reviewed, "reports": {}}
        members, published, decisions = {}, [], {}
        for role in sorted(PLAN["BACKEND_ROLES"]):
            reused = reuse and role == "sales"
            original = previous if reused else selected
            config = self.config(PREVIOUS) if reused else self.base_config
            manifest = self.image(config)
            reference = f"ghcr.io/{BACKEND}-runtime-{role}@{manifest}"
            image = {"role": role, "optional": False, "artifact": "reuse_backend" if reused else "backend",
                     "platform": "linux/amd64", "manifest_digest": manifest, "config_digest": config,
                     "expected_reference": reference, "sha256": {},
                     "candidate_tag": f"dev-{original['commit']}-run-{original['run_id']}-1"}
            files = {"receipt.json": {"source": original, "role": role, "manifest_digest": manifest,
                                     "config_digest": config}}
            files.update({kind: self.statement(kind, manifest) for kind in STATEMENTS})
            for name, value in files.items():
                image["sha256"][f"{role}/{name}"] = digest(ENCODE(value))
                members[f"producer-evidence/{role}/{name}"] = value
            scan = f"{role}.trivy.json"
            members[scan] = {**self.scan, "Metadata": {**self.scan["Metadata"], "ImageID": config}}
            qualification["reports"][scan] = "sha256:" + digest(ENCODE(members[scan]))
            handoff["images"].append(image)
            published.append({**image, "registry_readback": {
                "reference": reference, "manifest_digest": manifest, "config_digest": config,
            }})
            decisions[role] = {"decision": "reuse" if reused else "runtime-differs",
                               "selected_attempt_manifest_digest": self.manifest}
        if reuse:
            handoff["candidate_selection"] = {
                "source": selected, "roles": decisions, "matching_build_inputs_digest": DIGEST,
                "requested_previous": {"run_id": 10, "run_attempt": 1, "artifact_id": 10, "artifact_digest": DIGEST},
            }
        qualification["handoff_digest"] = "sha256:" + digest(ENCODE(handoff))
        self.archive("qualification", {**members, "handoff.json": handoff, "qualification.json": qualification})
        self.archive("backend", {"backend-promotion.json": {
            **handoff, "disposition": "development-backend-ghcr-readback", "promotion": promotion,
            "images": published, "readback_completed_at": self.reviewed, "qualification": qualification,
            "handoff_digest": qualification["handoff_digest"],
            "qualification_digest": "sha256:" + digest(ENCODE(qualification)),
        }})

    def workspace(self, *, compatible=REV, architecture="amd64"):
        config = self.config(UI_REV, architecture=architecture)
        manifest = self.image(config)
        images = {f"runtime/{kind}": self.statement(kind, manifest) for kind in STATEMENTS}
        images["scan/trivy.json"] = self.scan
        ids = {"id": 33, "digest": DIGEST, "expires_at": self.expiry}
        quality = {"run_id": 34, "run_attempt": 1}
        review = {"ui": {"run_id": 33, "run_attempt": 1, "artifact_id": 33, "artifact_digest": DIGEST},
                  "quality": quality, "runtime": ids, "scan": ids}
        reference = f"ghcr.io/erp4us-org/workspace-ui@{manifest}"
        tag = f"ghcr.io/erp4us-org/workspace-ui:dev-{UI_REV}-33-1"
        preflight = {"schema_version": 1, "disposition": "preflight-only", "review_sha256": digest(ENCODE(review)),
                     "image": {"role": "workspace-ui", "manifest_digest": manifest, "config_digest": config,
                               "platform": "linux/amd64", "sha256": {k: digest(ENCODE(v)) for k, v in images.items()}},
                     "candidate": {**ids, "source": source(UI, UI_REV, 33),
                                   "workflow": ".github/workflows/backend-compatibility.yml"},
                     "compatibility_backend": {"repository": BACKEND, "commit": compatible}, "quality": quality,
                     "original_artifacts": {"runtime": ids, "scan": ids}, "expected_reference": reference,
                     "tag_reference": tag}
        self.archive("workspace", {**images, "review.json": review, "preflight.json": preflight, "publication.json": {
            "schema_version": 1, "disposition": "registry-readback-verified", "preflight_sha256": digest(ENCODE(preflight)),
            "reference": reference, "manifest_digest": manifest, "config_digest": config,
            "workflow_sha": UI_REV, "workflow_run": f"https://github.com/{UI}/actions/runs/35/attempts/1",
            "tag_reference": tag,
        }})

    def identity(self):
        ref = f"ghcr.io/erp4us-org/preview-keycloak@{self.manifest}"
        self.review["identity"] = {
            "manifest": self.manifest, "config": self.base_config,
            "backend_pin_sha256": self.blob(ENCODE({"image": ref, "source": REV}))[7:],
            "scan_sha256": self.blob(ENCODE({**self.scan, "ArtifactName": ref}))[7:],
            "sbom_sha256": self.blob(ENCODE({"packages": [{"name": ref, "externalRefs": [
                {"referenceType": "purl", "referenceLocator": f"pkg:oci/preview-keycloak@{self.manifest}?arch=amd64&"}
            ]}]}))[7:],
            "verified_provenance_sha256": self.blob(ENCODE([{"verificationResult": {"statement":
                self.statement("provenance.intoto.json", self.manifest)}}]))[7:],
        }

    def stores(self):
        for role in PLAN["STORE_ROLES"]:
            ref = f"docker.io/library/{role}@{self.manifest}"
            scan = {**self.scan, "ArtifactName": ref, "Trivy": {"Version": "0.76.2"}}
            scan_pin = digest(ENCODE(scan))
            (self.path / f"{role}.json").write_bytes(ENCODE({**scan, "ReportID": "fixture", "CreatedAt": self.reviewed}))
            self.review["stores"][role] = {
                "image": ref, "config_digest": self.base_config, "service_version": "2.0.0", "scan_sha256": scan_pin,
                "expires_at": self.expiry, "remediation": "https://github.com/erp4us-org/erp4us-platform/issues/98",
            }
            self.review["access"]["store_reachability"][role] = {
                "scan_sha256": scan_pin, "disposition": "accept-restricted-reachability",
                "reachability": "Synthetic internal listener, no host port",
            }


class DevelopmentCandidate(unittest.TestCase):
    def setUp(self):
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.work = Path(work.name)
        self.fixture = Fixture(self.work)
        self.review = self.fixture.review
        key, public = new_key(self.work, "fixture.pem")
        self.key = key
        self.trust = write_trust_policy(self.work / "policy.json", public)
        self.review["signing_policy_sha256"] = self.fixture.blob((self.work / "policy.json").read_bytes())[7:]
        self.paths = tuple(self.work / f"{name}.zip" for name in ("backend", "qualification", "workspace"))

    def invoke(self, output, review=None, *, denied=None):
        raw = ENCODE(self.review if review is None else review)
        document = self.work / "review.json"
        document.write_bytes(raw)
        started = time.monotonic()
        result = subprocess.run(
            [sys.executable, "-B", PLANNER, "--development-candidate", "--review", document,
             "--review-sha256", digest(raw), "--evidence-dir", self.work,
             "--backend-receipt", self.paths[0], "--backend-qualification", self.paths[1],
             "--workspace-receipt", self.paths[2], "--erpctl", ERPCTL, "--verifier", ERPCTL,
             "--minimum-free-bytes", "4096", "--output-dir", output], capture_output=True, timeout=30,
        )
        if denied:
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(denied, result.stderr.decode())
            self.assertFalse(output.exists())
        else:
            self.assertEqual(result.returncode, 0, result.stderr.decode())
        return time.monotonic() - started

    def test_deterministic_proposal_and_existing_signed_bundle(self):
        draft, repeated, bundle = (self.work / name for name in ("draft", "repeated", "bundle"))
        first = self.invoke(draft)
        second = self.invoke(repeated)
        self.assertFalse((draft / "manifest.json").exists())
        for path in draft.iterdir():
            self.assertEqual(path.read_bytes(), (repeated / path.name).read_bytes())
        proposal = json.loads((draft / "proposal.json").read_bytes())
        self.assertEqual(proposal["manifest"]["upgrade_paths"], [])
        self.assertEqual(proposal["manifest"]["compatible_architectures"], ["amd64"])
        approval = {**self.review, "decision": "approved-private", "candidate_sha256": "0" * 64}
        self.invoke(bundle, approval, denied="approved candidate proposal SHA-256")
        approval["candidate_sha256"] = digest((draft / "proposal.json").read_bytes())
        finalized = self.invoke(bundle, approval)
        self.assertEqual((bundle / "proposal.json").read_bytes(), (draft / "proposal.json").read_bytes())
        shutil.copyfile(ERPCTL, bundle / "erpctl")
        statement = self.work / "statement.json"
        sign_statement(self.work, bundle / "manifest.json", statement, self.key)
        work = self.work / "prepare"
        runner = [sys.executable, "-B", ROOT / "scripts/rehearse-alpha-product.py", "--domain-alpha-private",
                  "--erpctl", ERPCTL, "--manifest", bundle / "manifest.json", "--signature", statement,
                  "--bundle", bundle, "--inputs", self.work / "static", "--project", "candidate-fixture",
                  "--prepare-only"]
        subprocess.run([*runner, *self.trust, "--work", work], check=True, timeout=30)
        self.assertEqual(json.loads((work / "evidence.json").read_bytes())["outcome"], "prepared")
        # A separately pinned policy with the same signer still differs from the reviewed policy.
        alternative = self.work / "alternative-policy.json"
        alternative.write_bytes((self.work / "policy.json").read_bytes() + b"\n")
        denied = self.work / "wrong-policy"
        result = subprocess.run([*runner, "--work", denied, "--trust-policy", alternative,
                                 "--trust-sha256", digest(alternative.read_bytes())], timeout=30)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("candidate signing policy differs",
                      json.loads((denied / "evidence.json").read_bytes())["failure"])

        # Extracting and signing the draft's nested manifest cannot stand in for access approval.
        draft_manifest = self.work / "draft-manifest.json"
        draft_manifest.write_bytes(ENCODE(proposal["manifest"]))
        shutil.copyfile(ERPCTL, draft / "erpctl")
        sign_statement(self.work, draft_manifest, statement, self.key)
        result = subprocess.run(
            [ERPCTL, "release", "verify-bundle", "--domain-alpha-private", "--manifest", draft_manifest,
             "--signature", statement, "--bundle", draft, "--output", "json", *self.trust],
            capture_output=True, timeout=30,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(json.loads(result.stderr)["code"], "invalid_bundle")
        print(f"Fixture assembly (seconds): proposal {first:.3f}, repeat {second:.3f}, final {finalized:.3f}")

    def test_unchanged_digests_are_accepted_without_building(self):
        self.invoke(self.work / "first")
        self.review["release"]["platform_version"] = "0.1.0-alpha.43"
        self.invoke(self.work / "next")
        def images(name):
            return json.loads((self.work / name / "proposal.json").read_bytes())["manifest"]["images"]
        self.assertEqual(images("first"), images("next"))

    def test_incompatible_pair_wrong_architecture_and_stale_or_missing_receipts(self):
        output = self.work / "denied"
        self.fixture.workspace(compatible=PREVIOUS)
        self.invoke(output, denied="Workspace and Backend compatibility")
        self.fixture.workspace(architecture="arm64")
        self.invoke(output, denied="runtime config platform")
        self.fixture.workspace()
        self.fixture.backend(expiry=self.fixture.reviewed)
        self.invoke(output, denied="expired producer artifact")
        self.paths[2].unlink()
        self.invoke(output, denied="missing regular producer archive")

    def test_tampering_and_unsupported_upgrade(self):
        output = self.work / "denied"
        for key in ("seed_sha256", "migrations_sha256", "signing_policy_sha256"):
            review = {**self.review, key: "0" * 64}
            self.invoke(output, review, denied="regular evidence file")
        self.invoke(output, {**self.review, "migration": "upgrade-supported"}, denied="clean-install-only")
        changed = deepcopy(self.review)
        changed["release"]["upgrade_paths"] = [{"from": "0.1.0-alpha.41", "migration": "none"}]
        self.invoke(output, changed, denied="unexpected or missing intake fields")
        config = self.work / self.fixture.base_config[7:]
        original = config.read_bytes()
        config.write_bytes(original + b"\n")
        self.invoke(output, denied="registry document SHA-256 mismatch")
        config.write_bytes(original)
        target = self.work / "static" / sorted(PLAN["STATIC_INPUTS"])[0]
        target.write_bytes(b"tampered configuration")
        self.invoke(output, denied="candidate static input SHA-256")

    def test_expired_access_or_unreviewed_store_disposition(self):
        output = self.work / "denied"
        changed = deepcopy(self.review)
        changed["access"]["expires_at"] = self.fixture.reviewed
        self.invoke(output, changed, denied="candidate access expiry")
        changed = deepcopy(self.review)
        changed["access"]["store_reachability"]["mongo"]["scan_sha256"] = "0" * 64
        self.invoke(output, changed, denied="candidate store reachability disposition")

    def test_pending_backend_schema_2_preserves_both_attributions_in_fixture_only(self):
        self.fixture.backend(reuse=True)
        self.invoke(self.work / "denied", denied="Backend publication schema or disposition")
        pins = self.review["receipts"]
        def config_reader(manifest, config):
            self.assertEqual(PLAN["check_platform_manifest"](self.work, manifest), config)
            return PLAN["registry_document"](self.work, config)
        with Archive(self.paths[0], pins["backend"]) as receipt, Archive(self.paths[1], pins["qualification"]) as qualification:
            candidate = backend_receipt(receipt, qualification, config_reader, self.fixture.now, fixture_schema2=True)
        sales = candidate["components"]["sales"]
        self.assertEqual(sales["build"]["commit"], PREVIOUS)
        self.assertEqual(candidate["selection"]["commit"], REV)
        self.assertEqual(sales["selected_attempt_manifest_digest"], self.fixture.manifest)
        self.assertNotEqual(sales["image"].split("@")[1], self.fixture.manifest)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--erpctl", required=True, type=Path)
    ERPCTL = parser.parse_args().erpctl.resolve()
    unittest.main(argv=[sys.argv[0]])
