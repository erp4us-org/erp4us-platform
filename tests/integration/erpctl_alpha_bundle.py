"""Verify authenticated alpha bundles, optionally rehearsing same-run OCI fixtures."""

import argparse
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory
import time
from urllib.error import URLError
from urllib.request import build_opener, ProxyHandler, Request

from erpctl_signing import FIXTURE, new_key, sign_statement, write_trust_policy


REGISTRY = "docker.io/library/registry@sha256:0048f150f897f13caeb4874e7a9c581792c6a7a101f60b024ddec7d81835cf89"
BUSYBOX = "docker.io/library/busybox@sha256:66a6306db78bf2dbf3487f293aa8d6990d8e506fdffab9cc43fe422becf886e4"
HTTP = build_opener(ProxyHandler({}))
PORT = "18080"


def digest(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


class Fixture:
    def __init__(self, work, cli, references, producers):
        self.work = work
        self.bundle = work / "bundle"
        self.bundle.mkdir()
        self.manifest = work / "manifest.json"
        self.statement = work / "statement.json"
        self.snapshot = work / "verified.compose.json"
        self.key, pin = new_key(work, "test.pem")
        self.trust = write_trust_policy(work / "policy.json", pin)
        shutil.copyfile(cli, self.bundle / "erpctl")
        (self.bundle / "inventory.json").write_text(json.dumps({
            "schema_version": 1,
            "images": producers,
        }))
        volume = {"type": "volume", "source": "fixture-data", "target": "/data"}
        self.model = {
            "services": {
                "seed": {
                    "image": references["store"], "platform": "linux/amd64",
                    "command": ["sh", "-ec", "mkdir -p /data/www; echo alpha-fixture > /data/www/index.html"],
                    "volumes": [volume],
                },
                "api": {
                    "image": references["api"], "platform": "linux/amd64",
                    "command": ["httpd", "-f", "-p", "8080", "-h", "/data/www"],
                    "ports": [{"host_ip": "127.0.0.1", "target": 8080, "published": PORT}],
                    "depends_on": {"seed": {"condition": "service_completed_successfully"}},
                    "volumes": [volume],
                },
                "reader": {
                    "image": references["store"], "platform": "linux/amd64",
                    "command": ["tail", "-f", "/dev/null"],
                    "depends_on": {"seed": {"condition": "service_completed_successfully"}},
                    "volumes": [volume],
                },
            },
            "volumes": {"fixture-data": {}},
        }
        self.document = json.loads(FIXTURE.read_bytes())
        self.document.update(
            schema_version=2, platform_version="0.1.0-alpha.1", upgrade_paths=[],
            created_at=datetime.now(timezone.utc).isoformat(),
            images=[
                {"service": role, "service_version": "0.1.0", "repository": ref.split("@")[0],
                 "digest": ref.split("@")[1]}
                for role, ref in references.items()
            ],
        )
        self.verify_args = (
            cli, "release", "verify-bundle", "--output", "json",
            "--manifest", self.manifest, "--signature", self.statement,
            *self.trust, "--bundle", self.bundle, "--compose-output", self.snapshot,
        )

    def sign(self, model=None, *, raw_model=None, alter_binding=None):
        compose = self.bundle / "compose.json"
        compose.write_text(raw_model if raw_model is not None
                           else json.dumps(self.model if model is None else model))
        document = deepcopy(self.document)
        binding = {
            "schema_version": 1,
            "compose_sha256": digest(compose),
            "erpctl_sha256": digest(self.bundle / "erpctl"),
            "inventory_sha256": digest(self.bundle / "inventory.json"),
            "minimum_free_bytes": 64 * 1024 * 1024,
            "services": [
                {"service": service, "image_role": role}
                for service, role in (("seed", "store"), ("api", "api"), ("reader", "store"))
            ],
        }
        if alter_binding is not None:
            alter_binding(binding)
        document["alpha_bundle"] = binding
        self.manifest.write_text(json.dumps(document))
        sign_statement(self.work, self.manifest, self.statement, self.key)

    def verify(self, denied=None):
        result = subprocess.run(self.verify_args, capture_output=True, check=False, timeout=20)
        if denied:
            assert result.returncode != 0 and not result.stdout
            assert json.loads(result.stderr)["code"] == denied
            assert not self.snapshot.exists()
            return None
        assert result.returncode == 0, result.stderr.decode()
        evidence = json.loads(result.stdout)
        assert evidence["manifest_sha256"] == digest(self.manifest)
        assert json.loads(self.snapshot.read_text()) == self.model
        return evidence


def producer(role, metadata, source=None):
    return {
        "image_role": role, "source_repository": source or "github.com/example/platform",
        "source_revision": os.environ["GITHUB_SHA"] if source else "1" * 40,
        "workflow": ".github/workflows/runtime-rehearsal.yml",
        "run_id": int(os.environ["GITHUB_RUN_ID"]) if source else 1,
        "run_attempt": int(os.environ["GITHUB_RUN_ATTEMPT"]) if source else 1,
        "evidence": {"kind": "fixture", "build_metadata_sha256": metadata},
    }


def negative_checks(work, cli):
    refs = {role: f"ghcr.io/example/{role}@sha256:{char * 64}"
            for role, char in (("api", "a"), ("store", "b"))}
    fixture = Fixture(work, cli, refs, [producer(role, "c" * 64) for role in refs])
    fixture.sign()
    fixture.verify()
    verified = fixture.snapshot.read_bytes()
    repeated = subprocess.run(fixture.verify_args, capture_output=True, check=False, timeout=20)
    assert repeated.returncode != 0 and fixture.snapshot.read_bytes() == verified
    fixture.snapshot.unlink()

    tampering = [(fixture.manifest, "digest_mismatch")]
    tampering.extend(
        (fixture.bundle / name, "bundle_digest_mismatch")
        for name in ("compose.json", "inventory.json", "erpctl")
    )
    for path, error in tampering:
        original = path.read_bytes()
        path.write_bytes(original + b"\n")
        fixture.verify(error)
        path.write_bytes(original)
    wrong_key, _ = new_key(work, "wrong.pem")
    sign_statement(work, fixture.manifest, fixture.statement, wrong_key)
    fixture.verify("signature_mismatch")

    for change in (
        {"build": "."}, {"image": "ghcr.io/example/api:latest"}, {"image": refs["store"]},
        {"platform": "linux/arm64"}, {"extends": {"file": "other.json", "service": "api"}},
        {"network_mode": "host"}, {"env_file": ["/outside"]}, {"privileged": True},
        {"ports": [{"target": 8080, "published": PORT}]},
        {"ports": [{"host_ip": "0.0.0.0", "target": 8080, "published": PORT}]},
        {"volumes": [{"type": "bind", "source": "/host", "target": "/data"}]},
        {"volumes": [{"type": "volume", "source": "unbound", "target": "/data"}]},
        {"command": ["${UNSIGNED_INPUT}"]},
    ):
        model = deepcopy(fixture.model)
        model["services"]["api"].update(change)
        fixture.sign(model)
        fixture.verify("invalid_bundle")

    fixture.sign(raw_model=json.dumps(fixture.model).replace('"api": {', '"api": {}, "api": {'))
    fixture.verify("invalid_bundle")
    fixture.sign(raw_model=json.dumps(fixture.model).replace("tail", r"\u0024UNSIGNED"))
    fixture.verify("invalid_bundle")
    inventory = fixture.bundle / "inventory.json"
    original = inventory.read_bytes()
    inventory.write_text('{"schema_version": 1, "images": []}')
    fixture.sign()
    fixture.verify("invalid_bundle")
    inventory.write_bytes(original)

    for change in (
        {"include": ["other.json"]}, {"volumes": {"fixture-data": {"external": True}}},
        {"volumes": {"fixture-data": {"driver_opts": {"device": "/outside"}}}},
        {"networks": {"default": {"external": True}}},
    ):
        fixture.sign({**fixture.model, **change})
        fixture.verify("invalid_bundle")

    for change in (
        lambda binding: binding["services"].pop(),
        lambda binding: binding["services"].append(binding["services"][0]),
    ):
        fixture.sign(alter_binding=change)
        fixture.verify("invalid_bundle")
    fixture.sign(alter_binding=lambda binding: binding.update(schema_version=9))
    fixture.verify("invalid_manifest")
    fixture.manifest.write_bytes(FIXTURE.read_bytes())
    sign_statement(work, fixture.manifest, fixture.statement, fixture.key)
    fixture.verify("invalid_bundle")
    print("Alpha bundle: valid snapshot, tampering, role substitution and Compose denials passed")


def run(argv, *, env, data=None, timeout=90, check=True):
    result = subprocess.run(argv, env=env, input=data, capture_output=True, timeout=timeout)
    if check and result.returncode:
        raise RuntimeError(f"{' '.join(map(str, argv[:3]))} failed (exit {result.returncode})")
    return result


def wait_http(url, expected, timeout=45):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with HTTP.open(url, timeout=2) as response:
                if response.read(64) == expected:
                    return
        except (URLError, TimeoutError):
            pass
        time.sleep(0.5)
    raise RuntimeError("loopback fixture readiness deadline exceeded")


def produce_images(work, address, docker):
    references, producers, configs = {}, [], {}
    for role in ("api", "store"):
        tag = f"{address}/alpha-{role}:fixture"
        metadata = work / f"{role}.metadata.json"
        dockerfile = (
            f"FROM {BUSYBOX}\n"
            f"LABEL org.opencontainers.image.revision={os.environ['GITHUB_SHA']}\n"
            f"LABEL io.erp4us.fixture.role={role}\n"
        )
        docker("buildx", "build", "--load", "--platform=linux/amd64", "--provenance=false",
               "--metadata-file", metadata, "-t", tag, "-f", "-", work / "context",
               data=dockerfile.encode(), timeout=240)
        docker("push", tag)
        request = Request(f"http://{address}/v2/alpha-{role}/manifests/fixture", headers={
            "Accept": "application/vnd.oci.image.manifest.v1+json, application/vnd.docker.distribution.manifest.v2+json",
        })
        with HTTP.open(request, timeout=10) as response:
            contents = response.read(1024 * 1024)
            manifest_digest = "sha256:" + hashlib.sha256(contents).hexdigest()
            assert response.headers["Docker-Content-Digest"] == manifest_digest
        configs[role] = json.loads(contents)["config"]["digest"]
        assert docker("image", "inspect", "-f", "{{.Id}}", tag).stdout.decode().strip() == configs[role]
        references[role] = f"{address}/alpha-{role}@{manifest_digest}"
        producers.append(producer(role, digest(metadata), f"github.com/{os.environ['GITHUB_REPOSITORY']}"))
        docker("image", "rm", tag)
        assert docker("image", "inspect", references[role], check=False).returncode != 0
    return references, producers, configs


def live_rehearsal(work, cli):
    project = os.environ["COMPOSE_PROJECT_NAME"]
    assert re.fullmatch(r"[a-z0-9][a-z0-9-]*", project)
    assert re.fullmatch(r"[0-9a-f]{40}", os.environ["GITHUB_SHA"])
    env = {key: value for key, value in os.environ.items() if not key.startswith("COMPOSE_")}
    env["DOCKER_CONFIG"] = str(work / "docker")
    (work / "docker").mkdir()
    (work / "context").mkdir()

    def docker(*args, **kwargs):
        return run(("docker", *args), env=env, **kwargs)

    registry = docker(
        "run", "--detach", "--rm", "--cpus=1", "--memory=256m",
        "--publish", "127.0.0.1::5000", REGISTRY,
    ).stdout.decode().strip()
    try:
        address = docker("port", registry, "5000/tcp").stdout.decode().strip()
        assert re.fullmatch(r"127\.0\.0\.1:[0-9]+", address)
        wait_http(f"http://{address}/v2/", b"{}")
        references, producers, configs = produce_images(work, address, docker)
        fixture = Fixture(work, cli, references, producers)
        fixture.document["git_commit"] = os.environ["GITHUB_SHA"]
        fixture.sign()
        evidence = fixture.verify()

        store = docker("info", "--format", "{{.DockerRootDir}}").stdout.decode().strip()
        assert shutil.disk_usage(store).free >= evidence["minimum_free_bytes"]

        def compose(*args):
            return docker("compose", "--env-file", "/dev/null", "-p", project,
                          "-f", fixture.snapshot, *args)

        compose("config", "--quiet")
        volume = f"{project}_fixture-data"
        try:
            start = time.monotonic()
            compose("pull")
            pull = time.monotonic() - start
            for role, reference in references.items():
                image = json.loads(docker("image", "inspect", reference).stdout)[0]
                assert (image["Os"], image["Architecture"], image["Id"]) == (
                    "linux", "amd64", configs[role],
                )
                assert reference in image["RepoDigests"]

            start = time.monotonic()
            compose("up", "-d", "--no-build", "--pull", "never")
            wait_http(f"http://127.0.0.1:{PORT}/", b"alpha-fixture\n")
            startup = time.monotonic() - start
            for service, role in (("api", "api"), ("seed", "store"), ("reader", "store")):
                container_id = compose("ps", "--all", "--quiet", service).stdout.decode().strip()
                container = json.loads(docker("inspect", container_id).stdout)[0]
                assert container["Image"] == configs[role]
                if service == "seed":
                    assert container["State"]["Status"] == "exited" and container["State"]["ExitCode"] == 0
                else:
                    assert container["State"]["Running"]
            compose("stop")
            assert not compose("ps", "--quiet").stdout.strip()
            docker("volume", "inspect", volume)
        finally:
            compose("down", "--volumes")
        assert docker("volume", "inspect", volume, check=False).returncode != 0
        engine = docker("version", "--format", "{{.Server.Version}}").stdout.decode().strip()
        compose_version = docker("compose", "version", "--short").stdout.decode().strip()
        print(f"Docker Engine {engine}; Compose {compose_version}")
        print(f"Same-run OCI fixtures only: manifest {digest(fixture.manifest)}")
        print("Fixture platform digests: " + ", ".join(ref.split("@")[1] for ref in references.values()))
        print(f"Loopback registry pull: {pull:.2f}s; start through fixture readiness: {startup:.2f}s")
        print("Seed, loopback HTTP readback, stop and volume cleanup passed.")
    finally:
        docker("rm", "-f", registry)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--erpctl", type=Path, required=True)
    parser.add_argument("--live", action="store_true", help="run OCI fixtures on a disposable hosted runner")
    args = parser.parse_args()
    with TemporaryDirectory(prefix="erpctl-alpha-") as directory:
        if args.live:
            live_rehearsal(Path(directory), args.erpctl.resolve())
        else:
            negative_checks(Path(directory), args.erpctl.resolve())
