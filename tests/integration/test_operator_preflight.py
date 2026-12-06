import copy
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts/rehearsal"))

import operator_preflight as operator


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
