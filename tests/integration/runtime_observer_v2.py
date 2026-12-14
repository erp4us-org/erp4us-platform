#!/usr/bin/env python3
"""Rehearse the v2 observer on the assigned disposable daemon, without building images."""

import argparse
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import tempfile
import time


ROOT = Path(__file__).resolve().parents[2]
IMAGE = "docker.io/library/busybox@sha256:66a6306db78bf2dbf3487f293aa8d6990d8e506fdffab9cc43fe422becf886e4"
CONFIG_DIGEST = "sha256:30ecbe1509090b38ef3260f3609d64d8261230464eaa4d235901db496e9647fb"
CORRELATION = "4e80d550-66c3-46cf-a3af-befa04b7dc40"
CANARY = "synthetic_do_not_publish"


def run(*args, env=None, capture=False, check=True):
    return subprocess.run(args, env=env, stdout=subprocess.PIPE if capture else subprocess.DEVNULL,
                          check=check, timeout=30)


def until(predicate, description, timeout=45):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if result := predicate():
            return result
        time.sleep(0.25)
    raise AssertionError(f"Timed out: {description}")


def rehearse(work, project, bind_reader):
    work.chmod(0o755)
    directory = work / "observation"
    directory.mkdir(mode=0o755)
    artifact = directory / "observation-v2.json"
    model = work / "compose.json"
    model.write_text(json.dumps({
        "services": {
            "worker": {
                "image": IMAGE, "platform": "linux/amd64", "restart": "on-failure:2",
                "environment": {"SYNTHETIC_VALUE": CANARY},
                "entrypoint": ["sh", "-ec",
                               "dd if=/dev/zero of=/measurement bs=4096 count=1 2>/dev/null; "
                               "while :; do "
                               f"echo 'erp4us-diagnostic-v2 job_ready {CORRELATION}'; "
                               f"echo 'erp4us-diagnostic-v2 job_ready {CANARY}'; "
                               f"echo 'erp4us-diagnostic-v2 {CANARY}'; echo '{CANARY}'; "
                               "sleep 1; done"],
                "volumes": ["sample:/sample"],
            },
            "diagnostics": {
                "image": IMAGE, "platform": "linux/amd64", "entrypoint": ["sleep", "600"],
                "user": "65534:65534", "read_only": True, "cap_drop": ["ALL"],
            },
            "inactive": {"image": IMAGE, "profiles": ["unused"]},
            "absent": {"image": IMAGE},
        },
        "volumes": {"sample": {}},
    }))
    catalog = work / "events.json"
    catalog.write_text(json.dumps({"version": 1, "services": {
        "worker": {"job_ready": {"severity": "info", "correlation": True}},
    }}))
    env = dict(os.environ, ERP4US_RUNTIME_OBSERVATION_DIR=str(directory))
    dc = ["docker", "compose", "--env-file", "/dev/null", "-p", project, "-f", model]
    with_reader = [*dc, "-f", ROOT / "infrastructure/compose/legacy/compose.runtime-observer.yaml"]
    observer = [sys.executable, "-B", ROOT / "scripts/observe-preview-runtime.py", "--project", project,
                "--compose-file", model, "--event-catalog", catalog, "--writable-layer-size"]
    run(*with_reader, "config", "--quiet", env=env)
    dc = with_reader if bind_reader else dc
    # Reuse the anonymous, digest-pinned image. No build or registry login.
    pinned = run("docker", "image", "inspect", IMAGE, "--format", "{{.Id}}", capture=True)
    assert pinned.stdout.decode().strip() == CONFIG_DIGEST
    decoys = []
    child = None

    def read():
        if not artifact.is_file():
            return {}
        payload = artifact.read_bytes()
        assert CANARY.encode() not in payload and str(work).encode() not in payload
        assert 0 < len(payload) <= 5 * 1024 * 1024 and artifact.stat().st_mode & 0o777 == 0o444
        return json.loads(payload)

    def worker():
        return read().get("services", {}).get("worker", {}).get("instances", [])

    def events():
        report = read().get("logs", {}).get("worker", {})
        return (report.get("window") or {}).get("records", [])

    try:
        run(*dc, "up", "-d", "--no-build", "--pull", "never",
            "--scale", "worker=2", "worker", "diagnostics", env=env)
        # A same-name foreign container and an unconfigured service in the
        # assigned project cannot become sources. A same-project one-off is ignored.
        for index, (owner, service, oneoff) in enumerate((
            (f"{project}-foreign", "worker", "False"),
            (project, "unconfigured", "False"),
            (project, "worker", "True"),
        )):
            name = f"{project}-observer-decoy-{index}"
            run("docker", "run", "-d", "--pull", "never", "--platform", "linux/amd64", "--network", "none",
                "--name", name, "--label", f"com.docker.compose.project={owner}",
                "--label", f"com.docker.compose.service={service}",
                "--label", f"com.docker.compose.oneoff={oneoff}",
                "--label", "com.docker.compose.container-number=1", IMAGE, "sleep", "600")
            decoys.append(name)

        child = subprocess.Popen([*observer, "--directory", directory], env=env)
        until(lambda: len(worker()) == 2, "two configured replicas")
        observed = read()
        assert set(observed["services"]) == {"worker", "diagnostics", "absent"}, observed["services"]
        assert observed["services"]["absent"] == {"state": "absent", "instances": []}
        assert observed["logs"]["diagnostics"]["state"] == "unsupported"
        assert observed["versions"] == {"state": "not_configured"}
        sample = until(lambda: next((row for row in worker()
                                    if row.get("cpu_percent", {}).get("state") == "available"
                                    and row.get("memory_bytes", {}).get("state") == "available"), None),
                       "Docker CPU and memory measurements")
        first_start = sample["started_at_unix_ms"]
        assert sample["state"] == "running" and sample["uptime_ms"] >= 0
        assert sample["configured_image"].endswith(IMAGE.partition("@")[1] + IMAGE.partition("@")[2])
        assert sample["image_config_digest"] == CONFIG_DIGEST
        assert sample["restart_count"] == {"state": "available", "value": 0}
        assert sample["cpu_percent"]["value"] >= 0 and sample["memory_bytes"]["value"] > 0
        assert sample["writable_layer_bytes"]["value"] >= 4096
        assert sample["volume_mount_count"] == 1 and sample["volume_used_bytes"]["state"] == "unsupported"
        record = until(lambda: next(iter(events()), None), "sanitized events after initial watermark")
        assert record["code"] == "job_ready" and record["severity"] == "info"
        assert record["service"] == "worker" and record["correlation_id"] == CORRELATION
        assert all(row["code"] == "job_ready" and row["correlation_id"] == CORRELATION for row in events())
        initial_generation = read()["logs"]["worker"]["window"]["generation"]
        assert run(*observer, "--directory", directory, env=env, check=False).returncode == 1
        if bind_reader:
            run(*dc, "exec", "-T", "diagnostics", "sh", "-ec",
                "d=/run/erp4us/runtime-observation; test -r \"$d/observation-v2.json\"; "
                "! touch \"$d/must-not-write\" 2>/dev/null && test ! -S /var/run/docker.sock", env=env)

        run(*dc, "stop", "-t", "1", "worker", env=env)
        until(lambda: len(worker()) == 2 and all(r["state"] == "exited" for r in worker()), "exited instances")
        assert all(row["cpu_percent"] == {"state": "exited", "value": None}
                   and row["uptime_ms"] is None for row in worker())
        run(*dc, "start", "worker", env=env)
        until(lambda: any(r["state"] == "running" and r["started_at_unix_ms"] > first_start
                          for r in worker()), "new running epoch")
        run(*dc, "up", "-d", "--no-deps", "--force-recreate", "--no-build", "--pull", "never",
            "--scale", "worker=2", "worker", env=env)
        until(lambda: (read()["logs"]["worker"].get("window") or {}).get("generation")
              not in (None, initial_generation) and read()["logs"]["worker"]["gap"] == "source_changed",
              "replacement creates an explicit event-history gap")

        child.send_signal(signal.SIGSTOP)
        stale = read()
        assert stale["expires_at_unix_ms"] == stale["observed_at_unix_ms"] + 30_000
        until(lambda: time.time_ns() // 1_000_000 >= stale["expires_at_unix_ms"],
              "publication expires while observer is suspended")
        assert read() == stale
        child.send_signal(signal.SIGCONT)
        until(lambda: read().get("observed_at_unix_ms", 0) > stale["observed_at_unix_ms"]
              and read()["logs"]["worker"]["gap"] == "poll_gap", "fresh scan and gap after suspension")

        denied = run(sys.executable, ROOT / "scripts/observe-preview-runtime.py", "--project", project,
                     "--service", "worker", "--snapshot", capture=True,
                     env=dict(env, DOCKER_HOST="tcp://127.0.0.1:2375"))
        assert json.loads(denied.stdout)["state"] == "unavailable"
    finally:
        try:
            if child is not None and child.poll() is None:
                child.send_signal(signal.SIGCONT)
                child.terminate()
                try:
                    child.wait(timeout=25)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait(timeout=5)
                    raise
                assert not artifact.exists()
        finally:
            try:
                if decoys:
                    run("docker", "rm", "-f", *decoys)
            finally:
                run(*dc, "down", "--volumes", env=env)


def rehearse_component_build(work, project):
    manifest = IMAGE.partition("@")[2]
    revision = "a" * 40
    expected = {"version": "0.4.2+fixture", "image": IMAGE, "build": {
        "manifest_digest": manifest, "config_digest": CONFIG_DIGEST,
        "source_revision": revision, "built_at": None,
    }}
    # A fixture for erpctl's trusted metadata output. Rust integration tests
    # exercise the real CLI and signed manifests separately.
    report = {"project": project,
              "candidate": {"state": "not_configured"},
              "installed": {"platform_version": "0.2.0-nightly.1", "manifest_sha256": "b" * 64,
                            "components": {"master-data": expected,
                                           "mongo": {"version": "8.0.38", "image": IMAGE, "build": None}}}}
    data = work / "erpctl-output.json"
    data.write_text(json.dumps(report))
    cli = work / "erpctl-fixture"
    cli.write_text(f"#!/bin/sh\nexec cat '{data}'\n")
    cli.chmod(0o700)
    model = work / "component-build.json"
    model.write_text(json.dumps({"services": {
        "master-data": {"image": IMAGE, "platform": "linux/amd64", "entrypoint": ["sleep", "60"]},
    }}))
    compose = ("docker", "compose", "--env-file", "/dev/null", "-f", model)
    observer = (sys.executable, "-B", ROOT / "scripts/observe-preview-runtime.py", "--project", project,
                "--compose-file", model, "--erpctl-root", work, "--erpctl", cli,
                "--component-provenance", "--snapshot")

    def sample():
        report = json.loads(run(*observer, capture=True).stdout)
        assert report["version"] == 3 and report["state"] == "fresh"
        return report["versions"], report["services"]["master-data"]["instances"][0]

    try:
        run(*compose, "up", "-d", "--no-build", "--pull", "never")
        versions, instance = sample()
        assert versions["installed"]["components"]["master-data"] == expected
        assert instance["image_manifest_digest"] == manifest
        assert instance["image_config_digest"] == CONFIG_DIGEST
        assert instance["component_build"] == {
            "state": "verified", "version": "0.4.2+fixture", "source_revision": revision, "built_at": None,
        }
        expected["build"]["config_digest"] = "sha256:" + "e" * 64
        data.write_text(json.dumps(report))
        versions, instance = sample()
        assert versions["installed"]["components"]["master-data"] == expected
        assert instance["image_config_digest"] == CONFIG_DIGEST
        assert instance["component_build"] == {"state": "unknown"}
    finally:
        run(*compose, "down", "--volumes")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--skip-bind-reader", action="store_true",
                        help="omit the live reader when the disposable daemon disallows bind mounts")
    args = parser.parse_args()
    project = os.environ.get("COMPOSE_PROJECT_NAME", "")
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,62}", project) or project in {"erp4us", "erp4us-preview"}:
        sys.exit("Set COMPOSE_PROJECT_NAME to the assigned disposable project")
    with tempfile.TemporaryDirectory(prefix="runtime-observer-v2-") as directory:
        rehearse(Path(directory), project, not args.skip_bind_reader)
        rehearse_component_build(Path(directory), project)
    print("Verified scoped runtime, resource measurements, redaction, expiry and recovery")
    print("Read-only consumer: " + ("Compose syntax only" if args.skip_bind_reader else "verified live"))
    print("Verified observed component provenance with exact Docker identity and synthetic signed-record output")
