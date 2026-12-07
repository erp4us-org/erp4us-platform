import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


RENDERER = Path(__file__).resolve().parents[2] / "scripts" / "alpha-model-profile.py"
EMBEDDING = {"model_id": "test-vector", "dimensions": 3, "index_version": "v1"}
PROFILE = {
    "mode": "on",
    "master_data": "127.0.0.1:8080",
    "inventory": "127.0.0.1:8081",
    "model": {
        "scope": {"tenant": "ddcae139-c1e8-47d2-8b48-349cb6f30ce5",
                  "organization": "3e793fb5-75a7-45f6-8f66-45a58fcec674"},
        "calls_per_minute": 2,
        "generation": {"endpoint": "127.0.0.1:18888", "model_id": "test-text",
                       "max_input_tokens": 1024, "secret_file": "/run/secrets/not-present"},
    },
    "embedding": EMBEDDING.copy(),
    "index": EMBEDDING.copy(),
}
HTTPS_ENDPOINT = {
    "origin": "https://model.invalid:18888",
    "connect_ip": "127.0.0.1",
    "ca_file": "/run/model/ca.der",
}


def https_profile():
    profile = copy.deepcopy(PROFILE)
    profile.update(mode="trusted-https", embedding=None, index=None)
    profile["model"]["generation"]["endpoint"] = HTTPS_ENDPOINT.copy()
    return profile


class AlphaModelProfileTests(unittest.TestCase):
    def run_renderer(self, profile, existing=False):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            source, output = path / "profile.json", path / "registry.json"
            source.write_text(profile if isinstance(profile, str) else json.dumps(profile))
            if existing:
                output.write_text("unchanged")
            result = subprocess.run(
                [sys.executable, "-B", RENDERER, "--profile", source, "--output", output],
                capture_output=True, text=True, timeout=5,
            )
            if output.exists():
                if not existing:
                    self.assertEqual(output.stat().st_mode & 0o777, 0o600)
                return result, output.read_text()
            return result, None

    def assert_rejected(self, profile, reason):
        result, output = self.run_renderer(profile)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, "")
        self.assertEqual(result.stderr, f"alpha model profile: {reason}\n")
        self.assertIsNone(output)

    def test_on_only_activates_fast_text_and_keeps_secret_as_reference(self):
        result, output = self.run_renderer(PROFILE)
        self.assertEqual(result.returncode, 0, result.stderr)
        model = json.loads(output)["model"]
        self.assertEqual(model["egress"], "loopback_no_upstream")
        self.assertEqual(model["routes"], {"fast": "generation"})
        self.assertEqual(list(model["profiles"]), ["generation"])
        self.assertEqual(model["profiles"]["generation"]["openai"], {
            "endpoint": "127.0.0.1:18888", "model": "test-text",
            "max_input_tokens": 1024, "secret_file": "/run/secrets/not-present",
        })
        self.assertNotIn("test-vector", output)

    def test_off_has_only_owner_sockets(self):
        off = dict(PROFILE, mode="off", model=None, embedding=None, index=None)
        result, output = self.run_renderer(off)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(output), {key: off[key] for key in ("master_data", "inventory")})
        self.assert_rejected(dict(off, model=PROFILE["model"]), "off profile")

    def test_https_matches_owner_contract_with_inactive_capabilities(self):
        result, output = self.run_renderer(https_profile())
        self.assertEqual(result.returncode, 0, result.stderr)
        model = json.loads(output)["model"]
        self.assertEqual(model["egress"], "trusted_https")
        self.assertEqual(model["routes"], {"fast": "generation", "assistant": "assistant",
                                          "reasoning": "reasoning", "embedding": "embedding"})
        self.assertEqual(model["profiles"], {
            "generation": {"capability": "text", "openai": {
                "endpoint": HTTPS_ENDPOINT, "model": "test-text",
                "max_input_tokens": 1024, "secret_file": "/run/secrets/not-present",
            }},
            "assistant": {"capability": "text"},
            "reasoning": {"capability": "text"},
            "embedding": {"capability": "embedding"},
        })

    def test_https_denies_non_fixture_and_ambiguous_destinations(self):
        for origin in ("https://models.example.com", "https://127.0.0.1:18888",
                       "http://model.invalid", "https://user@model.invalid",
                       "https://model.invalid/", "https://model.invalid?",
                       "https://model.invalid:0", "https://model.invalid#"):
            with self.subTest(origin=origin):
                profile = https_profile()
                profile["model"]["generation"]["endpoint"]["origin"] = origin
                self.assert_rejected(profile, "model.generation.endpoint.origin")
        for field, value, reason in (
            ("connect_ip", "192.0.2.1", "connect_ip or port"),
            ("origin", "https://model.invalid:65536", "connect_ip or port"),
            ("ca_file", "ca.der", "ca_file"),
        ):
            with self.subTest(field=field):
                profile = https_profile()
                profile["model"]["generation"]["endpoint"][field] = value
                self.assert_rejected(profile, f"model.generation.endpoint.{reason}")
        profile = https_profile()
        profile["model"]["generation"]["endpoint"]["origin"] = "https://model.invalid:8080"
        self.assert_rejected(profile, "model.generation.endpoint overlaps owner")
        profile = https_profile()
        profile["model"]["generation"]["secret_file"] = None
        self.assert_rejected(profile, "model.generation.secret_file")
        self.assert_rejected(dict(https_profile(), index=EMBEDDING),
                             "trusted-https fixture does not admit an embedding/index configuration")

    def test_changed_embedding_identity_requires_reindex(self):
        for field, value in (("model_id", "another-model"), ("dimensions", 4), ("index_version", "v2")):
            with self.subTest(field=field):
                profile = dict(PROFILE, index=dict(EMBEDDING, **{field: value}))
                self.assert_rejected(profile, "embedding/index mismatch; reindex required")
        self.assert_rejected(dict(PROFILE, index=None), "index")

    def test_non_loopback_and_owner_overlap_are_rejected(self):
        for endpoint in ("http://127.0.0.1:18888", "localhost:18888", "192.0.2.1:80",
                         "127.0.0.1:0", "127.0.0.1:65536", "127.256.0.1:80"):
            with self.subTest(endpoint=endpoint):
                profile = copy.deepcopy(PROFILE)
                profile["model"]["generation"]["endpoint"] = endpoint
                self.assert_rejected(profile, "model.generation.endpoint")
        profile["model"]["generation"]["endpoint"] = PROFILE["master_data"]
        self.assert_rejected(profile, "model.generation.endpoint overlaps owner")

    def test_budget_and_secret_validation_are_redacted(self):
        for key, value in (("max_input_tokens", 2049), ("max_input_tokens", True),
                           ("secret_file", "not-an-absolute-path"),
                           ("secret_file", "/path/../synthetic-token")):
            with self.subTest(key=key):
                profile = copy.deepcopy(PROFILE)
                profile["model"]["generation"][key] = value
                self.assert_rejected(profile, f"model.generation.{key}")
        profile = copy.deepcopy(PROFILE)
        profile["model"]["calls_per_minute"] = 61
        self.assert_rejected(profile, "model.calls_per_minute")
        self.assert_rejected('{"mode":"off","mode":"on"}', "duplicate JSON field")

    def test_preserves_existing_output(self):
        result, content = self.run_renderer(PROFILE, existing=True)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(content, "unchanged")
