"""Exercise the scenario and seed-profile validation without Docker or external checkouts."""

import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest


REHEARSAL = Path(__file__).resolve().parents[2] / "scripts/rehearsal"


class RehearsalScenarioTests(unittest.TestCase):
    def setUp(self):
        work = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.inventory = work / "scenario.json"
        self.scenario = json.loads((REHEARSAL / "scenario-v1.json").read_text(encoding="utf-8"))
        runtime = (REHEARSAL / "runtime.sh").read_text(encoding="utf-8")
        runtime_pins = dict(re.findall(r"^(backend|ui)_revision=([a-f0-9]{40})$", runtime, re.MULTILINE))
        backend = work / "backend"
        ui = work / "ui"
        self.command = [
            sys.executable, str(REHEARSAL / "validate_scenario.py"), str(self.inventory),
            str(backend), runtime_pins["backend"],
            str(ui), runtime_pins["ui"],
        ]
        backend_paths = set(self.scenario["backend"]["fixtures"])
        backend_paths.update(seed["source"] for seed in self.scenario["seeds"].values())
        for stage in self.scenario["stages"].values():
            backend_paths.update(stage.get("backend_tests", []))
        for root, paths in ((backend, backend_paths), (ui, self.scenario["ui"]["fixtures"])):
            for path in paths:
                fixture = root / path
                fixture.parent.mkdir(parents=True, exist_ok=True)
                fixture.touch()
        self.backend = backend
        self.ui = ui

    def validate(self):
        self.inventory.write_text(json.dumps(self.scenario), encoding="utf-8")
        return subprocess.run(self.command, capture_output=True, text=True, check=False)

    def test_valid_inventory_describes_exercised_and_unsupported_stages(self):
        result = self.validate()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("manual_draft [exercised]", result.stdout)
        self.assertIn("supplier_confirmation_preview [exercised]", result.stdout)
        self.assertIn("supplier_confirmation_apply [exercised]", result.stdout)
        self.assertIn("delivery [unsupported]", result.stdout)

    def test_rejects_mismatched_backend_or_ui_pin(self):
        for name in ("backend", "ui"):
            with self.subTest(source=name):
                original = self.scenario[name]["revision"]
                self.scenario[name]["revision"] = "0" * 40
                result = self.validate()
                self.scenario[name]["revision"] = original
                self.assertEqual(result.returncode, 1)
                self.assertEqual(result.stdout, "")
                self.assertIn(f"{name}.revision does not match rehearsal pin", result.stderr)

    def test_rejects_missing_seed_owner_test_or_ui_fixture(self):
        for root, path in (
            (self.backend, self.scenario["seeds"]["inventory-seed"]["source"]),
            (self.backend, "tests/integration/procurement_manual_preview.py"),
            (self.backend, "tests/integration/procurement_supplier_confirmation.py"),
            (self.ui, "tests/diagnostics-observer.spec.ts"),
            (self.ui, "tests/manual-purchase-live.spec.ts"),
        ):
            with self.subTest(path=path):
                fixture = root / path
                fixture.unlink()
                result = self.validate()
                fixture.touch()
                self.assertEqual(result.returncode, 1)
                self.assertEqual(result.stdout, "")
                self.assertIn(f"missing or out-of-checkout source file: {path}", result.stderr)

    def test_seed_profile_rejects_unsupported_inputs_before_checkout(self):
        baseline = json.loads((REHEARSAL / "seed-profile-v1.json").read_text(encoding="utf-8"))
        for changes, error in (
            ({"schema_version": True}, "unsupported seed profile schema_version"),
            ({"profile": "novamotion-group"}, "pinned owners only support novamotion-v1"),
            ({"company_multiplier": 6}, "expected schema_version, profile and expected_counts"),
            ({"expected_counts": baseline["expected_counts"] | {"companies": 6}}, "exactly one company"),
            ({"expected_counts": baseline["expected_counts"] | {"articles": 10_000}}, "at most 50"),
        ):
            with self.subTest(changes=changes):
                self.inventory.write_text(json.dumps(baseline | changes), encoding="utf-8")
                result = subprocess.run(
                    [sys.executable, "-B", str(REHEARSAL / "material_allocation.py"), "--check-config",
                     "--supplier-quote", "--configured-units", "--saved-offers",
                     "--seed-profile", str(self.inventory)],
                    capture_output=True, text=True, check=False,
                )
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, "")
                self.assertIn(error, result.stderr)
