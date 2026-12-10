"""Verify the reviewed partial intake stays separate from a release plan."""

from io import BytesIO
import json
from pathlib import Path
import runpy
import sys
import unittest
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
INTAKE_REPLAY = runpy.run_path(str(ROOT / "scripts/review-alpha-intake.py"))
PLANNER = runpy.run_path(str(ROOT / "scripts/plan-alpha-candidate.py"))


class PartialAlphaIntake(unittest.TestCase):
    def setUp(self):
        self.document = INTAKE_REPLAY["INTAKE"].read_bytes()
        self.intake = json.loads(self.document)
        self.profile = json.loads(INTAKE_REPLAY["PROFILE"].read_bytes())

    def test_only_published_observations_bind_to_profile_services(self):
        observed = INTAKE_REPLAY["bindings"](self.intake, self.profile)
        for service, spec in self.profile["services"].items():
            role = spec["image_role"]
            if role in self.intake["published"]:
                self.assertTrue(observed[service].endswith("@" + self.intake["published"][role]["manifest"]))
            else:
                self.assertNotIn(service, observed)
        self.assertTrue({"mongo", "nats"} <= self.intake["blocked_roles"].keys())
        self.assertNotIn("registry", self.intake["published"])

    def test_workspace_must_match_backend(self):
        self.intake["workspace"]["backend_revision"] = "0" * 40
        with self.assertRaisesRegex(ValueError, "Workspace Backend revision"):
            INTAKE_REPLAY["bindings"](self.intake, self.profile)

    def test_workspace_preflight_cannot_be_substituted_for_publication(self):
        with ZipFile(BytesIO(), mode="w") as archive:
            archive.writestr("dry-run.json", '{"disposition": "local-transfer-verified"}')
            with self.assertRaisesRegex(ValueError, "immutable publication receipt"):
                INTAKE_REPLAY["check_workspace"](self.intake, archive, {})

    def test_release_planner_denies_partial_evidence_even_with_matching_hash(self):
        for path in (INTAKE_REPLAY["INTAKE"], INTAKE_REPLAY["ALPHA3_INTAKE"]):
            with self.subTest(path=path.name), self.assertRaisesRegex(ValueError, "review schema"):
                document = path.read_bytes()
                PLANNER["read_review"](document, INTAKE_REPLAY["digest"](document),
                                       ROOT, INTAKE_REPLAY["PRODUCT_ROLES"])

    def test_alpha3_partial_report_rejects_a_workspace_fallback(self):
        intake = json.loads(INTAKE_REPLAY["ALPHA3_INTAKE"].read_bytes())
        intake["workspace"] = self.intake["workspace"]
        with self.assertRaisesRegex(ValueError, "Alpha.3 partial intake"):
            INTAKE_REPLAY["alpha3_report"](intake, ROOT)

    def test_fixed_version_finding_blocks_intake(self):
        report = {"Results": [{"Vulnerabilities": [{"FixedVersion": ""}]}]}
        INTAKE_REPLAY["check_scan"](report)
        report["Results"][0]["Vulnerabilities"][0]["FixedVersion"] = "1.2.3"
        with self.assertRaisesRegex(ValueError, "fixed-version gate"):
            INTAKE_REPLAY["check_scan"](report)
