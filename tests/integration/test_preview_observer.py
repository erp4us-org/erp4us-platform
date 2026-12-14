"""Pure tests for the host observer's selection, sanitization and retention."""

import importlib.util
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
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
            return observer.encode([identifier * 64, owner, service, oneoff, str(replica)]) + b"\n"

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

    def test_v2_events_require_reviewed_code_and_exact_metadata(self):
        stamp = b"2026-03-01T12:30:45.123456789Z "
        start = 1_772_368_245_123
        policy = {"replay_waiting": {"severity": "warning", "correlation": True},
                  "rate_limited": {"severity": "info", "correlation": False}}
        correlation = b"4e80d550-66c3-46cf-a3af-befa04b7dc40"

        def parse(message):
            return observer.structured_event("worker", 2, stamp + message, start, start + 1, policy)

        self.assertEqual(parse(b"erp4us-diagnostic-v2 replay_waiting " + correlation), {
            "observed_at_unix_ms": start, "service": "worker", "replica": 2,
            "severity": "warning", "code": "replay_waiting", "correlation_id": correlation.decode(),
        })
        self.assertIsNone(parse(b"erp4us-diagnostic-v2 rate_limited")["correlation_id"])
        for line in [
            b"erp4us-diagnostic-v2 replay_waiting " + correlation + b" free text",
            b"erp4us-diagnostic-v2 replay_waiting fixture-credential",
            b"erp4us-diagnostic-v2 rate_limited " + correlation,
            b"erp4us-diagnostic-v2 unapproved_code",
            b"erp4us-diagnostic-v1 manufacturing_listening",
            b"erp4us-diagnostic-v2 replay_waiting ",
        ]:
            self.assertIsNone(parse(line))

    def test_event_log_failure_does_not_bridge_or_drop_another_service(self):
        catalog = {service: {"ready": {"severity": "info", "correlation": False}}
                   for service in ("worker", "reader")}
        feeds = observer.EventFeeds(["worker", "reader", "unconfigured"], catalog)
        sources = {"worker": {1: "a" * 64}, "reader": {1: "b" * 64}}
        now = 1_772_368_245_123
        anchor = feeds.poll(sources, now)
        self.assertEqual(anchor["worker"]["state"], "pending")
        self.assertEqual(anchor["unconfigured"]["state"], "unsupported")

        def logs(identifier, since, until, deadline):
            if identifier == "a" * 64:
                return [b"raw"] * (observer.MAX_LOG_LINES + 1)
            return [observer.wire_time(since).encode() + b" erp4us-diagnostic-v2 ready"]

        with patch.object(observer, "log_lines", side_effect=logs):
            report = feeds.poll(sources, now + 100)
        self.assertEqual(report["worker"]["gap"], "read_failed")
        self.assertIsNone(report["worker"]["window"])
        self.assertEqual(len(report["reader"]["window"]["records"]), 1)
        new = feeds.poll({"worker": sources["worker"], "reader": {}}, now + 2 * observer.FRESH_MS)
        self.assertEqual(new["worker"]["gap"], "read_failed")
        self.assertNotEqual(anchor["worker"]["window"]["generation"], new["worker"]["window"]["generation"])
        self.assertEqual(new["reader"]["gap"], "source_changed")
        self.assertEqual(new["reader"]["window"]["records"], [])

    def test_event_policy_denies_duplicates_and_services_outside_configuration(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "events.json"
            for catalog in (
                '{"version":1,"version":1,"services":{}}',
                '{"version":1,"services":{"foreign":{"ready":{"severity":"info","correlation":false}}}}',
                '{"version":1,"services":{"worker":{"ready":{"severity":"verbose","correlation":false}}}}',
            ):
                path.write_text(catalog)
                with self.assertRaises(ValueError):
                    observer.event_catalog(path, ["worker"])

    def test_release_metadata_requires_matching_project_and_projects_only_identity(self):
        project = "erp4us-diagnostics-test"
        args = SimpleNamespace(erpctl="erpctl", erpctl_root="/operator/fixture", project=project,
                               candidate=None)
        installed = {"platform_version": "0.2.0-nightly.1", "manifest_sha256": "a" * 64}
        report = {"project": "erp4us-other", "installed": installed,
                  "candidate": {"state": "not_configured"}}
        with patch.object(observer, "bounded_command", return_value=observer.encode(report)):
            self.assertEqual(observer.release_versions(args), {"state": "unavailable"})
        report["project"] = project
        report["installed"] = dict(installed, ignored="synthetic-canary")
        with patch.object(observer, "bounded_command", return_value=observer.encode(report)) as command:
            versions = observer.release_versions(args)
        self.assertEqual(versions["installed"], installed)
        self.assertNotIn(b"synthetic-canary", observer.encode(versions))
        self.assertEqual(command.call_args.args[0][-3:], ["runtime-versions", "--project", project])

    def test_build_projection_requires_both_observed_oci_digests(self):
        manifest = "sha256:" + "a" * 64
        image_config = "sha256:" + "b" * 64
        source = "c" * 40
        component = {
            "version": "0.3.2+exact", "image": f"example.invalid/owner@{manifest}",
            "build": {"manifest_digest": manifest, "config_digest": image_config,
                      "source_revision": source, "built_at": None},
        }
        descriptor = ["application/vnd.oci.image.manifest.v1+json", manifest]
        tagged = {"configured_image": "example.invalid/owner:latest", "image_config_digest": image_config}
        observer.project_build(tagged, descriptor, component, 1)
        self.assertEqual(tagged["component_build"], {
            "state": "verified", "version": "0.3.2+exact", "source_revision": source, "built_at": None,
        })
        for ref, config, selected in (
            ("example.invalid/owner:0.3.2", image_config, None),
            (component["image"], image_config, [descriptor[0], "sha256:" + "9" * 64]),
            (component["image"], "sha256:" + "8" * 64, descriptor),
            (component["image"], image_config, ["application/vnd.oci.image.index.v1+json", manifest]),
        ):
            instance = {"configured_image": ref, "image_config_digest": config}
            observer.project_build(instance, selected, component, 1)
            self.assertEqual(instance["component_build"], {"state": "unknown"})
        with patch.object(observer, "docker", return_value=observer.encode([component["image"]])):
            instance = {"configured_image": component["image"], "image_config_digest": image_config}
            observer.project_build(instance, None, component, 1)
            self.assertEqual(instance["image_manifest_digest"], manifest)
            self.assertEqual(instance["component_build"]["state"], "verified")

    def test_v3_versions_allowlist_component_fields_and_preserve_candidate_uncertainty(self):
        project = "erp4us-diagnostics-test"
        args = SimpleNamespace(erpctl="erpctl", erpctl_root="/operator/fixture", project=project,
                               candidate=None)
        component = {"version": "0.3.0", "image": "example.invalid/owner@sha256:" + "d" * 64,
                     "build": None, "unused": "synthetic-canary"}
        release = {"platform_version": "0.2.0-nightly.1", "manifest_sha256": "a" * 64,
                   "components": {"master-data": component, "mongo": component}}
        report = {"project": project, "installed": release, "candidate": dict(
            release, state="verified", relation="newer", compatibility="unknown",
        )}
        with patch.object(observer, "bounded_command", return_value=observer.encode(report)):
            result = observer.release_versions(args, provenance=True)
            self.assertEqual(result["candidate"]["compatibility"], "unknown")
            self.assertIsNone(result["installed"]["components"]["master-data"]["build"])
            self.assertNotIn(b"synthetic-canary", observer.encode(result))
            self.assertNotIn("components", observer.release_versions(args)["installed"])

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
        with patch.object(observer, "ARTIFACT_BYTES", 1024 + len(observer.encode(records[1])) + 1):
            window = observer.Window()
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
