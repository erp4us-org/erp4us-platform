"""Verify the development-only risk policy without downloading or running images."""

from copy import deepcopy
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import runpy
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
PLAN = runpy.run_path(str(ROOT / "scripts/plan-alpha-candidate.py"))


def sha(data):
    return hashlib.sha256(data).hexdigest()


class RestrictedAlphaPlanner(unittest.TestCase):
    def setUp(self):
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.work = Path(work.name)
        self.erpctl = self.work / "erpctl"
        self.erpctl.write_bytes(b"synthetic executable identity")
        self.now = datetime.now(timezone.utc).replace(microsecond=0)
        publication = json.loads(PLAN["PUBLICATIONS"].read_bytes())
        config = {"os": "linux", "architecture": "amd64", "rootfs": {"diff_ids": ["sha256:" + "a" * 64]}}
        config_digest = self.blob(config)
        manifest_digest = self.blob({
            "schemaVersion": 2, "mediaType": "application/vnd.oci.image.manifest.v1+json",
            "config": {"digest": config_digest}, "layers": [],
        })
        for pins in publication["published"].values():
            pins.update(manifest=manifest_digest, config=config_digest)
        for name in publication["static_inputs"]:
            path = self.work / "static" / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(name.encode())
            publication["static_inputs"][name] = sha(name.encode())
        index = self.work / "publications.json"
        index.write_text(json.dumps(publication))
        stub = patch.dict(PLAN["restricted_plan"].__globals__, {"PUBLICATIONS": index})
        stub.start()
        self.addCleanup(stub.stop)
        model, bindings, roles = PLAN["compose_profile"]()
        self.policy = {"profile": "restricted-development-alpha", "stores": {},
                       "reviewed_at": self.timestamp(-1),
                       "publications_sha256": sha(index.read_bytes())}
        for role in roles:
            if role in PLAN["STORE_ROLES"]:
                image = f"docker.io/library/{role}@{manifest_digest}"
                raw = {
                    "ArtifactName": image, "Metadata": {"ImageID": config_digest,
                                                       "DiffIDs": config["rootfs"]["diff_ids"]},
                    "Trivy": {"Version": "0.76.2"}, "Results": [{"Vulnerabilities": [{"FixedVersion": "9.0.0"}]}],
                }
                self.policy["stores"][role] = {
                    "image": image, "config_digest": config_digest, "scan_sha256": sha(PLAN["json_bytes"](raw)),
                    "service_version": "1.0.0", "expires_at": self.timestamp(3),
                    "remediation": "https://github.com/erp4us-org/erp4us-platform/issues/98",
                }
                raw.update(ReportID="untrusted run identifier", CreatedAt=self.timestamp(0))
                (self.work / f"{role}.json").write_text(json.dumps(raw))
            else:
                package = {"workspace-ui": role, "preview-identity": "preview-keycloak"}.get(
                    role, f"erp4us-runtime-{role}")
                image = f"ghcr.io/erp4us-org/{package}@{manifest_digest}"
            for binding in bindings:
                if binding["image_role"] == role:
                    model["services"][binding["service"]]["image"] = image
        self.policy["compose_sha256"] = sha(PLAN["json_bytes"](model))
        self.release = {key: None for key in ("platform_version", "git_commit", "created_at",
                                             "database_schemas", "protocol_versions", "release_notes",
                                             "min_erpctl_version")}
        self.release.update(demo_dataset_version="1.0.0", published_service_versions=dict.fromkeys(
            publication["published"], "1.0.0"))

    def blob(self, value):
        raw = PLAN["json_bytes"](value)
        digest = sha(raw)
        (self.work / digest).write_bytes(raw)
        return "sha256:" + digest

    def timestamp(self, days):
        return (self.now + timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")

    def plan(self, policy=None, raw=None, pin=None):
        raw = raw if raw is not None else PLAN["json_bytes"](self.policy if policy is None else policy)
        return PLAN["restricted_plan"](raw, pin or sha(raw), self.work, self.erpctl, 4096,
                                       deepcopy(self.release))

    def test_scoped_report_allowed_only_in_restricted_plan(self):
        files = self.plan()
        inventory = json.loads(files["inventory.json"])
        self.assertEqual(inventory["compose_sha256"], self.policy["compose_sha256"])
        raw = PLAN["json_bytes"](self.policy)
        with self.assertRaisesRegex(ValueError, "review schema"):
            PLAN["read_review"](raw, sha(raw), self.work, PLAN["PRODUCT_ROLES"])

    def test_review_pin_shape_and_validity(self):
        with self.assertRaisesRegex(ValueError, "risk review SHA"):
            self.plan(pin="0" * 64)
        with self.assertRaisesRegex(ValueError, "duplicate JSON key"):
            self.plan(raw=b'{"profile":1,"profile":2}')
        for key, value, error in (
            ("reviewed_at", self.timestamp(1), "expiry"),
            ("stores", {}, "unexpected or missing"),
            ("compose_sha256", "0" * 64, "synthetic topology"),
            ("publications_sha256", "0" * 64, "static input pins"),
        ):
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, error):
                self.plan({**self.policy, key: value})
        for days in (-1, 8):
            policy = deepcopy(self.policy)
            policy["stores"]["mongo"]["expires_at"] = self.timestamp(days)
            with self.subTest(days=days), self.assertRaisesRegex(ValueError, "expiry"):
                self.plan(policy)

    def test_wrong_report_subject_and_changed_findings(self):
        path = self.work / "mongo.json"
        original = json.loads(path.read_bytes())
        for key, value, error in (
            ("ArtifactName", "docker.io/library/mongo:latest", "scan subject"),
            ("Results", [{"Vulnerabilities": []}], "scan digest"),
        ):
            path.write_text(json.dumps({**original, key: value}))
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, error):
                self.plan()
