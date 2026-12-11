"""Rehearse read-only reset planning against a disposable single-store project."""

import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
from uuid import uuid4

from erpctl_signing import FIXTURE, new_key, sign_statement, write_trust_policy


IMAGE = "docker.io/library/busybox@sha256:66a6306db78bf2dbf3487f293aa8d6990d8e506fdffab9cc43fe422becf886e4"


def write_json(path, value):
    with path.open("w") as stream:
        json.dump(value, stream)
    path.chmod(0o600)


def rehearse(cli, work, project):
    config = work / "docker"
    config.mkdir()
    env = {key: value for key, value in os.environ.items() if not key.startswith("COMPOSE_")}
    env["DOCKER_CONFIG"] = str(config)

    def run(*args):
        return subprocess.run(args, env=env, text=True, capture_output=True, timeout=90, check=False)

    def docker(*args):
        result = run("docker", *args)
        assert result.returncode == 0, (args, result.stderr)
        return result.stdout.strip()

    def erpctl(*args, denied=None):
        result = run(cli, "--root", root, "--output", "json", *args)
        if denied:
            assert result.returncode and not result.stdout, result
            assert json.loads(result.stderr)["code"] == denied, result
            return
        assert result.returncode == 0, result
        return json.loads(result.stdout)

    root = work / "deployment"
    erpctl("init", "--profile", "demo")
    deployment = erpctl("config", "show")["deployment_id"]
    key, public = new_key(work, "demo.pem")
    trust = write_trust_policy(work / "policy.json", public)

    document = json.loads(FIXTURE.read_bytes())
    repository, digest = IMAGE.split("@")
    document["images"] = [{
        "service": "demo-store", "service_version": "1.0.0", "repository": repository, "digest": digest,
    }]
    document["demo_dataset_version"] = "1.0.0"

    def signed(name, manifest):
        source, statement = work / f"{name}.json", work / f"{name}.statement.json"
        write_json(source, manifest)
        sign_statement(work, source, statement, key)
        return source, statement

    manifest, statement = signed("effective", document)
    update_document = {
        **document, "platform_version": "9.0.0-nightly.1",
        "images": [{**document["images"][0], "digest": "sha256:" + "1" * 64}],
        "upgrade_paths": [{"from": document["platform_version"], "migration": "none"}],
    }
    update, update_statement = signed("update", update_document)
    release = ("--manifest", manifest, "--signature", statement, *trust)
    target = ("--deployment-id", deployment, *release)
    candidate = ("--update-manifest", update, "--update-signature", update_statement)

    erpctl("reset", "plan", *target, denied="invalid_reset_registration")
    erpctl("reset", "plan", "--deployment-id", str(uuid4()), *release, denied="invalid_reset_target")
    lock = root / "operation.lock"
    with lock.open("r+") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        erpctl("reset", "plan", *target, denied="operation_locked")
    for name, code in (
        ("alpha.intent.json", "alpha_lifecycle_unsupported"),
        ("alpha.installed.json", "alpha_lifecycle_unsupported"),
        ("alpha.compose.json", "invalid_reset_target"),
        ("alpha.component.incomplete.json", "invalid_reset_target"),
        ("restart-agent.json", "invalid_reset_target"),
        ("restart-receipts-v1.json", "invalid_reset_target"),
        ("update.incomplete", "recovery_required"),
        ("restore.incomplete", "recovery_required"),
    ):
        state = root / name
        write_json(state, {})
        try:
            erpctl("reset", "plan", *target, denied=code)
        finally:
            state.unlink()
    demo_root = root
    for profile in ("production", "development"):
        root = work / profile
        erpctl("init", "--profile", profile)
        other = erpctl("config", "show")["deployment_id"]
        erpctl("reset", "plan", "--deployment-id", other, *release, denied="invalid_reset_target")
    root = demo_root

    labels = {
        "io.erp4us.deployment-id": deployment,
        "io.erp4us.profile": "demo",
        "io.erp4us.dataset": "synthetic",
    }
    instance = str(uuid4())
    model = {
        "services": {"demo-store": {
            "image": IMAGE, "command": ["sleep", "infinity"], "network_mode": "none",
            "labels": labels, "volumes": ["data:/data"],
        }},
        "volumes": {"data": {"driver": "local", "labels": {
            **labels, "io.erp4us.volume-instance-id": instance,
        }}},
    }
    model_path = root / "demo-reset.compose.json"
    write_json(model_path, model)
    compose = ("compose", "--project-name", project, "--project-directory", root,
               "--env-file", "/dev/null", "--file", model_path)
    for kind in ("container", "volume", "network"):
        args = ("--all",) if kind == "container" else ()
        assert not docker(kind, "ls", "-q", *args,
                          "--filter", f"label=com.docker.compose.project={project}"), kind
    volume = f"{project}_data"
    assert volume not in docker("volume", "ls", "-q").splitlines()
    docker("image", "pull", "--platform", "linux/amd64", IMAGE)
    try:
        docker(*compose, "up", "-d", "--no-build", "--pull", "never")
        container = docker(*compose, "ps", "-aq", "--no-trunc", "demo-store")
        created = docker("volume", "inspect", "--format", "{{.CreatedAt}}", volume)
        registration_path = root / "demo-reset.json"
        record = {
            "schema_version": 1, "deployment_id": deployment, "profile": "demo",
            "dataset": "synthetic", "project": project, "daemon_id": docker("info", "--format", "{{.ID}}"),
            "effective_manifest_sha256": hashlib.sha256(manifest.read_bytes()).hexdigest(),
            "container_id": container, "volume_instance_id": instance, "volume_created_at": created,
        }
        write_json(registration_path, record)
        docker("exec", container, "sh", "-ec", "echo retained-fixture >/data/marker")

        same = erpctl("reset", "plan", *target)
        assert same["plan"]["mode"] == "same_image_reset", same
        assert same["plan"]["effective"]["reference"] == IMAGE and same["plan"]["optional_update"] is None
        assert same["plan"]["execution_authorized"] is False
        assert same["plan"]["stop_candidates"][0]["container_id"] == container
        assert same["plan"]["store_candidates"] == [{
            "volume": volume, "instance_id": instance, "created_at": created, "mount": "/data",
        }]
        assert same["plan"]["prerequisites"] == [
            "close_admission_and_drain_writes", "revoke_demo_sessions_and_verify_rejection",
            "stop_registered_service_and_verify_no_writers",
            "revalidate_ownership_under_lock_and_prove_recovery_ready", "replace_only_registered_demo_store",
            "start_selected_image_with_admission_closed", "seed_versioned_synthetic_dataset",
            "pass_owner_readiness_and_business_smoke", "reopen_admission_only_after_pass",
        ]
        approval = ("--expected-plan-sha256", same["plan_sha256"])
        assert erpctl("reset", "preflight", *target, *approval) == same
        changed = erpctl("reset", "plan", *target, *candidate)
        assert changed["plan"]["mode"] == "reset_with_update"
        assert changed["plan"]["optional_update"]["reference"] == repository + "@sha256:" + "1" * 64
        assert changed["plan"]["prerequisites"][0] == "prefetch_and_verify_optional_update_before_maintenance"
        assert erpctl("reset", "preflight", *target, *candidate,
                      "--expected-plan-sha256", changed["plan_sha256"]) == changed
        erpctl("reset", "preflight", *target, *candidate, *approval, denied="stale_reset_plan")
        erpctl("reset", "plan", "--deployment-id", deployment, "--manifest", update,
               "--signature", update_statement, *trust, denied="invalid_reset_release")
        erpctl("reset", "plan", *target, "--update-manifest", update,
               "--update-signature", statement, denied="digest_mismatch")
        for name, changes in (
            ("different-dataset", {"demo_dataset_version": "2.0.0"}),
            ("migration", {"upgrade_paths": [
                {"from": document["platform_version"], "migration": "backup_required"},
            ]}),
        ):
            refused, refused_statement = signed(name, {**update_document, **changes})
            erpctl("reset", "plan", *target, "--update-manifest", refused,
                   "--update-signature", refused_statement, denied="invalid_reset_release")
        for field, value, code in (
            ("deployment_id", str(uuid4()), "invalid_reset_target"),
            ("dataset", "production", "invalid_reset_registration"),
            ("daemon_id", "unknown", "reset_evidence_mismatch"),
            ("container_id", "0" * 64, "reset_evidence_mismatch"),
            ("volume_created_at", "2026-01-01T00:00:00Z", "reset_evidence_mismatch"),
        ):
            write_json(registration_path, {**record, field: value})
            erpctl("reset", "preflight", *target, *approval, denied=code)
        write_json(registration_path, record)

        wrong_instance = str(uuid4())
        wrong_volume = {"driver": "local", "labels": {
            **labels, "io.erp4us.volume-instance-id": wrong_instance,
        }}
        write_json(model_path, {**model, "volumes": {"data": wrong_volume}})
        write_json(registration_path, {**record, "volume_instance_id": wrong_instance})
        erpctl("reset", "preflight", *target, *approval, denied="reset_evidence_mismatch")
        write_json(registration_path, record)

        for stores in (
            {"data": {"external": True, "name": volume}},
            {"data": {**model["volumes"]["data"], "driver_opts": {"type": "tmpfs"}}},
            {**model["volumes"], "unknown": {}},
        ):
            write_json(model_path, {**model, "volumes": stores})
            erpctl("reset", "preflight", *target, *approval, denied="invalid_reset_registration")
        service = model["services"]["demo-store"]
        write_json(model_path, {
            **model, "services": {"demo-store": {**service, "volumes": ["./data:/data"]}},
        })
        erpctl("reset", "preflight", *target, *approval, denied="invalid_reset_registration")
        write_json(model_path, model)

        # A stopped, differently labelled consumer must invalidate exclusivity too.
        consumer = docker("container", "create", "--network", "none", "--label",
                          f"io.erp4us.fixture={project}", "--mount", f"source={volume},target=/shared",
                          IMAGE, "true")
        try:
            erpctl("reset", "preflight", *target, *approval, denied="reset_evidence_mismatch")
        finally:
            docker("container", "rm", consumer)

        assert docker("exec", container, "cat", "/data/marker") == "retained-fixture"
        assert erpctl("reset", "preflight", *target, *approval) == same
        # A correctly re-registered new container invalidates the previously reviewed scope.
        docker(*compose, "up", "-d", "--no-build", "--pull", "never", "--force-recreate")
        new_container = docker(*compose, "ps", "-aq", "--no-trunc", "demo-store")
        assert new_container != container
        write_json(registration_path, {**record, "container_id": new_container})
        erpctl("reset", "preflight", *target, *approval, denied="stale_reset_plan")
        assert docker("exec", new_container, "cat", "/data/marker") == "retained-fixture"
    finally:
        write_json(model_path, model)
        docker(*compose, "down", "--volumes")
    assert volume not in docker("volume", "ls", "-q").splitlines()
    print("Demo reset plan and preflight passed; verified exclusive scope, denials, and retained fixture data.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--erpctl", type=Path, required=True)
    args = parser.parse_args()
    project = os.environ["COMPOSE_PROJECT_NAME"]
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,62}", project):
        parser.error("COMPOSE_PROJECT_NAME must select the assigned disposable project")
    with TemporaryDirectory(prefix="erpctl-demo-reset-") as directory:
        rehearse(args.erpctl.resolve(), Path(directory), project)
