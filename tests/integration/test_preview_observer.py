"""Pure tests for the host observer's selection, sanitization and retention."""

import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch


MODULE = Path(__file__).resolve().parents[2] / "scripts/observe-preview-runtime.py"
spec = importlib.util.spec_from_file_location("preview_observer", MODULE)
observer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(observer)


class ObservationTests(unittest.TestCase):
    def test_configured_inventory_scopes_and_distinguishes_ambiguous_services(self):
        project = "erp4us-diagnostics-test"

        def line(identifier, owner, service, oneoff, replica):
            return f"{identifier * 64}\t{owner}\t{service}\t{oneoff}\trunning\t{replica}\n".encode()

        rows = (line("a", project, "worker", "False", 2)
                + line("b", project, "worker", "False", 1)
                + line("c", project, "worker", "True", 1)
                + line("d", "other", "worker", "False", 1)
                + line("e", project, "unconfigured", "False", 1)
                + line("f", project, "ambiguous", "False", 1) * 2)
        with patch.object(observer, "docker", return_value=rows) as command:
            inventory = observer.configured_inventory(
                project, ("worker", "stopped", "ambiguous"), 1,
            )
        self.assertIn(f"label=com.docker.compose.project={project}", command.call_args.args[0])
        self.assertEqual(inventory, {"worker": {1: "b" * 64, 2: "a" * 64}, "stopped": {},
                                     "ambiguous": None})

    def test_cpu_uses_real_deltas_and_keeps_zero_distinct_from_missing(self):
        sample = {"cpu_stats": {"online_cpus": 4, "system_cpu_usage": 500,
                                "cpu_usage": {"total_usage": 200}},
                  "precpu_stats": {"system_cpu_usage": 100, "cpu_usage": {"total_usage": 100}}}
        self.assertEqual(observer.cpu_percent(sample), observer.measure("available", 100.0))
        sample["cpu_stats"]["cpu_usage"]["total_usage"] = 100
        self.assertEqual(observer.cpu_percent(sample), observer.measure("available", 0.0))
        sample["precpu_stats"].clear()
        self.assertEqual(observer.cpu_percent(sample), observer.measure("unavailable"))

    def test_exited_instance_preserves_start_and_restarts_without_running_metrics(self):
        with patch.object(observer, "docker", return_value=(
            b'exited\t2026-03-01T12:30:45Z\t0\t"busybox:synthetic"\tsha256:' + b"a" * 64 + b"\tv\n"
        )), patch.object(observer, "resource_metrics") as stats:
            instance = observer.observe_instance(1, "b" * 64, 1, False)
        stats.assert_not_called()
        self.assertEqual(instance["state"], "exited")
        self.assertEqual(instance["started_at_unix_ms"], 1_772_368_245_000)
        self.assertIsNone(instance["uptime_ms"])
        self.assertEqual(instance["restart_count"], observer.measure("available", 0))
        self.assertEqual(instance["memory_bytes"], observer.measure("exited"))
        self.assertEqual(instance["writable_layer_bytes"], observer.measure("unsupported"))
        self.assertEqual(instance["volume_mount_count"], 1)

    def test_inventory_excludes_foreign_one_shot_and_unlisted_containers(self):
        project = "erp4us-diagnostics-test"
        def line(identifier, owner, service, oneoff, state):
            return f"{identifier * 64}\t{owner}\t{service}\t{oneoff}\t{state}\n".encode()

        wanted = line("a", project, "manufacturing", "False", "exited")
        others = (line("b", project, "master-data", "True", "running")
                  + line("c", "another-project", "article-relay", "False", "running")
                  + line("d", project, "nats", "False", "running"))
        with patch.object(observer, "docker", return_value=wanted + others) as command:
            inventory, containers = observer.inventory(project)
        self.assertIn(f"label=com.docker.compose.project={project}", command.call_args.args[0])
        self.assertEqual(inventory, {"manufacturing": "present_exited",
                                     "article-relay": "absent", "master-data": "absent"})
        self.assertEqual(containers, {"manufacturing": "a" * 64})
        for ambiguous in (wanted + wanted, line("a", project, "manufacturing", "False", "paused")):
            with patch.object(observer, "docker", return_value=ambiguous):
                with self.assertRaises(observer.ObservationFailed):
                    observer.inventory(project)

    def test_canaries_never_enter_the_artifact(self):
        timestamp = b"2026-03-01T12:30:45.123456789Z "
        valid = timestamp + b"erp4us-diagnostic-v1 manufacturing_listening"
        lines = [
            valid, valid + b" synthetic-fixture-payload-122", valid + b"\r",
            timestamp + b"erp4us-diagnostic-v1 relay_connected", b"synthetic-fixture-credential-122",
            timestamp + b"x" * 2048, valid.replace(b"123456789", b"124000000"),
        ]
        start = 1_772_368_245_123
        with patch.object(observer, "docker", return_value=b"\n".join(lines) + b"\n"):
            records = observer.new_records({"manufacturing": "a" * 64}, start, start + 1)
        self.assertEqual(len(records), 1)
        window = observer.Window()
        window.add(records, start + 1)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            observer.publish(path, "erp4us-diagnostics-test", start + 1, None, window)
            payload = (path / "observation-v1.json").read_bytes()
            self.assertNotIn(b"synthetic-fixture-", payload)
            self.assertNotIn(b"x" * 100, payload)
            self.assertNotIn(b"a" * 64, payload)
            self.assertEqual(json.loads(payload)["logs"]["records"], records)
            observer.publish(path, "erp4us-diagnostics-test", start + 2, None, None)
            self.assertIsNone(json.loads((path / "observation-v1.json").read_bytes())["logs"])
            self.assertFalse((path / "observation.next").exists())

    def test_byte_and_age_eviction_advance_the_retained_start(self):
        now = observer.DAY_MS * 2
        entry = {"service": "manufacturing", "severity": "info", "code": "manufacturing_listening"}
        records = [dict(entry, observed_at_unix_ms=now - age) for age in (observer.DAY_MS, 2, 1)]
        window = observer.Window()
        with patch.object(observer, "ARTIFACT_BYTES", 1024 + len(observer.encode(records[1])) + 1):
            window.add(records, now)
        self.assertEqual(window.first, 2)
        self.assertEqual(json.loads(window.encode())["records"], records[-1:])
        window.add([], now + observer.DAY_MS)
        self.assertEqual(window.first, 3)
        self.assertEqual(json.loads(window.encode())["records"], [])

    def test_snapshot_uses_project_inventory_and_emits_only_known_log_records(self):
        project = "erp4us-diagnostics-test"
        row = f"{'a' * 64}\t{project}\tmanufacturing\tFalse\trunning\n".encode()
        logs = (b"2026-03-01T12:30:45.123Z erp4us-diagnostic-v1 manufacturing_listening\n"
                b"2026-03-01T12:30:45.123Z synthetic-fixture-credential-122\n")
        observed_at = 1_772_368_245_124
        with patch.object(observer, "docker", side_effect=[row, logs]), patch.object(
            observer.time, "time_ns", return_value=observed_at * 1_000_000,
        ):
            result = observer.snapshot(project)
        self.assertEqual(result["observed_at_unix_ms"], observed_at)
        self.assertEqual(result["services"]["manufacturing"], "present_running")
        self.assertEqual(result["records"], [{
            "observed_at_unix_ms": observed_at - 1, "service": "manufacturing",
            "severity": "info", "code": "manufacturing_listening",
        }])


if __name__ == "__main__":
    unittest.main()
