#!/usr/bin/env python3
"""Rehearse the populated NovaMotion v1 classified catalog in disposable Compose."""

import argparse
import json
from pathlib import Path
import signal
import socket
import subprocess
from tempfile import TemporaryDirectory

from material_allocation import (
    PREVIEW_ISSUER, checkout, clean_project, disposable_environment,
    require_unused_project, start_quote_identity,
)
from qualified_identity import write_qualified_identity_override


# Backend #468 is included in this tested main revision. UI #207 includes
# the class detail from #203 and uses the same Backend compatibility pin.
BACKEND = "4112be9042d7c22f4c669965d150d5b07f636cfd"
UI = "f4d96a54b381d2876a61596b48c191b614f020cd"
NOVA_SCOPE = ("ddcae139-c1e8-47d2-8b48-349cb6f30ce5", "3e793fb5-75a7-45f6-8f66-45a58fcec674")
ARTICLE_READ = "master-data.article.read"
CLASSIFICATION_READ = "master-data.classification.read"


def grant_rehearsal_readers(identity):
    policy_path = identity / "identity-policy.json"
    policy = json.loads(policy_path.read_text(encoding="utf-8"))
    if policy["issuer"] != PREVIEW_ISSUER:
        raise RuntimeError("Classification rehearsal requires the isolated Preview issuer")
    for subject, permissions in (
        ("142a290f-4bbc-438e-aefe-e3697a8bcd16", [ARTICLE_READ, CLASSIFICATION_READ]),
        ("154474cf-c105-473e-9843-38dd023d8a39", [ARTICLE_READ]),
    ):
        policy["principals"][subject]["grants"] = [{
            "tenant_id": NOVA_SCOPE[0], "organization_id": NOVA_SCOPE[1],
            "permissions": permissions,
        }]
    policy_path.write_text(json.dumps(policy), encoding="utf-8")


def seed_and_replay(backend, execution, compose, env):
    execution.run(["python3", "-B", "tests/integration/identity_fixture.py"], env, timeout=30)
    execution.run([*compose, "up", "--build", "--wait", "--wait-timeout", "90", "master-data"],
                  env, timeout=1200)
    probe = """
import json
from novamotion_classification import seed, fixture_id
from smoke import request, wait_until_ready

wait_until_ready()
status, _, original = request('/v1/articles:find-by-sku?sku=NM-SCREW')
assert status == 200, 'The base catalog must already contain NM-SCREW'
receipt = seed(request)
assert receipt['articles'][0]['id'] == original['id'], 'Classification must retain the original Article'
receipt['thread_id'] = fixture_id('thread')
receipt['material_id'] = fixture_id('material')
print(json.dumps(receipt))
"""
    receipts = []
    for _ in range(2):
        execution.run([*compose, "run", "--rm", "-T", "master-data-catalog-seed"], env, timeout=120)
        receipts.append(json.loads(subprocess.check_output(
            ["python3", "-B", "-c", probe], cwd=backend, env=env | {"PYTHONPATH": "tests/integration"},
            text=True, timeout=120,
        )))
    if receipts[0] != receipts[1]:
        raise RuntimeError("The classified catalog identities or pinned revisions changed on seed replay")
    print("NovaMotion seed and replay preserved Article, class, definition and assignment identities", flush=True)
    return receipts[0]


def rehearse(work, check_config):
    backend = checkout(work, "erp4us", BACKEND)
    # Run the pinned helper in its own checkout, as the existing source lanes do.
    import sys
    sys.path.insert(0, str(backend / "tests/integration"))
    import execution_browser as execution

    identity = backend / ".erp4us-preview"
    seed_identity = backend / ".dev-auth"
    env = disposable_environment(work) | {"ERP4US_PORT": execution.PORTS["ERP4US_PORT"],
                                          "ERP4US_IDENTITY_DIR": str(identity)}
    seed_env = env | {
        "ERP4US_IDENTITY_DIR": str(seed_identity),
        "ERP4US_TEST_IDENTITY_DIR": str(seed_identity),
        "ERP4US_TEST_ENV_FILE": env["ERP4US_ENV_FILE"],
    }
    execution.run(["sh", "scripts/init-dev.sh"], env, timeout=30)
    execution.run(["python3", "scripts/preview-identity.py", "prepare"], env, timeout=30)
    grant_rehearsal_readers(identity)
    compose = ["docker", "compose", "--env-file", env["ERP4US_ENV_FILE"],
               "-f", "compose.yaml", "-f", "compose.manufacturing.yaml",
               "-f", "compose.preview-identity.yaml"]
    for config_env in (seed_env, env):
        execution.run([*compose, "config", "--quiet"], config_env, timeout=30)
    if check_config:
        return

    require_unused_project(backend, env)
    for port in (4200, 9443, int(env["ERP4US_PORT"])):
        with socket.socket() as probe:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            probe.bind(("127.0.0.1", port))
            probe.listen(1)

    override = work / "identity-image.yaml"
    write_qualified_identity_override(backend, env, override)
    compose += ["-f", str(override)]
    try:
        seed_and_replay(backend, execution, compose, seed_env)
        start_quote_identity(backend, execution, compose, env)
        # Replace the synthetic issuer on Master Data and retain only the data.
        execution.run([*compose, "up", "--no-build", "--wait", "--wait-timeout", "90",
                       "master-data"], env, timeout=180)
    finally:
        clean_project(backend, execution, compose, env)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check-config", action="store_true", help="render the disposable Compose models only")
    args = parser.parse_args()
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    with TemporaryDirectory(prefix="erp4us-classified-catalog-") as directory:
        rehearse(Path(directory), args.check_config)


if __name__ == "__main__":
    main()
