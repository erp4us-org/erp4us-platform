"""Use the pinned Backend's qualified Preview identity in disposable CI only."""

import re
import subprocess
from time import monotonic


def select_qualified_identity(backend, env):
    output = subprocess.check_output(
        ["python3", "scripts/quality/identity-image-pin.py"], cwd=backend, env=env,
        text=True, timeout=30,
    )
    pin = dict(line.split("=", 1) for line in output.splitlines())
    if pin.get("qualified") != "true":
        raise RuntimeError("Preview identity inputs do not match the Backend qualification")
    if not re.fullmatch(r"ghcr\.io/erp4us-org/preview-keycloak@sha256:[0-9a-f]{64}", pin["image"]):
        raise RuntimeError("Preview identity qualification must pin an exact GHCR digest")
    if not re.fullmatch(r"[0-9a-f]{40}", pin["source"]):
        raise RuntimeError("Preview identity qualification must pin its producer revision")
    return pin


def verify_identity_provenance(pin, env):
    subprocess.run(
        ["gh", "attestation", "verify", f"oci://{pin['image']}",
         "--repo", "erp4us-org/erp4us",
         "--signer-workflow", "erp4us-org/erp4us/.github/workflows/publish-preview-identity.yml",
         "--source-ref", "refs/heads/main", "--source-digest", pin["source"],
         "--cert-oidc-issuer", "https://token.actions.githubusercontent.com",
         "--predicate-type", "https://slsa.dev/provenance/v1", "--deny-self-hosted-runners"],
        env=env, check=True, timeout=120,
    )


def pull_identity(pin, env):
    image = pin["image"]
    started = monotonic()
    subprocess.run(["docker", "pull", "--platform", "linux/amd64", image],
                   env=env, check=True, timeout=300)
    platform, *digests = subprocess.check_output(
        ["docker", "image", "inspect", "--format",
         "{{.Os}}/{{.Architecture}}{{range .RepoDigests}}{{println}}{{.}}{{end}}", image],
        env=env, text=True, timeout=30,
    ).splitlines()
    if platform != "linux/amd64":
        raise RuntimeError(f"Unexpected Preview identity platform: {platform}")
    if image not in digests:
        raise RuntimeError("Preview identity readback did not include the qualified digest")
    print(f"Qualified Preview identity from {pin['source']}: {image}; "
          f"pull and check: {monotonic() - started:.1f}s", flush=True)
    return image


def pull_qualified_identity(backend, env):
    return pull_identity(select_qualified_identity(backend, env), env)


def write_qualified_identity_override(backend, env, override):
    image = pull_qualified_identity(backend, env)
    override.write_text(
        f"services:\n  preview-identity:\n    image: {image}\n"
        "    pull_policy: never\n    build: !reset null\n",
        encoding="utf-8",
    )
