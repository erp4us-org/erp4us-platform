"""Verify authenticated alpha bundles, optionally rehearsing same-run OCI fixtures."""

import argparse
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import fcntl
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from urllib.error import URLError
from urllib.request import build_opener, ProxyHandler, Request
from unittest.mock import Mock, patch

from erpctl_signing import FIXTURE, new_key, sign_statement, write_trust_policy


REGISTRY = "docker.io/library/registry@sha256:0048f150f897f13caeb4874e7a9c581792c6a7a101f60b024ddec7d81835cf89"
BUSYBOX = "docker.io/library/busybox@sha256:66a6306db78bf2dbf3487f293aa8d6990d8e506fdffab9cc43fe422becf886e4"
HTTP = build_opener(ProxyHandler({}))
PORT = "18080"
ROOT = Path(__file__).resolve().parents[2]
TOKEN = "a" * 64  # Synthetic value for operator configuration tests.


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
        self.reader_role = "reader" if "reader" in references else "store"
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
                    "image": references[self.reader_role], "platform": "linux/amd64",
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
                for service, role in (("seed", "store"), ("api", "api"), ("reader", self.reader_role))
            ],
        }
        if alter_binding is not None:
            alter_binding(binding)
        document["alpha_bundle"] = binding
        self.manifest.write_text(json.dumps(document))
        sign_statement(self.work, self.manifest, self.statement, self.key)

    def verify(self, denied=None, *, operator=None, expected=None):
        extra = ("--operator-config", operator) if operator is not None else ()
        result = subprocess.run((*self.verify_args, *extra), capture_output=True, check=False, timeout=20)
        if denied:
            assert result.returncode != 0 and not result.stdout
            assert json.loads(result.stderr)["code"] == denied
            assert not self.snapshot.exists()
            return None
        assert result.returncode == 0, result.stderr.decode()
        evidence = json.loads(result.stdout)
        assert evidence["manifest_sha256"] == digest(self.manifest)
        assert json.loads(self.snapshot.read_text()) == (self.model if expected is None else expected)
        return evidence


def producer(role, metadata, source=None, revision="1" * 40):
    return {
        "image_role": role, "source_repository": source or "github.com/example/platform",
        "source_revision": revision,
        "workflow": ".github/workflows/runtime-rehearsal.yml",
        "run_id": int(os.environ["GITHUB_RUN_ID"]) if source else 1,
        "run_attempt": int(os.environ["GITHUB_RUN_ATTEMPT"]) if source else 1,
        "evidence": {"kind": "fixture", "build_metadata_sha256": metadata},
    }


def runtime_binding(binding):
    binding["schema_version"] = 2


def restricted_development_checks(work, cli, profile="restricted-development-alpha"):
    domain = profile.startswith("domain-alpha-")
    refs = {role: f"{repo}@sha256:{char * 64}" for role, repo, char in (
        ("mongo", "docker.io/library/mongo", "a"),
        ("nats", "docker.io/library/nats", "b"),
        ("workspace-ui", "ghcr.io/example/workspace", "c"),
        ("preview-identity", "ghcr.io/example/identity", "d"),
    )}
    for role in ("article-delivery", "diagnostics", "inventory", "manufacturing", "master-data",
                 "procurement", "sales"):
        refs[role] = f"ghcr.io/example/{role}@sha256:" + "e" * 64
    fixture = Fixture(work, cli, {**refs, "store": refs["mongo"], "api": refs["workspace-ui"]}, [])
    fixture.document["images"] = [image for image in fixture.document["images"]
                                  if image["service"] in refs]
    model = {"services": {role: {"image": ref, "platform": "linux/amd64"}
                          for role, ref in refs.items()}}
    if domain:
        fixture.document["platform_version"] = "0.1.0-alpha.2"
        model["services"]["domain-edge"] = {"image": refs["workspace-ui"], "platform": "linux/amd64"}
    ingress = (("domain-edge", 8443, "443"),) if domain else (
        ("workspace-ui", 8080, "4200"), ("preview-identity", 8443, "9443"))
    for role, target, published in ingress:
        model["services"][role]["ports"] = [{"host_ip": "127.0.0.1", "target": target,
                                             "published": published}]
    review = {
        "profile": profile, "rehearsal_sha256": "e" * 64,
        "reviewed_at": (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat(),
        "compose_sha256": hashlib.sha256(json.dumps(model).encode()).hexdigest(),
        "stores": {role: {
            "image": refs[role], "scan_sha256": "f" * 64,
            "expires_at": (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat(),
            "remediation": "https://github.com/erp4us-org/erp4us-platform/issues/98",
        } for role in ("mongo", "nats")},
    }
    access_review = fixture.bundle / "access-review.md"
    if profile == "domain-alpha-private":
        access_review.write_text("Synthetic private-access decision fixture.")
        review["access_review_sha256"] = digest(access_review)

    def binding(document):
        runtime_binding(document)
        document["profile"] = profile
        document["services"] = [{"service": role, "image_role": role} for role in refs]
        if domain:
            document["services"].append({"service": "domain-edge", "image_role": "workspace-ui"})

    def verify(inventory, compose, *, denied=False):
        (fixture.bundle / "inventory.json").write_text(json.dumps(inventory))
        fixture.sign(compose, alter_binding=binding)
        fixture.verify("invalid_bundle")
        production = subprocess.run((
            cli, "release", "verify", "--channel", "nightly", "--output", "json",
            "--manifest", fixture.manifest, "--signature", fixture.statement, *fixture.trust,
        ), capture_output=True, check=False, timeout=20)
        assert production.returncode != 0
        assert json.loads(production.stderr)["code"] == "invalid_bundle"
        for other in {"restricted-development-alpha", "domain-alpha-rehearsal", "domain-alpha-private"} - {profile}:
            wrong_scope = subprocess.run((*fixture.verify_args, f"--{other}"),
                                         capture_output=True, check=False, timeout=20)
            assert wrong_scope.returncode != 0 and not fixture.snapshot.exists()
        result = subprocess.run((*fixture.verify_args, f"--{profile}"),
                                capture_output=True, check=False, timeout=20)
        if denied:
            assert result.returncode != 0
            assert json.loads(result.stderr)["code"] in ("invalid_bundle", "bundle_digest_mismatch")
            assert not fixture.snapshot.exists()
        else:
            assert result.returncode == 0, result.stderr.decode()
            assert json.loads(fixture.snapshot.read_bytes()) == compose
            fixture.snapshot.unlink()

    verify(review, model)
    if profile == "domain-alpha-private":
        access_review.write_text("Substituted private-access decision.")
        verify(review, model, denied=True)
        access_review.write_text("Synthetic private-access decision fixture.")
    if domain:
        subprocess.run(("docker", "compose", "--env-file", "/dev/null", "-f",
                        fixture.bundle / "compose.json", "config", "--quiet"), check=True, timeout=20)
    for key, value in (("expires_at", "2020-01-01T00:00:00Z"),
                       ("expires_at", (datetime.now(timezone.utc) + timedelta(days=8)).isoformat()),
                       ("remediation", "https://example.org"),
                       ("image", refs["nats"]), ("scan_sha256", "")):
        invalid = deepcopy(review)
        invalid["stores"]["mongo"][key] = value
        verify(invalid, model, denied=True)
    exposed = deepcopy(model)
    exposed["services"]["mongo"]["ports"] = [{"host_ip": "127.0.0.1", "target": 27017,
                                               "published": "27017"}]
    verify(review, exposed, denied=True)
    exposed_review = {**review, "compose_sha256": hashlib.sha256(json.dumps(exposed).encode()).hexdigest()}
    verify(exposed_review, exposed, denied=True)
    if domain:
        exposed = deepcopy(model)
        exposed["services"]["domain-edge"]["ports"][0]["host_ip"] = "0.0.0.0"
        verify({**review, "compose_sha256": hashlib.sha256(json.dumps(exposed).encode()).hexdigest()},
               exposed, denied=True)
    print(f"Signed {profile}: opt-in, expiry, digest and store-port checks passed")


def alpha3_checks(work, cli, *, corrected=False):
    import runpy

    sys.path.insert(0, str(ROOT / "scripts"))
    import alpha3_candidate as alpha3
    from alpha_domain import ALPHA3_PRIVATE

    planner = runpy.run_path(str(ROOT / "scripts/plan-alpha-candidate.py"))
    plan = planner["alpha3_plan"]
    version = alpha3.RC2 if corrected else alpha3.RC1
    intake, store_review, components = alpha3.frozen_inputs(version)
    refs = {role: entry["image"] for role, entry in components.items()}
    fixture = Fixture(work, cli, {**refs, "store": refs["mongo"], "api": refs["workspace-ui"]}, [])
    review = {
        "scope": alpha3.SCOPE, "decision": "review-only",
        "origins": {"workspace": "https://workspace.test", "identity": "https://identity.test"},
        "edge_port": 18443, "created_at": "2026-12-11T00:00:00Z",
        "expires_at": "2026-12-13T23:00:00Z", "stop_owner": "Synthetic stop owner",
        "private_access": "Synthetic offline access", "candidate_sha256": None,
        "store_reachability": {role: {
            "scan_sha256": store["scan_sha256"], "disposition": "accept-restricted-reachability",
            "reachability": "Synthetic decision for a digest-pinned store",
        } for role, store in store_review["stores"].items()},
    }
    staged_hashes = dict(intake["static_inputs"])
    if corrected:
        staged_hashes.update(alpha3.SEED["source_sha256"])
    else:
        staged_hashes[alpha3.PRINCIPAL] = intake["identity"]["demo_principal_sha256"]
    config_ids = {entry["image"].split("@")[1]: entry["config_digest"] for entry in components.values()}
    real_digest = plan.__globals__["digest_file"]

    def render(decision, *, propose, now=datetime(2026, 12, 11, 12, tzinfo=timezone.utc)):
        # Publication and store evidence are hash-pinned. Supply those observations
        # offline; the original planner evidence validators have their own tests.
        with patch.dict(plan.__globals__, {
            "digest_file": lambda path: real_digest(path) if path == cli else
            staged_hashes[str(path.relative_to(work / "source"))],
            "check_platform_manifest": lambda _directory, ref: config_ids[ref],
            "store_scan": lambda *_: None, "registry_document": lambda *_: {},
        }):
            return plan(decision, work, cli, 64 * 1024 * 1024, "1" * 40,
                        propose=propose, now=now, version=version)

    def reject(decision, **kwargs):
        try:
            render(decision, propose=True, **kwargs)
        except ValueError:
            return
        raise AssertionError("invalid candidate decision accepted")

    draft = render(review, propose=True)
    assert "manifest.json" not in draft
    if corrected:
        original, _, frozen = alpha3.frozen_inputs()
        assert {k for k in refs if components[k] != frozen[k]} == {"preview-identity"}
        principal = json.loads(draft[alpha3.CORRECTED_PRINCIPAL])
        assert len(principal["grants"]) == 6
        assert [grant["organization_id"] for grant in principal["grants"]
                if "sales.order.draft.create" in grant["permissions"]] == [alpha3.ORGANIZATION]
        assert principal["platform_permissions"] == ["platform.health.read", "platform.runtime.read"]
        assert original["identity"]["demo_principal_sha256"] != alpha3.sha256(draft[alpha3.CORRECTED_PRINCIPAL])
    else:
        assert alpha3.CORRECTED_PRINCIPAL not in draft
    model = json.loads(draft["compose.json"])
    services = model["services"]
    assert {name: service["ports"] for name, service in services.items() if "ports" in service} == {
        "domain-edge": [{"host_ip": "127.0.0.1", "target": 8443, "published": "18443"}],
    }
    assert services[alpha3.CATALOG]["command"] == ["seed-preview-catalog-v1"]
    assert services[alpha3.PRICE]["command"] == ["seed-preview-automation-product"]
    assert services[alpha3.PRICE]["depends_on"][alpha3.CATALOG]["condition"] == "service_completed_successfully"
    assert services["workspace-ui"]["depends_on"][alpha3.PRICE]["condition"] == "service_completed_successfully"
    assert services["master-data"]["depends_on"][alpha3.CATALOG]["condition"] == "service_completed_successfully"
    assert json.loads(draft["demo-oidc.json"])["issuer"] == "https://identity.test/realms/erp4us-alpha3-demo"
    for port in (None, "18443", True, 0, 65536):
        reject({**review, "edge_port": port})
    reject({**review, "origins": {"workspace": "http://workspace.test", "identity": "https://identity.test"}})
    reject({**review, "origins": {"workspace": "https://identity.test", "identity": "https://identity.test"}})
    reject({**review, "store_reachability": {}})
    reject({**review, "decision": "approved-private"})
    reject(review, now=datetime(2026, 12, 14, tzinfo=timezone.utc))
    approval = {**review, "decision": "approved-private", "candidate_sha256": alpha3.sha256(draft["proposal.json"])}
    for modified in ({**approval, "edge_port": 18444}, {**approval, "decision": "review-only"}):
        try:
            render(modified, propose=False)
        except ValueError:
            pass
        else:
            raise AssertionError("unapproved candidate was rendered as a manifest")
    finished = render(approval, propose=False)
    assert json.loads(finished["manifest.json"])["upgrade_paths"] == []
    assert json.loads(finished["manifest.json"])["platform_version"] == version
    fixture.manifest.write_bytes(finished["manifest.json"])
    subprocess.run((cli, "release", "validate", fixture.manifest, "--channel", "nightly"),
                   check=True, stdout=subprocess.DEVNULL, timeout=20)

    def verify(files, *, option=f"--{ALPHA3_PRIVATE}", accepted=False):
        for name, data in files.items():
            path = fixture.manifest if name == "manifest.json" else fixture.bundle / name
            path.write_bytes(data)
        operator = work / "operator.json"
        slots = {value["secret"] for service in services.values()
                 for value in service.get("environment", {}).values() if isinstance(value, dict)}
        operator.write_text(json.dumps({"secrets": dict.fromkeys(slots, TOKEN)}))
        sign_statement(work, fixture.manifest, fixture.statement, fixture.key)
        result = subprocess.run((*fixture.verify_args, option, "--operator-config", operator),
                                capture_output=True, timeout=20)
        if accepted:
            assert result.returncode == 0, result.stderr.decode()
            subprocess.run(("docker", "compose", "--env-file", "/dev/null", "-f",
                            fixture.snapshot, "config", "--quiet"), check=True, timeout=20)
            fixture.snapshot.unlink()
        else:
            assert result.returncode != 0 and not fixture.snapshot.exists(), result.stderr.decode()

    # Keep successful verifier coverage independent of the public evidence clock.
    # This fixture only adjusts the signed decision's clock, never a public bundle.
    now = datetime.now(timezone.utc)
    inventory = json.loads(finished["inventory.json"])
    manifest = json.loads(finished["manifest.json"])
    proposal = json.loads(finished["proposal.json"])
    access = json.loads(finished["access-review.json"])
    expires = (now + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    inventory["reviewed_at"] = (now - timedelta(minutes=5)).isoformat()
    for store in inventory["stores"].values():
        store["expires_at"] = expires
    proposal["inventory"] = {key: value for key, value in inventory.items() if key != "access_review_sha256"}
    proposal["access"]["expires_at"] = access["expires_at"] = expires
    finished["proposal.json"] = planner["json_bytes"](proposal)
    access["candidate_sha256"] = alpha3.sha256(finished["proposal.json"])
    finished["access-review.json"] = planner["json_bytes"](access)
    inventory["access_review_sha256"] = alpha3.sha256(finished["access-review.json"])
    finished["inventory.json"] = planner["json_bytes"](inventory)
    manifest["alpha_bundle"]["inventory_sha256"] = alpha3.sha256(finished["inventory.json"])
    finished["manifest.json"] = planner["json_bytes"](manifest)
    verify(finished, accepted=True)
    verify(finished, option="--domain-alpha-private")
    for name in ("edge.conf", "rehearsal.json", "access-review.json", "proposal.json", "compose.json"):
        verify({**finished, name: b"substituted"})
    if corrected:
        verify({**finished, alpha3.CORRECTED_PRINCIPAL: b"substituted"})
        return
    print("Signed Alpha.3 RC.1 fixture: render, approved proposal, Compose syntax and substitution denials passed")

    runner = load_product_runner()
    runtime = Mock()
    product = json.loads(draft["rehearsal.json"])
    author = product["identity"]["bom_author"]
    master_data, manufacturing = ("172.21.0.3", 8080), ("172.21.0.4", 8090)
    token = "fixture.author.signature"
    saved = deepcopy(alpha3.BOM)
    saved["components"][0]["revision"] = None
    with patch.object(runner, "owner_address", side_effect=[master_data, manufacturing]), \
            patch.object(runner, "read_bom_author_token", return_value=token), \
            patch.object(runner, "owner_request", side_effect=[
                (204, b""), (204, b""), (200, json.dumps(author).encode()),
                (201, b""), (200, json.dumps(saved).encode()),
            ]) as requests:
        runner.seed_scoped_bom(runtime, services, product, now + timedelta(hours=1))
    invocations = [call.args for call in runtime.compose_run.call_args_list]
    assert "master-data" in invocations[0] and "manufacturing" in invocations[0]
    assert "workspace-ui" not in invocations[0] and alpha3.PRICE not in invocations[0]
    assert invocations[1][-1] == "workspace-ui" and "--no-deps" in invocations[1]
    assert invocations[2][-1] == alpha3.PRICE and "--no-deps" in invocations[2]
    assert invocations[3][-2:] == ("wait", alpha3.PRICE)
    requests.assert_any_call(manufacturing, "/v1/manufacturing/bom-revisions", token=token,
                             document=alpha3.BOM)
    runtime.reset_mock()
    with patch.object(runner, "owner_address", side_effect=[master_data, manufacturing]), \
            patch.object(runner, "read_bom_author_token", return_value="fixture.demo.signature"), \
            patch.object(runner, "owner_request", side_effect=[
                (204, b""), (204, b""), (200, b'{"actor_id":"fixture-demo-actor"}'),
            ]):
        try:
            runner.seed_scoped_bom(runtime, services, product, now + timedelta(hours=1))
        except runner.RehearsalError as error:
            assert str(error) == "verified session is not the scoped BOM author"
        else:
            raise AssertionError("independent Demo actor reached the BOM setup")
    assert all(alpha3.PRICE not in call.args for call in runtime.compose_run.call_args_list)


def component_plan_checks(work, cli):
    refs = {role: f"ghcr.io/example/{role}@sha256:{char * 64}"
            for role, char in (("api", "a"), ("store", "b"))}
    next_ref = "ghcr.io/example/api@sha256:" + "d" * 64
    next_digest = next_ref.split("@")[1]
    root = work / "deployment"
    subprocess.run((cli, "--root", root, "init", "--profile", "development"),
                   check=True, capture_output=True, timeout=20)
    base_dir, target_dir = work / "base", work / "candidate"
    base_dir.mkdir()
    target_dir.mkdir()
    base = Fixture(base_dir, cli, refs, [producer(role, "c" * 64) for role in refs])
    target = Fixture(target_dir, cli, refs, [])
    target.key = base.key
    for fixture in (base, target):
        (fixture.bundle / "erpctl").write_bytes(b"synthetic bundle binary")
        fixture.model["services"]["ui"] = fixture.model["services"].pop("api")
        # Planning checks signed slot names without any operator secrets.
        fixture.model["services"]["ui"]["environment"] = {"UI_CONFIG": {"secret": "UI_CONFIG"}}
        fixture.document["images"][0]["service"] = "ui"
    inventory = base.bundle / "inventory.json"
    doc = json.loads(inventory.read_text())
    doc["images"][0]["image_role"] = "ui"
    inventory.write_text(json.dumps(doc))

    def binding_for_ui(binding):
        runtime_binding(binding)
        binding["services"][1] = {"service": "ui", "image_role": "ui"}

    base.sign(alter_binding=binding_for_ui)

    def sign_candidate(ref, *, migration="none", declare=True, reviewed=True,
                       store_revision="1" * 40, protocol_change=False):
        installed_ref = refs["store"]
        records = [producer("ui", "c" * 64), producer("store", "c" * 64)]
        if reviewed:
            for record, reference in zip(records, (ref, installed_ref), strict=True):
                record.update(image=reference, evidence={
                    "kind": "candidate", "provenance_sha256": "1" * 64, "sbom_sha256": "2" * 64,
                    "scan_sha256": "3" * 64, "run_sha256": "4" * 64,
                })
        records[0]["source_revision"] = "2" * 40
        records[1]["source_revision"] = store_revision
        candidate_inventory = {"schema_version": 2 if reviewed else 1, "images": records}
        if reviewed:
            candidate_inventory["review_sha256"] = "5" * 64
        (target.bundle / "inventory.json").write_text(json.dumps(candidate_inventory))
        target.document["images"][0].update(digest=ref.split("@")[1], service_version="0.2.0")
        target.document["protocol_versions"] = deepcopy(base.document["protocol_versions"])
        if protocol_change:
            target.document["protocol_versions"][0]["version"] = "9.0.0"
        model = deepcopy(target.model)
        model["services"]["ui"]["image"] = ref

        def bind(binding):
            binding_for_ui(binding)
            if declare:
                binding["development_override"] = {
                    "base_manifest_sha256": digest(base.manifest),
                    "image_role": "ui", "migration": migration,
                }

        target.sign(model, alter_binding=bind)

    def plan(digest_value=next_digest, *, denied=None, baseline=None, extra=()):
        args = (
            cli, "--root", root, "update", "plan-component", "--output", "json",
            "--base-manifest", base.manifest, "--base-signature", base.statement,
            "--base-bundle", base.bundle, "--expected-base-sha256", baseline or digest(base.manifest),
            "--manifest", target.manifest, "--signature", target.statement,
            "--bundle", target.bundle, *base.trust, "--image-role", "ui", "--digest", digest_value,
            *extra,
        )
        result = subprocess.run(args, capture_output=True, check=False, timeout=20)
        if denied:
            assert result.returncode != 0 and not result.stdout
            assert json.loads(result.stderr)["code"] == denied, result.stderr.decode()
            return None
        assert result.returncode == 0, result.stderr.decode()
        return json.loads(result.stdout)

    sign_candidate(next_ref)
    result = plan()
    payload = result["plan"]
    assert payload["kind"] == "development_override"
    assert payload["base_release"]["manifest_sha256"] == digest(base.manifest)
    assert payload["candidate_manifest_sha256"] == digest(target.manifest)
    assert payload["images"]["store"] == {
        "reference": refs["store"], "service_version": "0.1.0",
        "source_repository": "github.com/example/platform", "source_revision": "1" * 40,
    }
    assert set(payload["overrides"]) == {"ui"}
    assert payload["overrides"]["ui"]["source_revision"] == "2" * 40
    assert payload["changed_images"] == payload["missing_images"] == [next_ref]
    assert payload["recreate_services"] == payload["affected_services"] == ["ui"]
    assert sorted(file.name for file in root.iterdir()) == ["deployment.json", "stack"]
    assert plan(extra=("--expected-plan-sha256", result["plan_sha256"])) == result
    plan(denied="stale_component_plan", baseline="0" * 64)
    plan(denied="incompatible_component", digest_value=refs["api"].split("@")[1])
    snapshot = subprocess.run(
        (cli, "release", "verify-bundle", "--manifest", target.manifest, "--signature",
         target.statement, *base.trust, "--bundle", target.bundle, "--output", "json"),
        capture_output=True, check=False, timeout=20,
    )
    assert snapshot.returncode != 0 and json.loads(snapshot.stderr)["code"] == "invalid_bundle"

    lock = root / "operation.lock"
    lock.touch(mode=0o600)
    with lock.open("r+") as writer:
        fcntl.flock(writer, fcntl.LOCK_EX | fcntl.LOCK_NB)
        plan(denied="operation_locked")
    (root / "update.incomplete").touch(mode=0o600)
    plan(denied="recovery_required")
    (root / "update.incomplete").unlink()
    assert plan() == result

    for path, error in (
        (target.statement, "signature_io"),
        (target.manifest, "digest_mismatch"),
        (base.bundle / "compose.json", "bundle_digest_mismatch"),
        (target.bundle / "inventory.json", "bundle_digest_mismatch"),
    ):
        original = path.read_bytes()
        if path == target.statement:
            path.unlink()
        else:
            path.write_bytes(original + b"\n")
        plan(denied=error)
        path.write_bytes(original)

    for kwargs, error in (
        ({"declare": False}, "incompatible_component"),
        ({"migration": "unknown"}, "invalid_manifest"),
        ({"migration": "backup_required"}, "incompatible_component"),
        ({"reviewed": False}, "incompatible_component"),
        ({"protocol_change": True}, "incompatible_component"),
        ({"store_revision": "3" * 40}, "incompatible_component"),
    ):
        sign_candidate(next_ref, **kwargs)
        plan(denied=error)

    sign_candidate(refs["api"])
    no_op = plan(refs["api"].split("@")[1])["plan"]
    for field in ("changed_images", "missing_images", "affected_services", "recreate_services", "overrides"):
        assert not no_op[field]
    assert no_op["images"]["ui"]["source_revision"] == "1" * 40
    assert no_op["images"]["ui"]["service_version"] == "0.1.0"

    target.model["services"]["reader"]["depends_on"] = {"ui": {"condition": "service_started"}}
    sign_candidate(next_ref)
    plan(denied="incompatible_component")
    # Re-review the same graph with reader directly and seed transitively dependent on UI.
    for fixture in (base, target):
        fixture.model["services"]["ui"].pop("depends_on")
        fixture.model["services"]["reader"]["depends_on"] = {"ui": {"condition": "service_started"}}
        fixture.model["services"]["seed"]["depends_on"] = {"reader": {"condition": "service_started"}}
    base.sign(alter_binding=binding_for_ui)
    plan(denied="stale_component_plan")
    sign_candidate(next_ref)
    closure = plan()["plan"]
    assert closure["recreate_services"] == ["ui"]
    assert closure["affected_services"] == ["reader", "seed", "ui"]
    plan(denied="stale_component_plan", extra=("--expected-plan-sha256", result["plan_sha256"]))
    print("Component plan: UI-only, no-op, transitive dependents, trust, lock, stale and compatibility denials passed")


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


def runtime_profile_checks(work, cli):
    refs = {role: f"ghcr.io/example/{role}@sha256:{char * 64}"
            for role, char in (("api", "a"), ("store", "b"))}
    fixture = Fixture(work, cli, refs, [producer(role, "c" * 64) for role in refs])
    model = deepcopy(fixture.model)
    model["services"]["api"].update(
        entrypoint=["httpd"],
        environment={"API_PASSWORD": {"secret": "LOCAL_TOKEN"}},
        healthcheck={"test": ["CMD", "true"], "interval": "1s", "timeout": "1s", "retries": 3},
    )
    model["services"]["reader"]["depends_on"]["api"] = {"condition": "service_healthy"}
    expected = deepcopy(model)
    expected["services"]["api"]["environment"]["API_PASSWORD"] = TOKEN
    config = work / "operator.json"

    config.write_text(json.dumps({"secrets": {"LOCAL_TOKEN": TOKEN}}))
    fixture.sign(model)
    fixture.verify("invalid_bundle", operator=config)
    fixture.sign(model, alter_binding=runtime_binding)
    fixture.verify("invalid_bundle")
    fixture.verify(operator=config, expected=expected)
    assert fixture.snapshot.stat().st_mode & 0o077 == 0
    fixture.snapshot.unlink()

    for value in ("${HOME}", f"{TOKEN}@external.example", f"{TOKEN}\nFOO=unsafe", ""):
        config.write_text(json.dumps({"secrets": {"LOCAL_TOKEN": value}}))
        fixture.verify("invalid_bundle", operator=config)
    config.write_text(json.dumps({"secrets": {"LOCAL_TOKEN": TOKEN, "UNUSED": TOKEN}}))
    fixture.verify("invalid_bundle", operator=config)
    config.write_text(f'{{"secrets":{{"LOCAL_TOKEN":"{TOKEN}","LOCAL_TOKEN":"{TOKEN}"}}}}')
    fixture.verify("invalid_bundle", operator=config)
    config.write_text(json.dumps({"secrets": {"LOCAL_TOKEN": TOKEN}}))
    for change in (
        {"environment": {"API_PASSWORD": None}},
        {"environment": {"API_PASSWORD": {"secret": "LOCAL_TOKEN", "default": "fallback"}}},
        {"environment": {"API_PASSWORD": {"secret": "LOCAL_TOKEN", "prefix": "${REDIRECT}"}}},
        {"healthcheck": {"test": ["CMD-SHELL", "true"], "interval": "1s", "timeout": "1s", "retries": 3}},
        {"healthcheck": None},
        {"cap_drop": ["NET_RAW"]}, {"security_opt": ["label:disable"]},
        {"tmpfs": ["/tmp:exec"]}, {"cap_add": ["SYS_ADMIN"]},
        {"volumes": [{"type": "volume", "source": "fixture-data", "target": "/var/run/docker.sock"}]},
        {"depends_on": {"reader": {"condition": "service_started"}}},
    ):
        modified = deepcopy(model)
        modified["services"]["api"].update(change)
        fixture.sign(modified, alter_binding=runtime_binding)
        fixture.verify("invalid_bundle", operator=config)
    print("Runtime profile: exact operator slots, private snapshot, health and substitution denials passed")


def candidate_checks(work, cli):
    profile = json.loads((ROOT / "infrastructure/alpha/restricted-compose.json").read_bytes())
    roles = sorted({service["image_role"] for service in profile["services"].values()})
    evidence = work / "evidence"
    evidence.mkdir()

    def artifact(data):
        path = evidence / hashlib.sha256(data).hexdigest()
        path.write_bytes(data)
        return path.name

    config_digest = artifact(b'{"os":"linux","architecture":"amd64"}')
    manifest_digest = artifact(json.dumps({
        "schemaVersion": 2, "mediaType": "application/vnd.oci.image.manifest.v1+json",
        "config": {"digest": f"sha256:{config_digest}"}, "layers": [],
    }).encode())
    runs = []
    for index, group in enumerate((roles[:4], roles[4:8], roles[8:]), 1):
        repo = f"example/producer-{index}"
        revision = str(index) * 40
        workflow = ".github/workflows/runtime.yml"
        receipt = artifact(json.dumps({
            "id": index, "run_attempt": 2, "path": workflow, "head_sha": revision,
            "head_branch": "main", "status": "completed", "conclusion": "success", "event": "push",
            "repository": {"full_name": repo}, "head_repository": {"full_name": repo},
        }).encode())
        components = []
        for role in group:
            components.append({
                "role": role, "service_version": f"0.1.{index}", "platform": "linux/amd64",
                "kind": "registry_manifest", "image": f"ghcr.io/example/{role}@sha256:{manifest_digest}",
                **{f"{kind}_sha256": artifact(f"synthetic {kind} for {role}".encode())
                   for kind in ("provenance", "sbom", "scan")},
            })
        runs.append({
            "source_repository": f"github.com/{repo}", "source_revision": revision,
            "workflow": workflow, "source_branch": "main", "run_id": index, "run_attempt": 2,
            "run_sha256": receipt, "components": components,
        })
    document = {"schema_version": 1, "runs": runs}
    review = work / "review.json"

    def plan(name, contents, *, denied=False, pin=None):
        review.write_text(json.dumps(contents))
        output = work / name
        result = subprocess.run((
            "python3", "-B", ROOT / "scripts/plan-alpha-candidate.py", "--review", review,
            "--review-sha256", pin or digest(review), "--evidence-dir", evidence,
            "--erpctl", cli, "--verifier", cli, "--minimum-free-bytes", "4096", "--output-dir", output,
        ), capture_output=True, check=False, timeout=20)
        if denied:
            assert result.returncode and not output.exists()
        else:
            assert result.returncode == 0, result.stderr.decode()
        return output

    unsigned = plan("unsigned", document)
    repeated = plan("repeated", document)
    assert all(path.read_bytes() == (repeated / path.name).read_bytes() for path in unsigned.iterdir())
    plan("denied", document, denied=True, pin="0" * 64)
    for key, value in (("kind", "oci_archive"), ("platform", "linux/arm64"),
                       ("image", "ghcr.io/example/sales:latest")):
        modified = deepcopy(document)
        modified["runs"][0]["components"][0][key] = value
        plan("denied", modified, denied=True)
    modified = deepcopy(document)
    modified["runs"][0]["run_attempt"] = 1
    plan("denied", modified, denied=True)
    modified = deepcopy(document)
    modified["runs"][0]["components"].pop()
    plan("denied", modified, denied=True)
    index = artifact(b'{"schemaVersion":2,"mediaType":"application/vnd.oci.image.index.v1+json","manifests":[]}')
    modified = deepcopy(document)
    modified["runs"][0]["components"][0]["image"] = f"ghcr.io/example/index@sha256:{index}"
    plan("denied", modified, denied=True)
    evidence_file = evidence / runs[0]["components"][0]["sbom_sha256"]
    evidence_file.write_bytes(b"substituted")
    plan("denied", document, denied=True)

    fragments = json.loads((unsigned / "release-inputs.json").read_bytes())
    inventory = json.loads((unsigned / "inventory.json").read_bytes())
    refs = [f'{image["repository"]}@{image["digest"]}' for image in fragments["images"]]
    fixture = Fixture(work, cli, {"api": refs[0], "store": refs[0]}, inventory["images"])
    fixture.document["images"] = fragments["images"]
    fixture.document["alpha_bundle"] = fragments["alpha_bundle"]
    for name in ("compose.json", "inventory.json"):
        shutil.copyfile(unsigned / name, fixture.bundle / name)
    assert {producer["source_revision"] for producer in inventory["images"]} == {
        "1" * 40, "2" * 40, "3" * 40,
    }
    assert len({ref.split("@")[1] for ref in refs}) == 1
    fixture.manifest.write_text(json.dumps(fixture.document))
    sign_statement(work, fixture.manifest, fixture.statement, fixture.key)
    model = json.loads((unsigned / "compose.json").read_bytes())
    tokens = {}
    for service in model["services"].values():
        env = service.get("environment", {})
        for name, value in env.items():
            if isinstance(value, dict):
                tokens[value["secret"]] = TOKEN
                env[name] = f'{value.get("prefix", "")}{TOKEN}{value.get("suffix", "")}'
    config = work / "operator.json"
    config.write_text(json.dumps({"secrets": tokens}))
    fixture.verify(operator=config, expected=model)
    subprocess.run(("docker", "compose", "--env-file", "/dev/null", "-f",
                    fixture.snapshot, "config", "--quiet"), check=True, timeout=20)
    fixture.snapshot.unlink()
    inventory["images"][0]["image"] = inventory["images"][1]["image"]
    inventory_path = fixture.bundle / "inventory.json"
    inventory_path.write_text(json.dumps(inventory))
    fixture.document["alpha_bundle"]["inventory_sha256"] = digest(inventory_path)
    fixture.manifest.write_text(json.dumps(fixture.document))
    sign_statement(work, fixture.manifest, fixture.statement, fixture.key)
    fixture.verify("invalid_bundle", operator=config)
    print("Candidate: reviewed run/attempt matching, deterministic mixed set, full model config and denials passed")

    (evidence / runs[0]["components"][0]["sbom_sha256"]).write_bytes(
        f"synthetic sbom for {runs[0]['components'][0]['role']}".encode())
    product_checks(work, cli, plan, document, artifact, config_digest, fixture)


def load_product_runner():
    sys.path.insert(0, str(ROOT / "scripts"))
    spec = importlib.util.spec_from_file_location(
        "product_runner", ROOT / "scripts/rehearse-alpha-product.py")
    runner = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(runner)
    return runner


def product_checks(work, cli, plan, document, artifact, config_digest, fixture):
    runner = load_product_runner()
    from alpha_product import BACKEND_ROLES, STATIC_INPUTS

    product = {"schema_version": 2, "runs": []}
    components = [deepcopy(component) for run in document["runs"] for component in run["components"]]
    for role_set, repo, revision in (
        (BACKEND_ROLES, "erp4us-org/erp4us", "1" * 40),
        ({"workspace-ui"}, "erp4us-org/erp4us-ui", "2" * 40),
        ({"preview-identity"}, "erp4us-org/erp4us", "3" * 40),
        ({"mongo", "nats"}, "example/verified-upstream", "4" * 40),
    ):
        index = 10 + len(product["runs"])
        workflow = ".github/workflows/runtime.yml"
        receipt = artifact(json.dumps({
            "id": index, "run_attempt": 1, "path": workflow, "head_sha": revision,
            "head_branch": "main", "status": "completed", "conclusion": "success",
            "event": "workflow_dispatch", "repository": {"full_name": repo},
            "head_repository": {"full_name": repo},
        }).encode())
        group = [component for component in components if component["role"] in role_set]
        for component in group:
            role = component["role"]
            destination = (f"docker.io/library/{role}" if role in {"mongo", "nats"} else
                           f"ghcr.io/erp4us-org/erp4us-runtime-{role}" if role in BACKEND_ROLES else
                           "ghcr.io/erp4us-org/preview-keycloak" if role == "preview-identity" else
                           f"ghcr.io/erp4us-org/{role}")
            component.update(
                image=f"{destination}@{component['image'].split('@')[1]}",
                config_digest=f"sha256:{config_digest}",
                publication_sha256=artifact(f"synthetic pull-back {role}".encode()),
            )
        product["runs"].append({
            "source_repository": f"github.com/{repo}", "source_revision": revision,
            "workflow": workflow, "source_branch": "main", "run_id": index, "run_attempt": 1,
            "run_sha256": receipt, "components": group,
        })
    inputs = work / "inputs"
    hashes = {}
    for name in STATIC_INPUTS:
        path = inputs / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"synthetic input {name}")
        hashes[name] = artifact(path.read_bytes())
    release_fields = {"platform_version", "git_commit", "created_at", "database_schemas",
                      "protocol_versions", "demo_dataset_version", "min_erpctl_version", "release_notes"}
    product["product"] = {
        "profile": "restricted-ai-off",
        "release": {field: fixture.document[field] for field in release_fields},
        "compatibility": {
            "backend_revision": "1" * 40, "ui_backend_revision": "1" * 40,
            "ui_revision": "2" * 40, "sdk_revision": "5" * 40, "migration": "clean-install-only",
            "migrations_sha256": artifact(b"synthetic clean-install migration evidence"),
        },
        "static_inputs": hashes,
    }
    product["product"]["release"]["demo_dataset_version"] = "0.1.0"
    for section, key, value in (
        ("compatibility", "ui_backend_revision", "9" * 40),
        ("compatibility", "migration", "upgrade"),
        ("static_inputs", next(iter(hashes)), "a" * 64),
    ):
        modified = deepcopy(product)
        modified["product"][section][key] = value
        plan("product-denied", modified, denied=True)
    modified = deepcopy(product)
    modified["runs"][0]["components"][0]["config_digest"] = "sha256:" + "4" * 64
    plan("product-denied", modified, denied=True)
    bundle = plan("product", product)
    repeated = plan("product-repeat", product)
    assert all(path.read_bytes() == (repeated / path.name).read_bytes() for path in bundle.iterdir())
    shutil.copyfile(cli, bundle / "erpctl")
    manifest = bundle / "manifest.json"
    sign_statement(work, manifest, fixture.statement, fixture.key)
    args = argparse.Namespace(
        manifest=manifest, bundle=bundle, inputs=inputs, erpctl=cli, signature=fixture.statement,
        trust_policy=fixture.trust[1], trust_sha256=fixture.trust[3], work=work / "operator-product",
        profile=None,
    )
    args.work.mkdir()
    _, snapshot, _, product_review, ui_revision = runner.prepare_inputs(args)
    assert product_review["profile"] == "restricted-ai-off" and ui_revision == "2" * 40
    subprocess.run(("docker", "compose", "--env-file", "/dev/null", "-f",
                    snapshot, "config", "--quiet"), check=True, timeout=20)
    for tampered in (inputs / sorted(hashes)[0], bundle / "review.json"):
        original = tampered.read_bytes()
        tampered.write_bytes(b"substituted")
        args.work = args.work.with_name(f"{args.work.name}-denied")
        args.work.mkdir()
        try:
            runner.prepare_inputs(args)
        except runner.RehearsalError as error:
            assert str(error) == "authenticated input hash mismatch"
        else:
            raise AssertionError("tampered product input was accepted")
        finally:
            tampered.write_bytes(original)
    print("Synthetic product intake: signed model, compatibility, config identity and input denials passed")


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


def wait_command(command, *args, expected):
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        result = command(*args, check=False, timeout=5)
        if result.returncode == 0 and result.stdout == expected:
            return
        time.sleep(0.25)
    raise AssertionError(f"fixture readiness deadline exceeded: {args}")


def sign_component(base, work, reference, *, role="reader", migration="none"):
    work.mkdir()
    refs = {image["service"]: f'{image["repository"]}@{image["digest"]}'
            for image in base.document["images"]}
    refs[role] = reference
    records = json.loads((base.bundle / "inventory.json").read_text())["images"]
    for record in records:
        record.update(image=refs[record["image_role"]], evidence={
            "kind": "candidate", "provenance_sha256": "1" * 64, "sbom_sha256": "2" * 64,
            "scan_sha256": "3" * 64, "run_sha256": "4" * 64,
        })
    target = Fixture(work, base.verify_args[0], refs, records)
    target.key = base.key
    target.document = deepcopy(base.document)
    target.document["platform_version"] = "0.1.0-alpha.2"
    for image in target.document["images"]:
        if image["service"] == role:
            image.update(repository=reference.split("@")[0], digest=reference.split("@")[1])
    inventory = target.bundle / "inventory.json"
    inventory.write_text(json.dumps({"schema_version": 2, "images": records, "review_sha256": "5" * 64}))
    target.model = deepcopy(base.model)
    for name in (("seed", "reader") if role == "store" and base.reader_role == "store" else (role,)):
        target.model["services"][name]["image"] = reference

    def binding(document):
        runtime_binding(document)
        document["development_override"] = {
            "base_manifest_sha256": digest(base.manifest), "image_role": role, "migration": migration,
        }

    target.sign(alter_binding=binding)
    return target


def component_command(base, target, root, project, reference, role="reader", *, prior=()):
    def args(action, approval=None):
        command = (
            base.verify_args[0], "--root", root, "--output", "json", "alpha", action,
            "--base-manifest", base.manifest, "--base-signature", base.statement,
            "--base-bundle", base.bundle, "--expected-base-sha256", digest(base.manifest),
            "--manifest", target.manifest, "--signature", target.statement, "--bundle", target.bundle,
            *base.trust, "--project", project, "--operator-config", base.work / "operator.json",
            "--image-role", role, "--digest", reference.split("@")[1],
        )
        for bundle in prior:
            command += ("--prior-override", bundle.manifest, bundle.statement, bundle.bundle)
        return command if approval is None else (*command, "--expected-plan-sha256", approval)
    return args


def component_call(args, env, action, approval=None, *, denied=None):
    result = run(args(action, approval), env=env, check=False)
    if denied:
        assert result.returncode != 0 and not result.stdout
        assert json.loads(result.stderr)["code"] == denied, result.stderr.decode()
        return None
    assert result.returncode == 0, result.stderr.decode()
    return json.loads(result.stdout)


def interruption_adapter(work, env):
    """Pause only after the actual Compose mutation, leaving its inherited lock open."""
    bin_dir = work / "bin"
    bin_dir.mkdir()
    path = bin_dir / "docker"
    ready = work / "compose-finished"
    resume = work / "compose-release"
    pulls = work / "pulls"
    real_docker = shutil.which("docker", path=env["PATH"])
    assert real_docker
    path.write_text(f"""#!{sys.executable}
import os
from pathlib import Path
import subprocess
import sys
import time

args = sys.argv[1:]
if "image" in args and "pull" in args:
    with open({str(pulls)!r}, "a") as log:
        print(args[-1], file=log)
if "up" in args and "--force-recreate" in args:
    subprocess.run([{real_docker!r}, *args], check=True)
    Path({str(ready)!r}).touch()
    until = time.monotonic() + 20
    while not Path({str(resume)!r}).exists() and time.monotonic() < until:
        time.sleep(0.05)
else:
    os.execv({real_docker!r}, [{real_docker!r}, *args])
""")
    path.chmod(0o700)
    return {**env, "PATH": f"{bin_dir}:{env['PATH']}"}, ready, resume, pulls


def assert_component_noop(command, root, env):
    committed = root / "alpha.installed.json"
    initial = committed.read_bytes()
    plan = component_call(command, env, "plan-component")
    assert not plan["pull_required"] and plan["plan"]["changed_images"] == []
    assert plan["effective_compose_sha256"] == plan["observed"]["baseline"]["compose_sha256"]
    assert component_call(command, env, "apply-component", plan["plan_sha256"]) == {"action": "no_change"}
    assert committed.read_bytes() == initial and not (root / "alpha.component.incomplete.json").exists()


def assert_noop(base, work, root, project, env, reference, role):
    candidate = sign_component(base, work / "noop", reference, role=role)
    command = component_command(base, candidate, root, project, reference, role)
    assert_component_noop(command, root, env)


def interrupt_component(command, env, adapter, approval, root):
    adapted, ready, resume, _ = adapter
    committed = root / "alpha.installed.json"
    initial = committed.read_bytes()
    with subprocess.Popen(command("apply-component", approval), env=adapted,
                          stdout=subprocess.DEVNULL, stderr=subprocess.PIPE) as process:
        try:
            deadline = time.monotonic() + 30
            while not ready.exists() and process.poll() is None and time.monotonic() < deadline:
                time.sleep(0.05)
            if not ready.exists():
                if process.poll() is None:
                    process.kill()
                raise AssertionError(process.communicate(timeout=5)[1].decode())
            process.kill()
            process.wait(timeout=5)
            assert (root / "alpha.component.incomplete.json").exists() and committed.read_bytes() == initial
            component_call(command, env, "recover-component", approval, denied="operation_locked")
        finally:
            resume.touch()
    # Wait until the orphaned, completed Compose invocation releases the inherited lock.
    deadline = time.monotonic() + 5
    with (root / "operation.lock").open() as lock:
        while True:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                assert time.monotonic() < deadline
                time.sleep(0.05)


def component_rehearsal(work, base, refs, configs, docker, env, project, root, foreign, compose, installed):
    committed = root / "alpha.installed.json"
    journal = root / "alpha.component.incomplete.json"
    volume = f"{project}_fixture-data"
    volume_before = docker("volume", "inspect", volume).stdout
    initial = committed.read_bytes()

    def assert_runtime(reader, image):
        assert docker("volume", "inspect", volume).stdout == volume_before
        assert compose("ps", "--quiet", "api").stdout.decode().strip() == installed["containers"]["api"]
        assert compose("ps", "--all", "--quiet", "seed").stdout.decode().strip() == installed["containers"]["seed"]
        assert compose("exec", "-T", "api", "wget", "-qO-", "http://127.0.0.1:8080/").stdout == b"alpha-fixture\n"
        assert compose("exec", "-T", "api", "wget", "-qO-", "http://reader:8080/").stdout == reader
        reader_id = compose("ps", "--quiet", "reader").stdout.decode().strip()
        observed = docker("container", "inspect", "--format", "{{.Config.Image}} {{.Image}}", reader_id)
        assert observed.stdout.decode().strip() == f"{refs[image]} {configs[image]}"
        return reader_id

    def command(name, *, image=None, role="reader", migration="none"):
        reference = refs[image or name]
        candidate = sign_component(base, work / name, reference, role=role, migration=migration)
        return component_command(base, candidate, root, project, reference, role), candidate

    assert_noop(base, work, root, project, env, refs["reader"], "reader")
    assert assert_runtime(b"reader-base\n", "reader") == installed["containers"]["reader"]
    following, candidate = command("next")
    migration, migration_candidate = command("migration", image="next", migration="backup_required")
    dependency, dependency_candidate = command("dependency", image="next", role="api")
    component_call(migration, env, "apply-component", "0" * 64, denied="incompatible_component")
    component_call(dependency, env, "apply-component", "0" * 64, denied="incompatible_component")
    plan = component_call(following, env, "plan-component")
    approval = plan["plan_sha256"]
    assert plan["pull_required"] and plan["plan"]["affected_services"] == ["reader"]
    component_call(following, env, "apply-component", "0" * 64, denied="stale_component_plan")
    component_call(component_command(base, candidate, foreign, project, refs["next"]),
                   env, "apply-component", approval, denied="alpha_baseline_conflict")
    component_call(component_command(base, candidate, root, project + "-foreign", refs["next"]),
                   env, "apply-component", approval, denied="alpha_baseline_conflict")
    product = work / "product"
    run((base.verify_args[0], "--root", product, "init", "--profile", "production"), env=env)
    component_call(component_command(base, candidate, product, project, refs["next"]),
                   env, "apply-component", approval, denied="invalid_alpha_target")
    contents = (candidate.bundle / "compose.json").read_bytes()
    (candidate.bundle / "compose.json").write_bytes(contents + b"\n")
    component_call(following, env, "apply-component", approval, denied="bundle_digest_mismatch")
    (candidate.bundle / "compose.json").write_bytes(contents)
    compose("stop", "reader")
    component_call(following, env, "apply-component", approval, denied="alpha_runtime_mismatch")
    compose("start", "reader")
    wait_command(docker, "inspect", "--format", "{{.State.Health.Status}}",
                 installed["containers"]["reader"], expected=b"healthy\n")
    assert committed.read_bytes() == initial and not journal.exists()
    assert docker("image", "inspect", refs["next"], check=False).returncode != 0

    adapter = interruption_adapter(work, env)
    adapted, _, _, pulls = adapter
    interrupt_component(following, env, adapter, approval, root)
    interrupted_id = assert_runtime(b"reader-updated\n", "next")
    assert interrupted_id != installed["containers"]["reader"]
    assert pulls.read_text().splitlines() == [refs["next"]]
    component_call(following, env, "apply-component", approval, denied="recovery_required")
    component_call(following, env, "recover-component", "0" * 64, denied="stale_component_plan")
    compose("stop", "api")
    component_call(following, env, "recover-component", approval, denied="recovery_required")
    assert journal.exists() and committed.read_bytes() == initial
    compose("start", "api")
    wait_command(docker, "inspect", "--format", "{{.State.Health.Status}}",
                 installed["containers"]["api"], expected=b"healthy\n")
    assert component_call(following, env, "recover-component", approval) == {"action": "recovered"}
    assert not journal.exists()
    assert assert_runtime(b"reader-base\n", "reader") != interrupted_id
    restored = json.loads(committed.read_bytes())
    assert restored["baseline"] == installed["baseline"] and restored["image_ids"] == installed["image_ids"]
    component_call(following, env, "apply-component", approval, denied="stale_component_plan")

    broken, broken_candidate = command("broken")
    failed_plan = component_call(broken, env, "plan-component")
    assert failed_plan["pull_required"]
    component_call(broken, adapted, "apply-component", failed_plan["plan_sha256"],
                   denied="alpha_component_rolled_back")
    assert not journal.exists()
    restored_reader = assert_runtime(b"reader-base\n", "reader")
    assert json.loads(committed.read_bytes())["containers"]["reader"] == restored_reader

    second_from_base, second_candidate = command("second")
    stale_second = component_call(second_from_base, env, "plan-component")["plan_sha256"]
    warm_plan = component_call(following, env, "plan-component")
    assert not warm_plan["pull_required"]
    start = time.monotonic()
    assert component_call(following, adapted, "apply-component", warm_plan["plan_sha256"]) == {"action": "applied"}
    assert pulls.read_text().splitlines() == [refs["next"], refs["broken"]]
    assert not journal.exists()
    updated_reader = assert_runtime(b"reader-updated\n", "next")
    effective = json.loads(committed.read_bytes())
    assert effective["baseline"]["base_manifest_sha256"] == digest(base.manifest)
    assert effective["baseline"]["overrides"] == {"reader": refs["next"]}
    assert effective["baseline"]["images"] == {**installed["baseline"]["images"], "reader": refs["next"]}
    assert effective["containers"] == {**installed["containers"], "reader": updated_reader}
    assert effective["image_ids"] == {**installed["image_ids"], "reader": configs["next"]}
    assert effective["override_approval"] == {
        "candidate_manifest_sha256": digest(candidate.manifest), "plan_sha256": warm_plan["plan_sha256"],
    }
    assert updated_reader != restored_reader
    assert effective["override_revision"] == 1
    assert "previous_override" not in effective
    warm_apply = time.monotonic() - start

    def after_first(target, image, *, prior=(candidate,)):
        return component_command(base, target, root, project, refs[image], prior=prior)

    second = after_first(second_candidate, "second")
    component_call(second_from_base, env, "plan-component", denied="alpha_baseline_conflict")
    component_call(after_first(second_candidate, "second", prior=(broken_candidate,)),
                   env, "plan-component", denied="alpha_baseline_conflict")
    component_call(second, env, "apply-component", stale_second, denied="stale_component_plan")
    assert_component_noop(after_first(candidate, "next"), root, env)
    component_call(after_first(migration_candidate, "next"), env, "plan-component",
                   denied="incompatible_component")
    component_call(component_command(base, dependency_candidate, root, project, refs["next"],
                                     "api", prior=(candidate,)),
                   env, "plan-component", denied="incompatible_component")

    statement = candidate.statement
    signed_bytes = statement.read_bytes()
    try:
        bad_signature = {**json.loads(signed_bytes), "signature": "0" * 128}
        statement.write_text(json.dumps(bad_signature))
        component_call(second, env, "plan-component", denied="signature_mismatch")
    finally:
        statement.write_bytes(signed_bytes)

    snapshot = root / f'alpha.override-{effective["baseline"]["compose_sha256"]}.json'
    snapshot_bytes = snapshot.read_bytes()
    try:
        snapshot.write_bytes(snapshot_bytes + b"\n")
        component_call(second, env, "plan-component", denied="alpha_baseline_conflict")
    finally:
        snapshot.write_bytes(snapshot_bytes)

    first_bytes = committed.read_bytes()
    try:
        legacy = {key: value for key, value in effective.items() if key != "override_revision"}
        committed.write_text(json.dumps(legacy))
        assert component_call(second, env, "plan-component")["observed"] == legacy
        inconsistent = deepcopy(effective)
        inconsistent["baseline"]["images"]["reader"] = refs["reader"]
        committed.write_text(json.dumps(inconsistent))
        component_call(second, env, "plan-component", denied="alpha_baseline_conflict")
    finally:
        committed.write_bytes(first_bytes)

    second_plan = component_call(second, env, "plan-component")
    assert second_plan["pull_required"] and second_plan["observed"] == effective
    assert second_plan["plan"]["affected_services"] == ["reader"]
    assert second_plan["plan"]["base_release"]["manifest_sha256"] == digest(base.manifest)
    second_work = work / "second-interruption"
    second_work.mkdir()
    second_adapter = interruption_adapter(second_work, env)
    second_approval = second_plan["plan_sha256"]
    interrupt_component(second, env, second_adapter, second_approval, root)
    interrupted_id = assert_runtime(b"reader-second\n", "second")
    assert second_adapter[-1].read_text().splitlines() == [refs["second"]]
    component_call(second_from_base, env, "recover-component", second_approval, denied="alpha_baseline_conflict")
    assert component_call(second, env, "recover-component", second_approval) == {"action": "recovered"}
    assert assert_runtime(b"reader-updated\n", "next") != interrupted_id
    assert not journal.exists()
    restored = json.loads(committed.read_bytes())
    assert restored == {**effective, "containers": {
        **effective["containers"], "reader": assert_runtime(b"reader-updated\n", "next"),
    }}
    component_call(second, env, "apply-component", second_approval, denied="stale_component_plan")

    broken_second = after_first(broken_candidate, "broken")
    failed_second = component_call(broken_second, env, "plan-component")
    assert not failed_second["pull_required"]
    start = time.monotonic()
    component_call(broken_second, env, "apply-component", failed_second["plan_sha256"],
                   denied="alpha_component_rolled_back")
    assert not journal.exists()
    assert json.loads(committed.read_bytes()) == {**effective, "containers": {
        **effective["containers"], "reader": assert_runtime(b"reader-updated\n", "next"),
    }}
    failed_apply_rollback = time.monotonic() - start

    # Interruption populated the cache. Evict only the unused candidate, leaving
    # the active override and any shared layers available for the cold sample.
    fresh = component_call(second, env, "plan-component")
    assert not fresh["pull_required"]
    docker("image", "rm", "--no-prune", refs["second"])
    fresh = component_call(second, env, "plan-component")
    assert fresh["pull_required"]
    start = time.monotonic()
    assert component_call(second, env, "apply-component", fresh["plan_sha256"]) == {"action": "applied"}
    reader = assert_runtime(b"reader-second\n", "second")
    final = json.loads(committed.read_bytes())
    assert final["baseline"] == {
        **effective["baseline"], "overrides": {"reader": refs["second"]},
        "images": {**installed["baseline"]["images"], "reader": refs["second"]},
        "compose_sha256": fresh["effective_compose_sha256"],
    }
    assert final["containers"] == {**installed["containers"], "reader": reader}
    assert final["image_ids"] == {**installed["image_ids"], "reader": configs["second"]}
    assert final["override_revision"] == 2
    assert final["previous_override"] == {"approval": effective["override_approval"], "reference": refs["next"]}
    assert final["override_approval"] == {
        "candidate_manifest_sha256": digest(second_candidate.manifest), "plan_sha256": fresh["plan_sha256"],
    }
    cold_apply = time.monotonic() - start
    history = (candidate, second_candidate)
    final_noop = after_first(second_candidate, "second", prior=history)
    assert_component_noop(final_noop, root, env)
    component_call(final_noop, env, "apply-component", fresh["plan_sha256"], denied="stale_component_plan")
    component_call(after_first(second_candidate, "second", prior=history[::-1]),
                   env, "plan-component", denied="alpha_baseline_conflict")
    component_call(after_first(broken_candidate, "broken", prior=history),
                   env, "plan-component", denied="incompatible_component")
    print("Two selective fixture updates: signed history, stale approval, no-op, interruption lock, "
          "prior-digest recovery, failed readiness rollback and untouched API/seed/volume passed.")
    print("Selective fixture wall-clock samples (linux/amd64, one each): approved apply invocation "
          "through verified health, identity and fixture state checks; setup and planning excluded.")
    for label, seconds, before, candidate_image, after in (
        ("Cold pull + apply", cold_apply, "next", "second", "second"),
        ("Cached apply", warm_apply, "reader", "next", "next"),
        ("Cached failed apply + rollback (includes health failure detection)",
         failed_apply_rollback, "next", "broken", "next"),
    ):
        print(f"{label}: {seconds:.2f}s")
        for role, image in (("prior", before), ("candidate", candidate_image), ("verified", after)):
            print(f"  {role}: {refs[image]} (config {configs[image]})")
    print("Cold means candidate digest absent on the daemon; the loopback registry and shared layers "
          "may be warm. Samples use different candidates and installed histories, and describe "
          "this synthetic fixture only.")


def produce_images(work, address, docker, revision):
    references, producers, configs = {}, [], {}
    for build, role, content in (
        ("api", "api", None), ("store", "store", None),
        ("reader", "reader", "reader-base"), ("next", "reader", "reader-updated"),
        ("broken", "reader", None), ("second", "reader", "reader-second"),
    ):
        tag = f"{address}/alpha-{role}:{build}"
        metadata = work / f"{build}.metadata.json"
        dockerfile = (
            f"FROM {BUSYBOX}\n"
            f"LABEL org.opencontainers.image.revision={revision}\n"
            f"LABEL io.erp4us.fixture.build={build}\n"
        )
        if role == "reader":
            dockerfile += "RUN mkdir /www\n"
            if content:
                dockerfile += f"RUN echo {content} > /www/index.html\n"
        docker("buildx", "build", "--load", "--platform=linux/amd64", "--provenance=false",
               "--metadata-file", metadata, "-t", tag, "-f", "-", work / "context",
               data=dockerfile.encode(), timeout=240)
        docker("push", tag)
        request = Request(f"http://{address}/v2/alpha-{role}/manifests/{build}", headers={
            "Accept": "application/vnd.oci.image.manifest.v1+json, application/vnd.docker.distribution.manifest.v2+json",
        })
        with HTTP.open(request, timeout=10) as response:
            contents = response.read(1024 * 1024)
            manifest_digest = "sha256:" + hashlib.sha256(contents).hexdigest()
            assert response.headers["Docker-Content-Digest"] == manifest_digest
        configs[build] = json.loads(contents)["config"]["digest"]
        assert docker("image", "inspect", "-f", "{{.Id}}", tag).stdout.decode().strip() == configs[build]
        references[build] = f"{address}/alpha-{role}@{manifest_digest}"
        producers.append(producer(build, digest(metadata), f"github.com/{os.environ['GITHUB_REPOSITORY']}", revision))
        docker("image", "rm", tag)
        assert docker("image", "inspect", references[build], check=False).returncode != 0
    return references, producers, configs


def configure_runtime_fixture(fixture, reader_directory="/www"):
    fixture.model["services"]["seed"].update(
        entrypoint=["sh", "-ec"],
        command=["printenv FIXTURE_TOKEN | grep -Eq '^[a-f0-9]{64}'; "
                 "mkdir -p /data/www; echo alpha-fixture > /data/www/index.html"],
        environment={"FIXTURE_TOKEN": {"secret": "FIXTURE_TOKEN"}},
    )
    fixture.model["services"]["api"]["healthcheck"] = {
        "test": ["CMD", "wget", "-q", "-O", "/dev/null", "http://127.0.0.1:8080/"],
        "interval": "1s", "timeout": "1s", "retries": 10,
    }
    fixture.model["services"]["reader"]["depends_on"]["api"] = {"condition": "service_healthy"}
    if fixture.reader_role == "reader":
        fixture.model["services"]["reader"].update(
            command=["httpd", "-f", "-p", "8080", "-h", reader_directory],
            healthcheck={**fixture.model["services"]["api"]["healthcheck"], "retries": 3},
        )
    for service in ("api", "reader"):
        fixture.model["services"][service]["volumes"] = [
            {**fixture.model["services"][service]["volumes"][0],
             "read_only": True, "volume": {"nocopy": True}},
        ]
    config = fixture.work / "operator.json"
    config.write_text(json.dumps({"secrets": {"FIXTURE_TOKEN": TOKEN}}))
    config.chmod(0o600)
    expected = deepcopy(fixture.model)
    expected["services"]["seed"]["environment"]["FIXTURE_TOKEN"] = TOKEN
    fixture.sign(alter_binding=runtime_binding)
    return fixture.verify(operator=config, expected=expected)


def baseline_rehearsal(work, fixture, docker, env, project, configs, *, host_probe=False, update=None):
    root = work / "deployment"
    cli = fixture.verify_args[0]
    run((cli, "--root", root, "init", "--profile", "development", "--channel", "nightly"), env=env)
    snapshot = root / "alpha.compose.json"
    committed = root / "alpha.installed.json"

    def compose(*args, **kwargs):
        return docker("compose", "--env-file", "/dev/null", "--project-directory", root,
                      "-p", project, "-f", snapshot, *args, **kwargs)

    def baseline(action, *, denied=None, target=root):
        result = run((
            cli, "--root", target, "--output", "json", "alpha", action,
            "--manifest", fixture.manifest, "--signature", fixture.statement, *fixture.trust,
            "--bundle", fixture.bundle, "--project", project,
            "--operator-config", fixture.work / "operator.json",
        ), env=env, check=False)
        if denied:
            assert result.returncode != 0 and not result.stdout
            assert json.loads(result.stderr)["code"] == denied, result.stderr.decode()
            return None
        assert result.returncode == 0, result.stderr.decode()
        return json.loads(result.stdout)

    baseline("attest", denied="alpha_baseline_conflict")
    prepared = baseline("prepare")
    # Emulate interruption after the intent was committed but before snapshot publication.
    snapshot.unlink()
    assert baseline("prepare") == prepared
    assert prepared["phase"] == "prepared" and prepared["compose_file"] == str(snapshot)
    assert snapshot.stat().st_mode & 0o777 == 0o600
    baseline("attest", denied="alpha_runtime_mismatch")
    assert not committed.exists()
    status = run((cli, "--root", root, "--output", "json", "status"), env=env, check=False)
    assert status.returncode != 0 and not status.stdout
    assert json.loads(status.stderr)["code"] == "alpha_lifecycle_unsupported"
    compose("config", "--quiet")
    volume = f"{project}_fixture-data"
    try:
        start = time.monotonic()
        compose("pull")
        pull = time.monotonic() - start
        for expected in fixture.document["images"]:
            reference = f'{expected["repository"]}@{expected["digest"]}'
            image = json.loads(docker("image", "inspect", reference).stdout)[0]
            assert (image["Os"], image["Architecture"], image["Id"]) == (
                "linux", "amd64", configs[expected["service"]],
            )
            familiar = reference.removeprefix("docker.io/library/")
            assert {reference, familiar}.intersection(image["RepoDigests"])

        start = time.monotonic()
        compose("up", "-d", "--no-build", "--pull", "never")
        if host_probe:
            wait_http(f"http://127.0.0.1:{PORT}/", b"alpha-fixture\n")
        assert compose("exec", "-T", "api", "wget", "-qO-", "http://127.0.0.1:8080/").stdout == b"alpha-fixture\n"
        if fixture.reader_role == "reader":
            expected = b"reader-base\n" if update else b"alpha-fixture\n"
            wait_command(compose, "exec", "-T", "api", "wget", "-qO-", "http://reader:8080/",
                         expected=expected)
        startup = time.monotonic() - start
        foreign = work / "foreign"
        run((cli, "--root", foreign, "init", "--profile", "development", "--channel", "nightly"), env=env)
        baseline("prepare", denied="invalid_alpha_target", target=foreign)
        baseline("attest", denied="alpha_baseline_conflict", target=foreign)

        with (root / "operation.lock").open() as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            baseline("attest", denied="operation_locked")
        compose("stop", "reader")
        baseline("attest", denied="alpha_runtime_mismatch")
        assert not committed.exists()
        assert (root / "alpha.intent.json").is_file()
        compose("start", "reader")
        if fixture.reader_role == "reader":
            wait_command(docker, "inspect", "--format", "{{.State.Health.Status}}",
                         compose("ps", "--quiet", "reader").stdout.decode().strip(),
                         expected=b"healthy\n")

        saved = snapshot.read_bytes()
        snapshot.write_bytes(saved + b"\n")
        baseline("attest", denied="alpha_baseline_conflict")
        snapshot.write_bytes(saved)
        installed = baseline("attest")
        assert installed["phase"] == "installed"
        assert installed["baseline"] == prepared["baseline"]
        assert installed["baseline"]["base_manifest_sha256"] == digest(fixture.manifest)
        assert installed["baseline"]["overrides"] == {}
        assert installed["image_ids"] == configs
        assert set(installed["containers"]) == {"api", "reader", "seed"}
        assert baseline("attest") == installed
        assert committed.stat().st_mode & 0o777 == 0o600
        recorded = committed.read_bytes()

        if update:
            update(root, foreign, compose, installed)
        else:
            assert_noop(fixture, work, root, project, env, fixture.model["services"]["reader"]["image"], "reader")
            absent = "127.0.0.1:1/alpha-reader@sha256:" + "f" * 64
            candidate = sign_component(fixture, work / "absent", absent)
            command = component_command(fixture, candidate, root, project, absent)
            plan = component_call(command, env, "plan-component")
            assert plan["pull_required"] and plan["plan"]["affected_services"] == ["reader"]
            component_call(command, env, "apply-component", "0" * 64, denied="stale_component_plan")
            assert committed.read_bytes() == recorded
            compose("up", "-d", "--no-deps", "--no-build", "--pull", "never", "--force-recreate", "reader")
            wait_command(docker, "inspect", "--format", "{{.State.Health.Status}}",
                         compose("ps", "--quiet", "reader").stdout.decode().strip(),
                         expected=b"healthy\n")
            baseline("attest", denied="alpha_baseline_conflict")
            assert committed.read_bytes() == recorded
        assert compose("exec", "-T", "api", "wget", "-qO-", "http://127.0.0.1:8080/").stdout == b"alpha-fixture\n"
        assert compose("ps", "--quiet", "api").stdout.decode().strip() == installed["containers"]["api"]
        compose("stop")
        assert not compose("ps", "--quiet").stdout.strip()
        docker("volume", "inspect", volume)
    finally:
        compose("down", "--volumes")
    assert docker("volume", "inspect", volume, check=False).returncode != 0
    print(f"Fixture baseline pull: {pull:.2f}s; baseline start through fixture readiness: {startup:.2f}s")
    print("Attested fixture baseline; lock, failed readiness, resumed attestation, snapshot tamper and runtime drift checks passed.")


def local_baseline(work, cli):
    # Keep the same-run hosted rehearsal separate from this public-image proof.
    project = os.environ["COMPOSE_PROJECT_NAME"]
    env = {key: value for key, value in os.environ.items() if not key.startswith("COMPOSE_")}
    env["DOCKER_CONFIG"] = str(work / "docker")
    (work / "docker").mkdir()

    def docker(*args, **kwargs):
        return run(("docker", *args), env=env, **kwargs)

    docker("image", "pull", "--platform", "linux/amd64", BUSYBOX)
    image = docker("image", "inspect", "--format", "{{.Id}}", BUSYBOX).stdout.decode().strip()
    refs = dict.fromkeys(("api", "store", "reader"), BUSYBOX)
    fixture = Fixture(work, cli, refs, [producer(role, "a" * 64) for role in refs])
    configure_runtime_fixture(fixture, reader_directory="/data/www")
    baseline_rehearsal(work, fixture, docker, env, project, dict.fromkeys(refs, image))


def local_product_runtime(work, cli):
    """Exercise product Docker operations with the existing signed BusyBox fixture."""
    project = os.environ["COMPOSE_PROJECT_NAME"]
    runner = load_product_runner()
    refs = dict.fromkeys(("api", "store", "reader"), BUSYBOX)
    fixture = Fixture(work, cli, refs, [producer(role, "a" * 64) for role in refs])
    configure_runtime_fixture(fixture, reader_directory="/data/www")
    runtime = runner.Runtime(work, fixture.snapshot, project)
    empty_config = work / "docker"
    empty_config.mkdir()
    runtime.env["DOCKER_CONFIG"] = str(empty_config)
    assert not any(runtime.project_resources(kind) for kind in ("container", "network", "volume"))
    runtime.compose_run("fixture config", "config", "--quiet")
    runtime.compose_run("fixture pull", "pull", timeout=120)
    image = runtime.docker_run("fixture image config", "image", "inspect", "--format", "{{.Id}}",
                               BUSYBOX).decode().strip()
    runtime.check_images({"fixture": {"image": BUSYBOX, "config_digest": image}})
    model = json.loads(fixture.snapshot.read_bytes())
    try:
        runtime.compose_run("fixture create", "create", "--no-build", "--pull", "never")
        marker = work / "alpha-marker"
        marker.write_text("staged-fixture\n")
        runtime.stage("fixture-data", BUSYBOX, [marker])
        runtime.compose_run("fixture start", "up", "-d", "--no-build", "--pull", "never",
                            "--wait", "--wait-timeout", "45", timeout=60)
        inventory = runtime.check_services(model)
        assert inventory["services"]["api"]["state"] == "running"
        assert inventory["services"]["api"]["container_health"] == "healthy"
        assert inventory["services"]["api"]["config_digest"] == image
        assert inventory["services"]["seed"]["exit_code"] == 0
        wrong_ports = deepcopy(model)
        wrong_ports["services"]["api"]["ports"] = []
        try:
            runtime.check_services(wrong_ports)
        except runner.RehearsalError as error:
            assert str(error) == "unexpected runtime port bindings: api"
        else:
            raise AssertionError("Unexpected publication was accepted")
        result = runtime.compose_run("fixture HTTP readback", "exec", "-T", "api",
                                     "wget", "-qO-", "http://127.0.0.1:8080/")
        assert result == b"alpha-fixture\n"
        result = runtime.compose_run("fixture staging readback", "exec", "-T", "api",
                                     "cat", "/data/alpha-marker")
        assert result == b"staged-fixture\n"
        runner.write_operator_env(fixture.snapshot, project)

        def operator_compose(*args):
            return subprocess.run(
                (*runtime.docker, "compose", *args), cwd=work, env=runtime.env,
                stdout=subprocess.PIPE, check=True, timeout=60,
            ).stdout

        assert b"api" in operator_compose("ps", "--all", "--services").splitlines()
        seed, = operator_compose("ps", "--all", "--quiet", "seed").decode().splitlines()
        seed_started = runtime.docker_run("fixture seed start time", "inspect",
                                          "--format", "{{.State.StartedAt}}", seed)
        operator_compose("stop")
        runtime.check_services(model, stopped=True)
        volume = runtime.volume("fixture-data")
        operator_compose("up", "-d", "--no-deps", "--no-recreate", "--no-build", "--pull", "never",
                         "--wait", "--wait-timeout", "45", "api", "reader")
        runtime.check_services(model)
        assert runtime.volume("fixture-data") == volume
        assert runtime.docker_run("fixture seed start time", "inspect",
                                  "--format", "{{.State.StartedAt}}", seed) == seed_started
        assert operator_compose("exec", "-T", "api", "cat", "/data/alpha-marker") == b"staged-fixture\n"
    finally:
        runtime.compose_run("fixture cleanup", "down", "--volumes")
    assert not any(runtime.project_resources(kind) for kind in ("container", "network", "volume"))
    print("Signed BusyBox fixture: digest, staging, Compose .env status/stop/start, retention and cleanup passed")


def live_rehearsal(work, cli):
    project = os.environ["COMPOSE_PROJECT_NAME"]
    assert re.fullmatch(r"[a-z0-9][a-z0-9-]*", project)
    env = {key: value for key, value in os.environ.items() if not key.startswith("COMPOSE_")}
    revision = run(("git", "-C", ROOT, "rev-parse", "HEAD"), env=env).stdout.decode().strip()
    assert re.fullmatch(r"[0-9a-f]{40}", revision)
    print(f"Fixture source commit: {revision}", flush=True)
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
        start = time.monotonic()
        references, producers, configs = produce_images(work, address, docker, revision)
        print(f"Fixture image production (build, push, verify and untag): "
              f"{time.monotonic() - start:.2f}s (excluded from update samples)", flush=True)
        base_roles = ("api", "store", "reader")
        fixture = Fixture(work, cli, {role: references[role] for role in base_roles}, producers[:3])
        fixture.document["git_commit"] = revision
        evidence = configure_runtime_fixture(fixture)

        store = docker("info", "--format", "{{.DockerRootDir}}").stdout.decode().strip()
        assert shutil.disk_usage(store).free >= evidence["minimum_free_bytes"]

        def update(root, foreign, compose, installed):
            component_rehearsal(work, fixture, references, configs, docker, env, project,
                                root, foreign, compose, installed)

        baseline_rehearsal(work, fixture, docker, env, project,
                           {role: configs[role] for role in base_roles}, host_probe=True, update=update)
        engine = docker("version", "--format", "{{.Server.Version}}").stdout.decode().strip()
        compose_version = docker("compose", "version", "--short").stdout.decode().strip()
        print(f"Docker Engine {engine}; Compose {compose_version}")
        print(f"Same-run OCI fixtures only: manifest {digest(fixture.manifest)}")
        print("Fixture platform digests: " + ", ".join(ref.split("@")[1] for ref in references.values()))
        print("Seed, loopback HTTP readback, stop and volume cleanup passed.")
    finally:
        docker("rm", "-f", registry)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--erpctl", type=Path, required=True)
    parser.add_argument("--live", action="store_true", help="run OCI fixtures on a disposable hosted runner")
    parser.add_argument("--local-baseline", action="store_true", help="run a digest-pinned public fixture on the assigned daemon")
    parser.add_argument("--local-product-runtime", action="store_true",
                        help="exercise product Docker operations with a public fixture")
    args = parser.parse_args()
    with TemporaryDirectory(prefix="erpctl-alpha-") as directory:
        if args.live:
            live_rehearsal(Path(directory), args.erpctl.resolve())
        elif args.local_baseline:
            local_baseline(Path(directory), args.erpctl.resolve())
        elif args.local_product_runtime:
            local_product_runtime(Path(directory), args.erpctl.resolve())
        else:
            for name, check in (("legacy", negative_checks), ("runtime", runtime_profile_checks),
                                ("candidate", candidate_checks), ("component", component_plan_checks),
                                ("restricted-development", restricted_development_checks),
                                ("alpha3", alpha3_checks)):
                work = Path(directory) / name
                work.mkdir()
                check(work, args.erpctl.resolve())
            corrected = Path(directory) / "alpha3-rc2"
            corrected.mkdir()
            alpha3_checks(corrected, args.erpctl.resolve(), corrected=True)
            print("Signed Alpha.3 RC.2 fixture: corrected pins, scoped principal, Compose syntax and substitution denials passed")
            for profile in ("domain-alpha-rehearsal", "domain-alpha-private"):
                domain = Path(directory) / profile
                domain.mkdir()
                restricted_development_checks(domain, args.erpctl.resolve(), profile)
