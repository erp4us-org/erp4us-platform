"""Exercise rehearsal scenario, seed and evidence assertions without external services."""

import json
from pathlib import Path
import re
import runpy
import subprocess
import sys
import tempfile
import unittest


REHEARSAL = Path(__file__).resolve().parents[2] / "scripts/rehearsal"


class DevelopmentCatalogTests(unittest.TestCase):
    def setUp(self):
        self.v2 = runpy.run_path(str(REHEARSAL / "novamotion_v2.py"))

    def test_development_profile_totals_reach_the_owner_seed(self):
        for profile, expected in {"quick": (48, 24, 24), "rich": (10_000, 300, 150)}.items():
            with self.subTest(profile=profile):
                counts = self.v2["DEVELOPMENT_PROFILES"][profile]
                self.assertEqual(counts, expected)
                command = self.v2["seed_command"](["docker", "compose"], *counts)
                self.assertEqual(command, [
                    "docker", "compose", "run", "--rm", "-T", "--no-deps",
                    "-e", "ERP4US_NOVAMOTION_PROFILE=v2",
                    "-e", f"ERP4US_NOVAMOTION_ARTICLES={expected[0]}",
                    "-e", f"ERP4US_NOVAMOTION_CUSTOMERS={expected[1]}",
                    "-e", f"ERP4US_NOVAMOTION_SUPPLIERS={expected[2]}",
                    "master-data-catalog-seed",
                ])

    def test_overlay_is_reproducible_and_preserves_company_and_partner_keys(self):
        backend = Path(self.enterContext(tempfile.TemporaryDirectory()))
        manifest = backend / self.v2["MANIFEST"]
        manifest.parent.mkdir(parents=True)
        companies = [
            {"prefix": f"NM2-{code}", "organization": code, "customer": f"{code} customer",
             "supplier": f"{code} supplier", "families": ["original"] * 4}
            for code in ("AUT", "TIM", "TRD", "SVC", "USA", "CHN")
        ]
        data = {"tenant": "fixture", "companies": companies}
        manifest.write_text(json.dumps(data), encoding="utf-8")
        self.v2["apply_development_catalog"](backend)
        initial = manifest.read_bytes()
        self.v2["apply_development_catalog"](backend)
        self.assertEqual(manifest.read_bytes(), initial)
        changed = json.loads(initial)
        for company in changed["companies"]:
            names = company.pop("families")
            self.assertEqual(len(set(names)), 4)
        for company in companies:
            del company["families"]
        self.assertEqual(changed, data)


class NumberedReceiptHistoryTests(unittest.TestCase):
    def setUp(self):
        self.reconcile = runpy.run_path(str(REHEARSAL / "warehouse_history.py"))["reconcile_numbered_receipts"]
        item = {"sku": "NM2-AUT-00001", "revision": None}
        line = {**item, "purchase_line_id": "line", "pieces": "4", "unit": "EA"}
        entry = {"plan_id": "plan", "order": {"purchase_order_id": "order", "lines": [line]}}
        issued = {"state": "unknown", "through_receipt_sequence": None,
                  "received_pieces": None, "open_pieces": None}
        self.checkpoints = [(issued, entry)]
        self.lots = []
        self.rows = []
        for sequence, pieces, received, remaining in ((1, "1", "1", "3"), (2, "3", "4", "0")):
            receipt_id = f"receipt-{sequence}"
            status = {"through_receipt_sequence": sequence, "ordered_pieces": line["pieces"],
                      "received_pieces": received, "open_pieces": remaining, "unit": "EA"}
            self.checkpoints.append((status, entry))
            self.lots.append({"receipt_id": receipt_id, "pieces": pieces, "allocation_after": {
                "through_receipt_sequence": sequence, "plan_id": "plan", "purchase_order_id": "order",
                "purchase_line_id": "line", "receipt_allocated_pieces": received, "line_open_pieces": remaining,
            }})
            self.rows.insert(0, {"kind": "purchase-receipt", "item": item, "unit": "EA", "quantity": pieces,
                                 "warehouse_delta": pieces, "references": {"plan_id": "plan", "receipt_id": receipt_id}})

    def test_receipt_sequence_is_independent_of_journal_page_order(self):
        joined = self.reconcile(self.checkpoints, self.lots, self.rows)
        self.assertEqual(joined, [
            {"receipt_status": status, "journal_row": row}
            for (status, _), row in zip(self.checkpoints[1:], reversed(self.rows), strict=True)
        ])

    def test_rejects_correct_quantities_with_a_foreign_plan_reference(self):
        self.rows[0]["references"]["plan_id"] = "foreign"
        with self.assertRaisesRegex(AssertionError, "one journal row for the posted plan and receipt"):
            self.reconcile(self.checkpoints, self.lots, self.rows)

    def test_rejects_duplicate_movements_after_replay(self):
        with self.assertRaisesRegex(AssertionError, "exactly two journaled receipt lots"):
            self.reconcile(self.checkpoints, self.lots, self.rows + self.rows[:1])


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
