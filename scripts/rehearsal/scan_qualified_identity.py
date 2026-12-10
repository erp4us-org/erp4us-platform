#!/usr/bin/env python3
"""Refresh advisory evidence for the Preview identity pins used in hosted rehearsal."""

import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from material_allocation import ARTICLE_SEARCH_BACKEND, BACKEND, checkout
import novamotion_v2
from qualified_identity import pull_identity, select_qualified_identity, verify_identity_provenance


def scan(work):
    docker_config = work / "docker"
    docker_config.mkdir()
    env = dict(os.environ, DOCKER_CONFIG=str(docker_config))
    env.pop("GH_TOKEN", None)
    pins = {}
    for revision in dict.fromkeys((BACKEND, ARTICLE_SEARCH_BACKEND, novamotion_v2.BACKEND)):
        checkout_dir = work / revision
        checkout_dir.mkdir()
        backend = checkout(checkout_dir, "erp4us", revision)
        pin = select_qualified_identity(backend, env)
        pins[(pin["image"], pin["source"])] = pin

    scanner = work / BACKEND / "erp4us/scripts/scan-preview-identity.sh"
    for index, pin in enumerate(pins.values()):
        verify_identity_provenance(pin, dict(env, GH_TOKEN=os.environ["GH_TOKEN"]))
        image = pull_identity(pin, env)
        output = work / f"scan-{index}"
        # Keep individual findings out of public workflow logs. Use the owner
        # gate's unchanged exit status and the private security reporting path.
        with (work / f"scan-{index}.log").open("wb") as log:
            result = subprocess.run(
                ["sh", scanner, image, output], env=env, stdout=log,
                stderr=subprocess.STDOUT, timeout=600,
            )
        report = output / "preview-identity.json"
        if report.is_file():
            findings = [
                finding for target in json.loads(report.read_text())["Results"]
                for finding in (target.get("Vulnerabilities") or [])
            ]
            fixable = sum(bool(finding.get("FixedVersion")) for finding in findings)
            print(f"Preview identity scan: {fixable} fixable, {len(findings) - fixable} without a fix "
                  f"at HIGH/CRITICAL severity for {image}", flush=True)
        if result.returncode:
            raise RuntimeError(f"Preview identity advisory check failed for {image}; "
                               "inspect scanner health and findings through the owner security process")
        print(f"Preview identity advisory gate passed: {image}", flush=True)


if __name__ == "__main__":
    with TemporaryDirectory(prefix="erp4us-identity-scan-") as directory:
        scan(Path(directory))
