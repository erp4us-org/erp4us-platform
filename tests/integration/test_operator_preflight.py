import copy
import hashlib
import io
import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts/rehearsal"))

import operator_preflight as operator
import operator_resources as resources
from reset_reseed_ci import LauncherBuildRateLimited, LauncherExit, launcher_diagnostic, run_launcher, start_preview


class OperatorLauncherTest(unittest.TestCase):
    @patch("reset_reseed_ci.launcher_checkpoint", return_value="no containers")
    def test_failed_launcher_reports_fixed_labels_only(self, _checkpoint):
        with TemporaryDirectory() as directory:
            backend = Path(directory)
            (backend / "fixture.sh").write_text(
                "printf '%s\\n' 'curl: (22) The requested URL returned error: 429' >&2\n"
                "printf '%s\\n' 'target preview-identity: failed to solve: synthetic-private-marker'\n"
                "exit 1\n",
                encoding="utf-8",
            )
            with patch.object(sys, "stdout", new_callable=io.StringIO) as stdout:
                with self.assertRaises(LauncherBuildRateLimited) as failure:
                    run_launcher(backend, {}, "start", timeout=5, launcher="fixture.sh", diagnose=True)
            message = (
                "Pinned fixture.sh failed (exit 1); Preview identity image build failed; "
                "HTTP 429 observed in launcher output; no containers"
            )
            self.assertEqual(str(failure.exception), message)
            self.assertEqual(stdout.getvalue(), message + "\n")

    def test_diagnostic_ignores_earlier_output_and_does_not_echo_unknown_errors(self):
        output = io.BytesIO(b"target preview-identity: failed to solve: " + b"x" * (32 * 1024)
                            + b"\nunknown error: synthetic-private-marker")
        self.assertEqual(launcher_diagnostic(output), ("no recognized terminal diagnostic", False))

    @patch("reset_reseed_ci.launcher_checkpoint", return_value="no containers")
    def test_operator_only_retries_the_reported_early_build_failure_with_429(self, _checkpoint):
        for build_failure, rate_limit in ((True, True), (True, False), (False, True)):
            with self.subTest(build_failure=build_failure, rate_limit=rate_limit), TemporaryDirectory() as directory:
                backend = Path(directory)
                inventory = Mock()
                inventory.docker.return_value = ""
                marker = backend / "started"
                (backend / "fixture.sh").write_text(
                    "[ ! -e started ] || exit 0\n"
                    "touch started\n"
                    + ("echo 'failed to solve: registry request failed'\n" if build_failure else "")
                    + ("echo 'unexpected HTTP status code: 429 Too Many Requests' >&2\n" if rate_limit else "")
                    + "exit 1\n",
                    encoding="utf-8",
                )
                with patch.object(sys, "stdout", new_callable=io.StringIO) as stdout:
                    if build_failure and rate_limit:
                        start_preview(backend, {}, inventory, cold=True, launcher="fixture.sh", diagnose=True)
                        self.assertEqual(inventory.docker.call_count, 3)
                        self.assertIn("Retrying cold Preview start once", stdout.getvalue())
                    else:
                        with self.assertRaises(LauncherExit):
                            start_preview(backend, {}, inventory, cold=True, launcher="fixture.sh", diagnose=True)
                        inventory.docker.assert_not_called()
                self.assertTrue(marker.exists())


class OperatorPreflightTest(unittest.TestCase):
    def setUp(self):
        self.runtime = {
            service: {f"{container}/tcp": [{"HostIp": "127.0.0.1", "HostPort": str(host)}]}
            for service, (host, container) in operator.PUBLICATIONS.items()
        }
        self.runtime["mongo"] = {"27017/tcp": None}
        self.runtime["nats"] = {"4222/tcp": None}
        self.bound = {4200: {"127.0.0.1"}, 9443: {"127.0.0.1"}}

    def test_exact_engine_publications_and_optional_userspace_socket(self):
        operator.verify_publications(self.runtime, self.bound)

    def test_refuses_missing_or_wildcard_angular_and_owner_listeners(self):
        for port, addresses in [(4200, set()), (4200, {"*"}), (9443, {"[::]", "127.0.0.1"})]:
            with self.subTest(port=port, addresses=addresses):
                with self.assertRaisesRegex(operator.Refused, "host listener"):
                    operator.verify_publications(self.runtime, dict(self.bound) | {port: addresses})

    def test_refuses_store_publication_or_changed_owner_mapping(self):
        for service, port, mapping in [
            ("mongo", "27017/tcp", {"HostIp": "127.0.0.1", "HostPort": "27017"}),
            ("sales", "8092/tcp", {"HostIp": "0.0.0.0", "HostPort": "8092"}),
            ("preview-identity", "8443/tcp", {"HostIp": "127.0.0.1", "HostPort": "8443"}),
        ]:
            with self.subTest(service=service, mapping=mapping):
                runtime = copy.deepcopy(self.runtime)
                runtime[service][port] = [mapping]
                with self.assertRaisesRegex(operator.Refused, "Docker port publication"):
                    operator.verify_publications(runtime, self.bound)

    def test_refuses_missing_owner(self):
        del self.runtime["sales"]
        with self.assertRaisesRegex(operator.Refused, "missing published Preview service"):
            operator.verify_publications(self.runtime, self.bound)

    @patch.object(operator.platform, "system", return_value="Linux")
    @patch.object(operator.platform, "machine", return_value="aarch64")
    def test_refuses_unqualified_architecture_before_tools(self, _machine, _system):
        with self.assertRaisesRegex(operator.Refused, "Linux amd64"):
            operator.preflight(Path("/unused"), Path("/unused"), {})

    @patch.object(operator.platform, "system", return_value="Linux")
    @patch.object(operator.platform, "machine", return_value="x86_64")
    def test_refuses_environment_overrides(self, _machine, _system):
        for key in ("DOCKER_HOST", "ERP4US_PORT", "npm_config_registry"):
            with self.subTest(key=key):
                with self.assertRaisesRegex(operator.Refused, "fresh shell"):
                    operator.preflight(Path("/unused"), Path("/unused"), {key: "synthetic-override"})

    @patch.object(operator, "command")
    def test_refuses_stale_and_modified_sources(self, command):
        for git_results in [("wrong-revision",), (operator.BACKEND, "nested/"),
                            (operator.BACKEND, "", " M compose.yaml"),
                            (operator.BACKEND, "", "!! .erp4us-preview/")]:
            with self.subTest(git_results=git_results):
                command.side_effect = git_results
                with self.assertRaisesRegex(operator.Refused, "fresh checkout root"):
                    operator.verify_source(Path("/unused"), operator.BACKEND, "Cargo.lock", {})

    @patch.object(operator, "command", side_effect=[operator.BACKEND, "", ""])
    @patch.object(operator, "read_command", return_value=b"synthetic pinned lock\n")
    def test_hashes_git_lock_and_refuses_worktree_mismatch(self, read, command):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            lockfile = root / "Cargo.lock"
            lockfile.write_bytes(read.return_value)
            self.assertEqual(operator.verify_source(root, operator.BACKEND, lockfile.name, {}),
                             hashlib.sha256(read.return_value).hexdigest())
            command.side_effect = [operator.BACKEND, "", ""]
            lockfile.write_text("synthetic changed lock\n")
            with self.assertRaisesRegex(operator.Refused, "working lockfile differs"):
                operator.verify_source(root, operator.BACKEND, lockfile.name, {})

    def test_requires_exact_public_metadata_without_echoing_payload(self):
        expected = {"issuer": operator.ISSUER, "clientId": operator.CLIENT_ID}
        operator.verify_browser_metadata(json.dumps(expected))
        for changed in (
            {"issuer": operator.ISSUER.replace("127.0.0.1", "localhost")},
            {"clientId": "synthetic-private-marker"},
            {"executionPreview": True},
        ):
            with self.subTest(changed=changed):
                with self.assertRaisesRegex(operator.Refused, "^unexpected public OIDC metadata at the default UI origin$"):
                    operator.verify_browser_metadata(json.dumps(expected | changed))

    @patch.object(operator.Inventory, "docker")
    def test_projects_container_stats_by_service_without_container_ids(self, docker):
        inventory = operator.Inventory(Path("/unused"), {})
        docker.return_value = "synthetic-container-id\t3.30%\t123.4MiB / 4GiB\n"
        self.assertEqual(operator.container_stats(inventory, {"synthetic-container-id": "manufacturing"}), {
            "manufacturing": {"cpu_percent": 3.3, "memory_usage_and_limit": "123.4MiB / 4GiB"},
        })
        docker.return_value = "synthetic-container-id\t3.30%\tsynthetic-private-marker\n"
        with self.assertRaisesRegex(operator.Refused, "^Docker did not report numeric CPU and memory stats$"):
            operator.container_stats(inventory, {"synthetic-container-id": "manufacturing"})

    def test_resource_snapshot_keeps_shared_device_bytes_separate(self):
        with TemporaryDirectory() as directory:
            workspace = Path(directory)
            docker_root = workspace / "docker"
            docker_root.mkdir()
            usage = resources.resources(workspace, docker_root)
        self.assertTrue(usage["disk_paths_share_device"])
        self.assertGreater(usage["workspace_free_bytes"], 0)
        self.assertGreater(usage["docker_root_free_bytes"], 0)
        self.assertEqual({key for key in usage if "free_bytes" in key},
                         {"workspace_free_bytes", "docker_root_free_bytes"})
        self.assertGreaterEqual(usage["total_memory_bytes"], usage["available_memory_bytes"])

    @patch.object(operator.time, "sleep", side_effect=KeyboardInterrupt)
    @patch.object(operator, "check_running", return_value={"private-container-id": "manufacturing"})
    @patch.object(operator, "container_stats", side_effect=operator.Refused("synthetic-private-marker"))
    @patch.object(operator, "docker_data_root")
    def test_idle_sample_handles_early_stop_and_unavailable_container_stats(self, docker_root, *_):
        with TemporaryDirectory() as directory, patch.object(sys, "stdout", new_callable=io.StringIO) as stdout:
            docker_root.return_value = Path(directory)
            operator.sample_phase(Path(directory), {}, "idle", 30)
            start, phase = map(json.loads, stdout.getvalue().splitlines())
            self.assertEqual(start["sample_window_seconds"], 30)
            self.assertTrue(phase["stopped_by_operator"])
            self.assertIsNone(phase["containers"])
            self.assertNotIn("private", stdout.getvalue())

    @patch.object(resources, "Event")
    @patch.object(resources, "cpu_ticks", side_effect=[(100, 25), (200, 45), (300, 125)])
    @patch.object(resources, "resources")
    def test_phase_reports_intermediate_peaks_and_endpoint_headroom(self, usage, _ticks, event):
        usage.side_effect = [
            {"available_memory_bytes": 100, "workspace_free_bytes": 500, "docker_root_free_bytes": 400},
            {"available_memory_bytes": 50, "workspace_free_bytes": 350, "docker_root_free_bytes": 300},
            {"available_memory_bytes": 80, "workspace_free_bytes": 400, "docker_root_free_bytes": 320},
        ]
        event.return_value.wait.side_effect = [False, True]
        with resources.measure(Path("/unused"), Path("/unused")) as phase:
            pass
        self.assertEqual(phase["sample_count"], 3)
        self.assertEqual(phase["sampled_minimum"], {
            "available_memory_bytes": 50, "workspace_free_bytes": 350, "docker_root_free_bytes": 300,
        })
        self.assertEqual(phase["host_cpu_busy_percent"], 50.0)
        self.assertEqual(phase["sampled_peak_host_cpu_busy_percent"], 80.0)
