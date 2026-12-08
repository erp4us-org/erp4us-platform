"""Verify reset scope and launcher diagnostics without access to a Docker daemon."""

from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts/rehearsal"))
from reset_preflight import FILES, LABEL, PROJECT, Refused, preflight, verify
from reset_reseed_ci import LauncherExit, prepare_qualified_launcher, run_launcher, start_preview


class LauncherDiagnosticsTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.backend = Path(directory.name)

    @patch("reset_reseed_ci.write_qualified_identity_override")
    def test_qualified_launcher_changes_only_identity_start(self, override):
        source = self.backend / "scripts/demo-start.sh"
        source.parent.mkdir()
        original = "#!/bin/sh\ncompose up --build -d preview-identity\ncompose up --build -d master-data\n"
        source.write_text(original)

        launcher = prepare_qualified_launcher(self.backend, {})

        override.assert_called_once_with(self.backend, {}, self.backend / ".platform-ci-qualified-identity.yaml")
        self.assertEqual(source.read_text(), original)
        self.assertEqual((self.backend / launcher).read_text(),
                         "#!/bin/sh\ncompose -f .platform-ci-qualified-identity.yaml up --no-build -d preview-identity\n"
                         "compose up --build -d master-data\n")

    @patch("reset_reseed_ci.write_qualified_identity_override")
    def test_qualified_launcher_refuses_changed_identity_start(self, override):
        source = self.backend / "scripts/demo-start.sh"
        source.parent.mkdir()
        source.write_text("#!/bin/sh\ncompose up -d preview-identity\n")

        with self.assertRaisesRegex(RuntimeError, "Pinned launcher identity startup has changed"):
            prepare_qualified_launcher(self.backend, {})

        override.assert_not_called()

    def assert_failure_summary(self, expected, action="start", failure_type=LauncherExit):
        output = StringIO()
        with redirect_stdout(output), self.assertRaises(failure_type) as failure:
            run_launcher(self.backend, {}, action, timeout=10)
        self.assertEqual(str(failure.exception), expected)
        self.assertEqual(output.getvalue(), expected + "\n")

    @patch("reset_reseed_ci.subprocess.check_output")
    @patch("reset_reseed_ci.subprocess.run")
    def test_cold_start_failure_before_public_metadata_suppresses_command_output(self, run, snapshot):
        run.return_value = subprocess.CompletedProcess(
            ["sh", "scripts/demo-start.sh"], 17,
            stdout=b"fixture-password=synthetic-stdout", stderr=b"fixture-token=synthetic-stderr",
        )
        snapshot.return_value = b""
        self.assert_failure_summary(
            "Pinned demo-start.sh failed (exit 17); public OIDC metadata=absent; "
            "preview-identity=not observed, procurement=not observed, inventory-worker=not observed, "
            "mongo=not observed, mongo-init=not observed, delivery-init=not observed"
        )
        run.assert_called_once_with(
            ["sh", "scripts/demo-start.sh"], cwd=self.backend, env={}, timeout=10,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )

    @patch("reset_reseed_ci.subprocess.check_output")
    @patch("reset_reseed_ci.subprocess.run")
    def test_failed_init_and_unhealthy_container_report_only_bounded_project_states(self, run, snapshot):
        metadata = self.backend / "ui/public/demo-oidc.json"
        metadata.parent.mkdir(parents=True)
        metadata.write_text("synthetic-metadata-not-for-output\n")
        run.return_value.returncode = 1
        snapshot.return_value = (
            b"preview-identity\trunning\tUp 3 seconds\n"
            b"mongo\trunning\tUp 20 seconds (unhealthy)\n"
            b"mongo-init\texited\tExited (17) 2 seconds ago\n"
            b"delivery-init\texited\tExited (0) 2 seconds ago\n"
            b"procurement\tsynthetic-unexpected-state\tUp 3 seconds (unhealthy)\n"
            b"synthetic-other-service\trunning\tUp 3 seconds (unhealthy)\n"
        ) * 100
        self.assert_failure_summary(
            "Pinned demo-start.sh failed (exit 1); public OIDC metadata=present; "
            "preview-identity=running, procurement=not observed, inventory-worker=not observed, "
            "mongo=running (unhealthy), mongo-init=exited (nonzero), delivery-init=exited"
        )
        snapshot.assert_called_once()
        self.assertIn(f"label={LABEL}project={PROJECT}", snapshot.call_args.args[0])
        self.assertEqual(snapshot.call_args.kwargs["timeout"], 5)
        self.assertEqual(snapshot.call_args.kwargs["stderr"], subprocess.DEVNULL)

    @patch("reset_reseed_ci.subprocess.check_output")
    @patch("reset_reseed_ci.subprocess.run", side_effect=subprocess.TimeoutExpired(
        "synthetic reset arguments", 10, stderr=b"synthetic launcher error",
    ))
    def test_timeout_remains_failure_when_project_snapshot_is_unavailable(self, _run, snapshot):
        for error in (
            OSError("synthetic Docker error"),
            subprocess.TimeoutExpired("synthetic Docker arguments", 5, output=b"synthetic Docker output"),
        ):
            with self.subTest(error=type(error).__name__):
                snapshot.side_effect = error
                self.assert_failure_summary(
                    "Pinned demo-reset.sh failed (timeout after 10s); public OIDC metadata=absent; "
                    "project states unavailable", action="reset", failure_type=RuntimeError,
                )

    @patch("reset_reseed_ci.subprocess.check_output")
    @patch("reset_reseed_ci.subprocess.run")
    def test_success_skips_failure_snapshot(self, run, snapshot):
        run.return_value.returncode = 0
        run_launcher(self.backend, {}, "start", timeout=10)
        snapshot.assert_not_called()

    @patch("reset_reseed_ci.time.monotonic", side_effect=[100, 220, 221])
    @patch("reset_reseed_ci.run_launcher", side_effect=[LauncherExit("early exit"), None])
    def test_cold_start_retries_once_on_empty_fixture_with_remaining_budget(self, launch, _clock):
        inventory = Mock()
        inventory.docker.return_value = ""
        output = StringIO()
        with redirect_stdout(output):
            start_preview(self.backend, {}, inventory, cold=True)
        self.assertIn("Retrying cold Preview start once", output.getvalue())
        self.assertEqual([attempt.kwargs["timeout"] for attempt in launch.call_args_list], [2400, 2279])
        self.assertEqual(inventory.docker.call_count, 3)

    @patch("reset_reseed_ci.time.monotonic", return_value=100)
    @patch("reset_reseed_ci.run_launcher")
    def test_start_does_not_retry_with_an_existing_volume_or_after_reseed(self, launch, _clock):
        inventory = Mock()
        inventory.docker.side_effect = ["", "synthetic-store-id\n"]
        launch.side_effect = LauncherExit("early exit")
        with self.assertRaisesRegex(RuntimeError, "disposable daemon has volumes"):
            start_preview(self.backend, {}, inventory, cold=True)
        launch.assert_called_once()

        inventory.reset_mock()
        launch.reset_mock()
        with self.assertRaises(LauncherExit):
            start_preview(self.backend, {}, inventory, cold=False)
        launch.assert_called_once()
        inventory.docker.assert_not_called()

    @patch("reset_reseed_ci.time.monotonic", return_value=100)
    @patch("reset_reseed_ci.run_launcher")
    def test_start_does_not_retry_a_timeout_or_a_second_failure(self, launch, _clock):
        inventory = Mock()
        inventory.docker.return_value = ""
        launch.side_effect = RuntimeError("timeout")
        with self.assertRaisesRegex(RuntimeError, "timeout"):
            start_preview(self.backend, {}, inventory, cold=True)
        launch.assert_called_once()
        inventory.docker.assert_not_called()

        launch.reset_mock(side_effect=True)
        launch.side_effect = [LauncherExit("first exit"), LauncherExit("second exit")]
        with redirect_stdout(StringIO()), self.assertRaisesRegex(LauncherExit, "second exit"):
            start_preview(self.backend, {}, inventory, cold=True)
        self.assertEqual(launch.call_count, 2)

    @patch("reset_reseed_ci.run_launcher", side_effect=LauncherExit("start failed"))
    def test_start_does_not_retry_after_the_early_window_or_with_public_metadata(self, launch):
        inventory = Mock()
        with patch("reset_reseed_ci.time.monotonic", side_effect=[100, 401]), self.assertRaises(LauncherExit):
            start_preview(self.backend, {}, inventory, cold=True)
        launch.assert_called_once()

        launch.reset_mock()
        metadata = self.backend / "ui/public/demo-oidc.json"
        metadata.parent.mkdir(parents=True)
        metadata.touch()
        with self.assertRaises(LauncherExit):
            start_preview(self.backend, {}, inventory, cold=True)
        launch.assert_called_once()
        inventory.docker.assert_not_called()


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
