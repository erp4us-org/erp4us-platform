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
ALPHA3_INTAKE = INTAKE_REPLAY["alpha3"].FROZEN_INTAKE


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
        for path in (INTAKE_REPLAY["INTAKE"], ALPHA3_INTAKE):
            with self.subTest(path=path.name), self.assertRaisesRegex(ValueError, "review schema"):
                document = path.read_bytes()
                PLANNER["read_review"](document, INTAKE_REPLAY["digest"](document),
                                       ROOT, INTAKE_REPLAY["PRODUCT_ROLES"])

    def test_alpha3_rejects_a_workspace_for_a_different_backend(self):
        intake = json.loads(ALPHA3_INTAKE.read_bytes())
        intake["workspace"] = self.intake["workspace"]
        with self.assertRaisesRegex(ValueError, "Workspace Backend revision"):
            INTAKE_REPLAY["check_alpha3_workspace"](intake, ROOT, self.profile)

    def test_alpha3_plan_projects_standard_roles_without_making_a_bundle(self):
        intake = json.loads(ALPHA3_INTAKE.read_bytes())
        observed = {
            role: {"image": "example.test/" + role + "@" + pair["manifest"],
                   "config_digest": pair["config"]}
            for role, pair in intake["published"].items()
        }
        stores = json.loads(INTAKE_REPLAY["STORE_REVIEW"].read_bytes())["stores"]
        principal = {"actor_id": "demo-subject", "platform_permissions": ["platform.health.read"]}
        plan = INTAKE_REPLAY["alpha3_operator_plan"](
            self.profile, observed, stores, principal, ["https://workspace.test", "https://auth.test", "18443"])
        self.assertEqual(plan["disposition"], "unsigned-review-only")
        self.assertEqual(plan["upgrade_paths"], [])
        self.assertFalse(plan["base_store_review_applies_to_candidate"])
        self.assertEqual(plan["private_edge"]["proposed_tcp_bind"], "127.0.0.1:18443")
        self.assertEqual(plan["private_edge"]["image_binding"], observed["workspace-ui"])
        self.assertEqual(plan["scoped_demo_oidc"]["public_config"], {
            "workspaceOrigin": "https://workspace.test",
            "issuer": "https://auth.test/realms/erp4us-alpha3-demo",
            "clientId": "erp4us-workspace",
        })
        self.assertEqual(plan["scoped_demo_oidc"]["principals"], {"demo-subject": principal})
        services = plan["base_services"]
        self.assertEqual(services.keys(), self.profile["services"].keys())
        self.assertEqual(services["workspace-ui"]["image"], plan["private_edge"]["image_binding"]["image"])
        self.assertEqual(services["mongo"]["image"], stores["mongo"]["image"])
        self.assertEqual(services["inventory-worker"]["config_digest"],
                         intake["published"]["inventory"]["config"])
        self.assertEqual(services["inventory-worker"]["base_command"], ["consume"])
        self.assertFalse(services["inventory-worker"]["one_shot"])
        self.assertTrue(services["inventory-seed"]["one_shot"])
        self.assertTrue(services["procurement-consumer-init"]["one_shot"])
        self.assertNotIn("environment", services["inventory-worker"])
        document = json.dumps(plan).encode()
        with self.assertRaisesRegex(ValueError, "review schema"):
            PLANNER["read_review"](document, INTAKE_REPLAY["digest"](document),
                                   ROOT, INTAKE_REPLAY["PRODUCT_ROLES"])

    def test_alpha3_plan_rejects_invalid_private_bindings(self):
        workspace, identity = "https://workspace.test", "https://auth.test"
        for parameters, message in (
            ([workspace, workspace, "18443"], "must be distinct"),
            ([workspace, identity + ":18443", "18443"], "canonical HTTPS DNS origin"),
            ([workspace, identity, "0.0.0.0:18443"], "edge loopback port"),
            ([workspace, identity, "65536"], "edge loopback port"),
        ):
            with self.subTest(parameters=parameters), self.assertRaisesRegex(ValueError, message):
                INTAKE_REPLAY["alpha3_operator_plan"](self.profile, {}, {}, {}, parameters)

    def test_fixed_version_finding_blocks_intake(self):
        report = {"Results": [{"Vulnerabilities": [{"FixedVersion": ""}]}]}
        INTAKE_REPLAY["check_scan"](report)
        report["Results"][0]["Vulnerabilities"][0]["FixedVersion"] = "1.2.3"
        with self.assertRaisesRegex(ValueError, "fixed-version gate"):
            INTAKE_REPLAY["check_scan"](report)
