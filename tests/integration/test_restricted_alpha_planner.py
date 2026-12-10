"""Verify the development-only risk policy without downloading or running images."""

from copy import deepcopy
from datetime import datetime, timedelta, timezone
import hashlib
import io
import json
from pathlib import Path
import runpy
import sys
import tarfile
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
PLAN = runpy.run_path(str(ROOT / "scripts/plan-alpha-candidate.py"))
RUNNER = runpy.run_path(str(ROOT / "scripts/rehearse-alpha-product.py"))
from alpha_domain import DOMAIN_ALPHA, DOMAIN_PRIVATE, configure_identity, edge_config, origins
from alpha_product import alpha2_intake


def sha(data):
    return hashlib.sha256(data).hexdigest()


class RestrictedAlphaPlanner(unittest.TestCase):
    def setUp(self):
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.work = Path(work.name)
        self.erpctl = self.work / "erpctl"
        self.erpctl.write_bytes(b"synthetic executable identity")
        self.now = datetime.now(timezone.utc).replace(microsecond=0)
        publication = json.loads(PLAN["PUBLICATIONS"].read_bytes())
        config = {"os": "linux", "architecture": "amd64", "rootfs": {"diff_ids": ["sha256:" + "a" * 64]}}
        config_digest = self.blob(config)
        manifest_digest = self.blob({
            "schemaVersion": 2, "mediaType": "application/vnd.oci.image.manifest.v1+json",
            "config": {"digest": config_digest}, "layers": [],
        })
        for pins in publication["published"].values():
            pins.update(manifest=manifest_digest, config=config_digest)
        for name in publication["static_inputs"]:
            path = self.work / "static" / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(name.encode())
            publication["static_inputs"][name] = sha(name.encode())
        index = self.work / "publications.json"
        index.write_text(json.dumps(publication))
        stub = patch.dict(PLAN["restricted_plan"].__globals__, {"PUBLICATIONS": index})
        stub.start()
        self.addCleanup(stub.stop)
        model, bindings, roles = PLAN["compose_profile"]()
        self.policy = {"profile": "restricted-development-alpha", "stores": {},
                       "reviewed_at": self.timestamp(-1),
                       "publications_sha256": sha(index.read_bytes())}
        for role in roles:
            if role in PLAN["STORE_ROLES"]:
                image = f"docker.io/library/{role}@{manifest_digest}"
                raw = {
                    "ArtifactName": image, "Metadata": {"ImageID": config_digest,
                                                       "DiffIDs": config["rootfs"]["diff_ids"]},
                    "Trivy": {"Version": "0.76.2"}, "Results": [{"Vulnerabilities": [{"FixedVersion": "9.0.0"}]}],
                }
                self.policy["stores"][role] = {
                    "image": image, "config_digest": config_digest, "scan_sha256": sha(PLAN["json_bytes"](raw)),
                    "service_version": "1.0.0", "expires_at": self.timestamp(3),
                    "remediation": "https://github.com/erp4us-org/erp4us-platform/issues/98",
                }
                raw.update(ReportID="untrusted run identifier", CreatedAt=self.timestamp(0))
                (self.work / f"{role}.json").write_text(json.dumps(raw))
            else:
                package = {"workspace-ui": role, "preview-identity": "preview-keycloak"}.get(
                    role, f"erp4us-runtime-{role}")
                image = f"ghcr.io/erp4us-org/{package}@{manifest_digest}"
            for binding in bindings:
                if binding["image_role"] == role:
                    model["services"][binding["service"]]["image"] = image
        self.policy["compose_sha256"] = sha(PLAN["json_bytes"](model))
        self.release = {key: None for key in ("platform_version", "git_commit", "created_at",
                                             "database_schemas", "protocol_versions", "release_notes",
                                             "min_erpctl_version")}
        self.release.update(demo_dataset_version="1.0.0", published_service_versions=dict.fromkeys(
            publication["published"], "1.0.0"))

    def blob(self, value):
        raw = PLAN["json_bytes"](value)
        digest = sha(raw)
        (self.work / digest).write_bytes(raw)
        return "sha256:" + digest

    def timestamp(self, days):
        return (self.now + timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")

    def plan(self, policy=None, raw=None, pin=None):
        raw = raw if raw is not None else PLAN["json_bytes"](self.policy if policy is None else policy)
        return PLAN["restricted_plan"](raw, pin or sha(raw), self.work, self.erpctl, 4096,
                                       deepcopy(self.release))

    def test_scoped_report_allowed_only_in_restricted_plan(self):
        files = self.plan()
        inventory = json.loads(files["inventory.json"])
        self.assertEqual(inventory["compose_sha256"], self.policy["compose_sha256"])
        raw = PLAN["json_bytes"](self.policy)
        with self.assertRaisesRegex(ValueError, "review schema"):
            PLAN["read_review"](raw, sha(raw), self.work, PLAN["PRODUCT_ROLES"])

    def test_review_pin_shape_and_validity(self):
        with self.assertRaisesRegex(ValueError, "risk review SHA"):
            self.plan(pin="0" * 64)
        with self.assertRaisesRegex(ValueError, "duplicate JSON key"):
            self.plan(raw=b'{"profile":1,"profile":2}')
        for key, value, error in (
            ("reviewed_at", self.timestamp(1), "expiry"),
            ("stores", {}, "unexpected or missing"),
            ("compose_sha256", "0" * 64, "synthetic topology"),
            ("publications_sha256", "0" * 64, "static input pins"),
        ):
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, error):
                self.plan({**self.policy, key: value})
        for days in (-1, 8):
            policy = deepcopy(self.policy)
            policy["stores"]["mongo"]["expires_at"] = self.timestamp(days)
            with self.subTest(days=days), self.assertRaisesRegex(ValueError, "expiry"):
                self.plan(policy)

    def test_wrong_report_subject_and_changed_findings(self):
        path = self.work / "mongo.json"
        original = json.loads(path.read_bytes())
        for key, value, error in (
            ("ArtifactName", "docker.io/library/mongo:latest", "scan subject"),
            ("Results", [{"Vulnerabilities": []}], "scan digest"),
        ):
            path.write_text(json.dumps({**original, key: value}))
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, error):
                self.plan()

    def test_domain_review_reuses_ten_refs_and_binds_the_replacement_and_origins(self):
        publication = json.loads(PLAN["restricted_plan"].__globals__["PUBLICATIONS"].read_bytes())
        old = json.loads(self.plan()["rehearsal.json"])["components"]
        revision = "f" * 40
        config = self.blob({"os": "linux", "architecture": "amd64",
                            "config": {"Labels": {"org.opencontainers.image.revision": revision}}})
        manifest = self.blob({"schemaVersion": 2, "mediaType": "application/vnd.oci.image.manifest.v1+json",
                              "config": {"digest": config}, "layers": []})
        receipt = self.blob({"fixture": "reviewed evidence"})[7:]
        workspace = {"manifest": manifest, "config": config, "revision": revision,
                     "backend_revision": publication["backend"]["revision"], "service_version": "0.1.1",
                     **dict.fromkeys(PLAN["EVIDENCE"], receipt)}
        self.release.update(platform_version="0.1.0-alpha.2")
        previous_compose = None
        for pair in (
            {"workspace": "https://workspace.example.test", "identity": "https://auth.example.test"},
            {"workspace": "https://erp.second.test", "identity": "https://sso.second.test"},
        ):
            review = {**self.policy, "profile": DOMAIN_ALPHA, "origins": pair,
                      "workspace": workspace, "edge_sha256": ""}

            def plan(value, draft=False):
                raw = PLAN["json_bytes"](value)
                return PLAN["restricted_plan"](raw, sha(raw), self.work, self.erpctl, 4096,
                                               deepcopy(self.release), DOMAIN_ALPHA, propose_review=draft)

            with self.assertRaisesRegex(ValueError, "edge review hash"):
                plan(review)
            draft = plan(review, draft=True)
            self.assertNotIn("manifest.json", draft)
            approved = json.loads(draft["review.json"])
            bundle = plan(approved)
            self.assertNotEqual(bundle["compose.json"], previous_compose)
            previous_compose = bundle["compose.json"]
            ref = f"ghcr.io/erp4us-org/workspace-ui@{manifest}"
            components = json.loads(bundle["rehearsal.json"])["components"]
            self.assertEqual(components, {**old, "workspace-ui": {"image": ref, "config_digest": config}})
            services = json.loads(bundle["compose.json"])["services"]
            self.assertEqual([name for name, spec in services.items() if "ports" in spec], ["domain-edge"])
            self.assertEqual(services["domain-edge"]["image"], ref)
            self.assertIn(f"--hostname={pair['identity']}", services["preview-identity"]["command"])

            for change in (
                {**approved, "edge_sha256": "0" * 64},
                {**approved, "compose_sha256": self.policy["compose_sha256"]},
                {**approved, "workspace": {**workspace, **publication["published"]["workspace-ui"]}},
                {**approved, "workspace": {**workspace, "backend_revision": "0" * 40}},
                self.policy,
            ):
                with self.assertRaises(ValueError):
                    plan(change)

    def test_exact_https_origins_and_oidc_bindings(self):
        identity = "https://auth.example.test"
        for bad in ("http://erp.example.test", "https://127.0.0.1", "https://erp.example.test:443",
                    "https://erp.example.test/", "https://a@erp.example.test", "https://a.test?q",
                    "https://*.test", "https://a.test\n", "https://a.test#frag", identity):
            with self.subTest(origin=bad), self.assertRaises(ValueError):
                origins({"workspace": bad, "identity": identity})
        audience = "erp4us-master-data"
        client = {"clientId": "erp4us-workspace", "publicClient": True,
                  "directAccessGrantsEnabled": False,
                  "attributes": {"pkce.code.challenge.method": "S256"},
                  "protocolMappers": [{"config": {"included.custom.audience": audience}}]}
        realm = {"realm": "erp4us-preview", "clients": [client]}
        policy = {"issuer": "https://127.0.0.1:9443/realms/erp4us-preview", "audience": audience,
                  "principals": {"fixture": {"grants": []}}}
        workspace = "https://workspace.example.test"
        issuer, config = configure_identity(realm, policy, {"workspace": workspace, "identity": identity})
        self.assertEqual(config, {"workspaceOrigin": workspace,
                                  "issuer": "https://auth.example.test/realms/erp4us-preview",
                                  "clientId": "erp4us-workspace"})
        self.assertEqual(issuer, config["issuer"])
        self.assertEqual(policy["issuer"], issuer)
        self.assertEqual(policy["audience"], audience)
        self.assertEqual(policy["principals"], {"fixture": {"grants": []}})
        self.assertEqual(client["redirectUris"], [workspace + "/auth/callback"])
        self.assertEqual(client["webOrigins"], [workspace])
        self.assertEqual(client["attributes"]["post.logout.redirect.uris"], workspace + "/local-access")

    def test_demo_route_fixture_reuses_alpha2_pins_without_a_release_manifest(self):
        assemble = runpy.run_path(str(ROOT / "scripts/assemble-alpha2-candidate.py"))["assemble"]
        baseline = assemble()
        fixture = assemble(demo_route_fixture=True)
        self.assertEqual(set(fixture), {"compose.json", "inventory.json", "demo-oidc.json", "edge.conf"})
        inventory = json.loads(fixture["inventory.json"])
        self.assertEqual(inventory["profile"], "alpha3-demo-route-fixture")
        self.assertEqual(inventory["platform_version"], "0.1.0-alpha.2")
        self.assertEqual(inventory["components"], json.loads(baseline["inventory.json"])["components"])
        config = json.loads(fixture["demo-oidc.json"])
        self.assertEqual(config["workspaceOrigin"], "https://workspace.example.test")
        self.assertEqual(config["issuer"], "https://identity.example.test/realms/erp4us-preview")
        services = json.loads(fixture["compose.json"])["services"]
        self.assertEqual([name for name, spec in services.items() if "ports" in spec], ["domain-edge"])
        self.assertEqual(services["domain-edge"]["ports"][0]["host_ip"], "127.0.0.1")
        self.assertTrue(all("build" not in spec for spec in services.values()))
        self.assertEqual({spec["image"] for spec in services.values()},
                         {pin["image"] for pin in inventory["components"].values()})
        with self.assertRaisesRegex(ValueError, "requires two .test origins"):
            edge_config(json.loads(baseline["inventory.json"])["origins"],
                        public_synthetic=True, demo_route_fixture=True)
        with self.assertRaisesRegex(ValueError, "public edge model"):
            edge_config(inventory["origins"], demo_route_fixture=True)

    def test_exact_private_plan_rejects_candidate_substitution_before_evidence_loading(self):
        intake, _, stores = alpha2_intake()
        review = {**self.policy, "profile": DOMAIN_PRIVATE, "origins": intake["origins"],
                  "workspace": intake["workspace"], "publications_sha256": intake["publications_sha256"],
                  "edge_sha256": "", "access_review_sha256": ""}
        for role, pins in stores["stores"].items():
            review["stores"][role].update({key: pins[key] for key in ("image", "config_digest")})

        def propose(value):
            raw = PLAN["json_bytes"](value)
            return PLAN["restricted_plan"](raw, sha(raw), self.work, self.erpctl, 4096,
                                           deepcopy(self.release), DOMAIN_PRIVATE,
                                           propose_review=True, exact_alpha2=True)

        # Matching pins reach ordinary evidence validation, where the synthetic
        # publication index in this test intentionally differs from the real one.
        with self.assertRaisesRegex(ValueError, "reviewed publications and static input pins"):
            propose(review)
        for section, key in (
            ("origins", "workspace"), ("workspace", "scan_sha256"),
            ("workspace", "manifest"), ("workspace", "config"),
            ("mongo", "image"), ("nats", "config_digest"),
        ):
            changed = deepcopy(review)
            target = changed["stores"][section] if section in stores["stores"] else changed[section]
            target[key] = "substituted candidate input"
            with self.subTest(section=section, key=key), self.assertRaisesRegex(ValueError, "exact alpha.2 intake"):
                propose(changed)

    def test_containerd_store_requires_the_exact_local_config_blob(self):
        config = PLAN["json_bytes"]({"os": "linux", "architecture": "amd64"})
        config_id = "sha256:" + sha(config)
        manifest = PLAN["json_bytes"]({"schemaVersion": 2, "config": {"digest": config_id}, "layers": []})
        manifest_id = "sha256:" + sha(manifest)

        def image_export(config_bytes):
            stream = io.BytesIO()
            with tarfile.open(fileobj=stream, mode="w") as archive:
                for pin, data in ((manifest_id, manifest), (config_id, config_bytes)):
                    info = tarfile.TarInfo(f"blobs/{pin.replace(':', '/')}")
                    info.size = len(data)
                    archive.addfile(info, io.BytesIO(data))
            stream.seek(0)
            return stream

        RUNNER["check_exported_config"](image_export(config), manifest_id, config_id)
        with self.assertRaisesRegex(RUNNER["RehearsalError"], "metadata hash mismatch"):
            RUNNER["check_exported_config"](image_export(b"wrong config"), manifest_id, config_id)

    def test_stack_checks_domain_and_loopback_metadata_separately(self):
        start_stack = RUNNER["start_stack"]
        domain = {"workspace": "https://workspace.example.test", "identity": "https://auth.example.test"}
        loopback_config = {"issuer": "https://127.0.0.1:9443/realms/erp4us-preview",
                           "clientId": "erp4us-workspace"}
        domain_config = {**loopback_config, "workspaceOrigin": domain["workspace"],
                         "issuer": "https://auth.example.test/realms/erp4us-preview"}
        domain_url = Mock(return_value=json.dumps(domain_config))
        opener = Mock()
        opener.open.return_value = io.BytesIO(json.dumps(loopback_config).encode())
        runtime = Mock()
        components = {"mongo": {"image": "fixture"}}
        with patch.dict(start_stack.__globals__, {"start_identity": Mock(),
                                                 "domain_https": domain_url,
                                                 "build_opener": Mock(return_value=opener)}):
            args = SimpleNamespace(work=self.work, profile=DOMAIN_ALPHA, tls=None)
            start_stack(args, {}, runtime, components, {}, {"origins": domain})
            domain_url.assert_called_once_with(self.work, domain["workspace"], "/demo-oidc.json")

            domain_url.return_value = json.dumps({key: domain_config[key] for key in loopback_config})
            with self.assertRaisesRegex(RUNNER["RehearsalError"], "unexpected OIDC configuration"):
                start_stack(args, {}, runtime, components, {}, {"origins": domain})

            args.profile = None
            start_stack(args, {}, runtime, components, {}, {})
            opener.open.assert_called_once_with("http://127.0.0.1:4200/demo-oidc.json", timeout=5)
