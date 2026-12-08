"""Use the pinned Backend's qualified Preview identity in disposable CI only."""

import subprocess
from time import monotonic


def write_qualified_identity_override(backend, env, override):
    output = subprocess.check_output(
        ["python3", "scripts/quality/identity-image-pin.py"], cwd=backend, env=env,
        text=True, timeout=30,
    )
    pin = dict(line.split("=", 1) for line in output.splitlines())
    if pin.get("qualified") != "true":
        raise RuntimeError("Preview identity inputs do not match the Backend qualification")
    image = pin["image"]
    started = monotonic()
    subprocess.run(["docker", "pull", "--platform", "linux/amd64", image],
                   env=env, check=True, timeout=300)
    platform = subprocess.check_output(
        ["docker", "image", "inspect", "--format", "{{.Os}}/{{.Architecture}}", image],
        env=env, text=True, timeout=30,
    ).strip()
    if platform != "linux/amd64":
        raise RuntimeError(f"Unexpected Preview identity platform: {platform}")
    override.write_text(
        f"services:\n  preview-identity:\n    image: {image}\n"
        "    pull_policy: never\n    build: !reset null\n",
        encoding="utf-8",
    )
    print(f"Qualified Preview identity from {pin['source']}: {image}; "
          f"pull and check: {monotonic() - started:.1f}s", flush=True)
