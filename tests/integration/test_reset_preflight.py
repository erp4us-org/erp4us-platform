"""Verify reset scope and launcher diagnostics without access to a Docker daemon."""

from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import Mock, patch


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts/rehearsal"))
from reset_preflight import FILES, LABEL, PROJECT, Refused, preflight, verify
from reset_reseed_ci import run_launcher


class LauncherDiagnosticsTests(unittest.TestCase):
    @patch("reset_reseed_ci.subprocess.check_output")
    @patch("reset_reseed_ci.subprocess.run")
    def test_failure_reports_only_fixed_project_states(self, run, snapshot):
        run.return_value.returncode = 17
        snapshot.return_value = b"preview-identity running\nprocurement unexpected-fixture-value\n"
        output = StringIO()
        with redirect_stdout(output), self.assertRaisesRegex(RuntimeError, r"demo-start\.sh failed \(exit 17\)"):
            run_launcher(Path("/disposable/backend"), {}, "start", timeout=10)
        self.assertIn("preview-identity=running", output.getvalue())
        self.assertIn("procurement=not observed", output.getvalue())
        self.assertNotIn("unexpected-fixture-value", output.getvalue())
        self.assertEqual(run.call_args.kwargs["stdout"], subprocess.DEVNULL)
        self.assertEqual(run.call_args.kwargs["stderr"], subprocess.DEVNULL)
        self.assertEqual(snapshot.call_args.kwargs["timeout"], 5)

    @patch("reset_reseed_ci.subprocess.check_output", side_effect=OSError("unavailable"))
    @patch("reset_reseed_ci.subprocess.run", side_effect=subprocess.TimeoutExpired("synthetic", 10))
    def test_timeout_remains_failure_when_project_snapshot_is_unavailable(self, _run, _snapshot):
        with redirect_stdout(StringIO()), self.assertRaisesRegex(
            RuntimeError, r"timeout after 10s.*project states unavailable",
        ):
            run_launcher(Path("/disposable/backend"), {}, "reset", timeout=10)


class ResetPreflightTests(unittest.TestCase):
    def setUp(self):
        self.backend = Path("/disposable/backend")
        self.files = ",".join(str(self.backend / path) for path in FILES)
        stores = {
            "mongo": ("mongo-data", "/data/db"),
            "nats": ("jetstream-data", "/data"),
            "preview-identity": ("preview-identity-data", "/opt/keycloak/data"),
        }
        self.model = {"name": PROJECT, "volumes": {}, "services": {}}
        self.containers = {}
        self.volumes = {}
        self.attachments = {}
        for service, (key, target) in stores.items():
            name = f"{PROJECT}_{key}"
            self.model["volumes"][key] = {"name": name}
            self.model["services"][service] = {
                "volumes": [{"source": key, "target": target, "type": "volume"}],
            }
            self.containers[service] = [
                PROJECT, str(self.backend), self.files, service, "False", "fixture-image",
                [{"Type": "volume", "Destination": target, "RW": True, "Name": name}],
            ]
            self.volumes[name] = ["local", "local", 0, PROJECT, key, False]
            self.attachments[f"volume={name}"] = {service}
        self.attachments[f"label={LABEL}project={PROJECT}"] = set(self.containers)
        self.inventory = Mock()
        self.inventory.project_volumes.return_value = set(self.volumes)
        self.inventory.containers.side_effect = self.attachments.__getitem__
        self.inventory.container.side_effect = self.containers.__getitem__
        self.inventory.volume.side_effect = self.volumes.__getitem__

    def verify(self):
        verify(self.backend, self.model, self.inventory)

    def test_accepts_exact_project_and_local_volume_ownership(self):
        self.verify()

    @patch("reset_preflight.compose_model")
    def test_denies_wrong_project_or_profile_before_docker(self, compose_model):
        for project, profile in ((PROJECT + "-other", "default"), (PROJECT, "operator"), ("", "default")):
            with self.subTest(project=project, profile=profile), self.assertRaisesRegex(Refused, "select project"):
                preflight(self.backend, project, profile)
        compose_model.assert_not_called()

    def test_denies_external_custom_or_driver_backed_model(self):
        definition = self.model["volumes"]["mongo-data"]
        for settings in ({"external": True}, {"name": "unscoped"}, {"driver_opts": {"device": "/shared"}}):
            with self.subTest(settings=settings), self.assertRaisesRegex(Refused, "external, redirected or non-local"):
                definition.update(settings)
                try:
                    self.verify()
                finally:
                    definition.clear()
                    definition["name"] = f"{PROJECT}_mongo-data"

    def test_denies_ambiguity_after_compose_down(self):
        self.attachments[f"label={LABEL}project={PROJECT}"].clear()
        with self.assertRaisesRegex(Refused, "must still be attached"):
            self.verify()

    def test_denies_extra_project_volume(self):
        self.inventory.project_volumes.return_value.add(f"{PROJECT}_unknown")
        with self.assertRaisesRegex(Refused, "contains extra volumes"):
            self.verify()

    def test_denies_volume_used_by_foreign_container(self):
        self.attachments[f"volume={PROJECT}_mongo-data"].add("other-project-stopped-container")
        with self.assertRaisesRegex(Refused, "foreign container attachment"):
            self.verify()

    def test_denies_mismatched_label_or_driver_options(self):
        name = f"{PROJECT}_mongo-data"
        self.volumes[name][4] = "unrelated"
        with self.assertRaisesRegex(Refused, "ownership labels"):
            self.verify()
        self.volumes[name][4] = "mongo-data"
        self.volumes[name][2] = 1
        with self.assertRaisesRegex(Refused, "driver options"):
            self.verify()

    def test_denies_same_project_from_another_checkout(self):
        self.containers["mongo"][1] = "/another/checkout"
        with self.assertRaisesRegex(Refused, "another checkout"):
            self.verify()

    def test_denies_changed_store_and_unrecognized_mongo_volume(self):
        self.model["services"]["mongo"]["image"] = "fixture-image"
        name = "a" * 64
        mounts = self.containers["mongo"][-1]
        mounts.append({"Type": "volume", "Destination": "/data/configdb", "RW": True, "Name": name})
        self.attachments[f"volume={name}"] = {"mongo"}
        self.volumes[name] = ["local", "local", 0, "", "", True]
        self.verify()
        self.volumes[name][-1] = False
        with self.assertRaisesRegex(Refused, "not an Engine-created anonymous volume"):
            self.verify()
        mounts[0]["Name"] = "other-project-mongo-data"
        with self.assertRaisesRegex(Refused, "unexpected store"):
            self.verify()
