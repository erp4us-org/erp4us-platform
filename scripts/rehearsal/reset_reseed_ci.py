#!/usr/bin/env python3
"""Rehearse the upstream destructive reset on its own disposable hosted runner."""

from contextlib import nullcontext
import json
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory, TemporaryFile
import time

from qualified_identity import pull_qualified_identity
from reset_preflight import (
    BACKEND, DOCKER, LABEL, PROJECT, Inventory, Refused, clean_environment,
    compose_model, preflight,
)
from source_checkout import checkout


ISSUER = "https://127.0.0.1:9443/realms/erp4us-preview"
CLIENT_ID = "erp4us-workspace"
CURL = ("curl", "-q", "-fsS", "--noproxy", "*", "--max-time", "5")
MARKER = "/data/db/.platform-reset-reseed-fixture"
START_TIMEOUT = 2400
EARLY_START_WINDOW = 300


class LauncherExit(RuntimeError):
    """The pinned launcher ran and exited with a nonzero status."""


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def launcher_checkpoint(backend, env):
    # Inspect only public metadata presence and selected project service states.
    # Never read the generated env, container configuration, or launcher output.
    oidc = "present" if (backend / "ui/public/demo-oidc.json").is_file() else "absent"
    services = ("preview-identity", "procurement", "inventory-worker", "mongo", "mongo-init", "delivery-init")
    try:
        rows = subprocess.check_output(
            [*DOCKER, "ps", "--all", "--filter", f"label={LABEL}project={PROJECT}",
             "--format", f'{{{{.Label "{LABEL}service"}}}}\t{{{{.State}}}}\t{{{{.Status}}}}'],
            cwd=backend, env=env, stderr=subprocess.DEVNULL, timeout=5,
        ).decode("ascii", errors="replace").splitlines()
    except (OSError, subprocess.SubprocessError):
        return f"public OIDC metadata={oidc}; project states unavailable"

    states = ("created", "running", "restarting", "exited", "dead", "paused", "removing")
    observations = {service: set() for service in services}
    for row in rows:
        service, _, state_and_status = row.partition("\t")
        state, _, status = state_and_status.partition("\t")
        if service not in observations or state not in states:
            continue
        # Docker's display status includes durations. Emit only fixed categories.
        if state == "running" and status.startswith("Up ") and status.endswith(" (unhealthy)"):
            state = "running (unhealthy)"
        elif state == "exited" and re.match(r"Exited \([1-9][0-9]*\) ", status):
            state = "exited (nonzero)"
        observations[service].add(state)
    summary = ", ".join(
        f"{service}={','.join(sorted(observed)) or 'not observed'}"
        for service, observed in observations.items()
    )
    return f"public OIDC metadata={oidc}; {summary}"


def launcher_diagnostic(output, *, before_oidc):
    # Inspect only the terminal output, and emit fixed labels rather than
    # copying any substrings (including URLs and command arguments) to CI.
    end = output.seek(0, os.SEEK_END)
    output.seek(max(0, end - 32 * 1024))
    tail = output.read(32 * 1024).lower()
    identity_build_failed = b"target preview-identity: failed to solve" in tail
    build_failed = identity_build_failed or b"failed to solve:" in tail
    if build_failed and (identity_build_failed or before_oidc):
        # With the pinned start script, configure publishes metadata after
        # the identity build and before any of the owner builds.
        stage = "Preview identity source build failed"
        failed = re.findall(rb"(?m)^(#\d+) error:", tail)
        if failed:
            vertex = failed[-1]
            command = next((line for line in tail.splitlines() if line.startswith(vertex + b" [")), b"")
            for marker, label in (
                (b"load metadata for registry.access.redhat.com/ubi9/", "Red Hat UBI base image metadata"),
                (b"temurin21-binaries", "GitHub Temurin download"),
                (b"repo.maven.apache.org", "Maven distribution download (with Apache archive fallback)"),
                (b"github.com/keycloak/keycloak.git", "GitHub Keycloak source fetch"),
                (b"/bin/mvn ", "Keycloak Maven build"),
                (b"dnf install ", "Red Hat UBI package install"),
                (b"ubi-null.sh ", "Keycloak runtime assembly"),
            ):
                if marker in command:
                    stage += f" ({label})"
                    break
    elif build_failed:
        stage = "Compose image build failed (target unavailable)"
    elif b"local preview identity provider did not become ready" in tail:
        stage = "Preview identity readiness failed"
    else:
        stage = "no recognized terminal diagnostic"
    rate_limited = re.search(rb"(?:returned error:|status code:?) 429\b", tail) is not None
    if rate_limited:
        stage += "; HTTP 429 observed in launcher output"
    return stage


def run_launcher(backend, env, action, *args, timeout, launcher=None, diagnose=False):
    launcher = launcher or f"scripts/demo-{action}.sh"
    error = RuntimeError
    diagnostic = ""
    # The operator run can inspect a private temporary stream. Never keep
    # raw output as a named log or artifact; other callers still discard it.
    stderr = subprocess.STDOUT if diagnose else subprocess.DEVNULL
    with (TemporaryFile() if diagnose else nullcontext(subprocess.DEVNULL)) as output:
        try:
            result = subprocess.run(
                ["sh", launcher, *args], cwd=backend, env=env, timeout=timeout,
                stdout=output, stderr=stderr,
            )
        except subprocess.TimeoutExpired:
            outcome = f"timeout after {timeout}s"
        except OSError:
            outcome = "could not launch shell"
        else:
            if result.returncode == 0:
                return
            outcome = f"exit {result.returncode}"
            if result.returncode > 0:
                error = LauncherExit
        if diagnose:
            stage = launcher_diagnostic(
                output, before_oidc=not (backend / "ui/public/demo-oidc.json").is_file(),
            )
            diagnostic = f"; {stage}"
    message = f"Pinned {Path(launcher).name} failed ({outcome}){diagnostic}; {launcher_checkpoint(backend, env)}"
    print(message, flush=True)
    raise error(message)


def smoke(backend, env):
    # Readiness is bounded even when an owner has not started listening yet.
    for port in (8080, 8090, 8092):
        subprocess.run(
            [*CURL, "--retry", "12", "--retry-connrefused", "--retry-max-time", "45",
             "-o", os.devnull, f"http://127.0.0.1:{port}/health/ready"],
            env=env, check=True, timeout=55, stderr=subprocess.DEVNULL,
        )
    discovery = json.loads(subprocess.check_output(
        [*CURL, "--max-filesize", "65536", "--cacert", str(backend / ".erp4us-preview/provider/localhost.crt"),
         f"{ISSUER}/.well-known/openid-configuration"],
        env=env, timeout=10, stderr=subprocess.DEVNULL,
    ))
    browser = json.loads((backend / "ui/public/demo-oidc.json").read_text())
    require(browser == {"issuer": ISSUER, "clientId": CLIENT_ID}
            and discovery["issuer"] == ISSUER
            and discovery["authorization_endpoint"] == f"{ISSUER}/protocol/openid-connect/auth",
            "Unexpected default Preview realm or browser config")


def require_denied(backend, project, reason):
    try:
        preflight(backend, project, "default")
    except Refused as error:
        require(reason in str(error), f"Preflight refused for the wrong reason: {error}")
    else:
        raise RuntimeError("Preflight incorrectly accepted an unsafe target")


def require_empty(inventory):
    require(not inventory.docker("ps", "--all", "--quiet").strip(), "The disposable daemon has containers")
    require(not inventory.docker("volume", "ls", "--quiet").strip(), "The disposable daemon has volumes")
    require(not inventory.docker("network", "ls", "--quiet", "--filter", f"label={LABEL}project={PROJECT}").strip(),
            "The Preview project already has a network")


def start_preview(backend, env, inventory, *, cold, launcher=None, diagnose=False):
    started = time.monotonic()
    try:
        run_launcher(backend, env, "start", timeout=START_TIMEOUT, launcher=launcher, diagnose=diagnose)
    except LauncherExit as failure:
        if (not cold or time.monotonic() - started > EARLY_START_WINDOW
                or (backend / "ui/public/demo-oidc.json").exists()):
            raise
        # A cold source build can fail before Compose creates any resources.
        # Keep the original failure visible and retry only on a verified empty
        # hosted fixture; never clean up a partial start to make it retryable.
        require_empty(inventory)
        print("Retrying cold Preview start once on the verified empty fixture", flush=True)
        remaining = int(START_TIMEOUT - (time.monotonic() - started))
        run_launcher(backend, env, "start", timeout=remaining, launcher=launcher, diagnose=diagnose)


def prepare_qualified_launcher(backend):
    # Preflight requires the exact pinned file list in every container's Compose labels.
    source = (backend / "scripts/demo-start.sh").read_text(encoding="utf-8")
    command = "\ncompose up --build -d preview-identity\n"
    require(source.count(command) == 1, "Pinned launcher identity startup has changed")
    launcher = "scripts/demo-start-qualified-ci.sh"
    (backend / launcher).write_text(source.replace(
        command, "\ncompose up --no-build --pull never -d preview-identity\n",
    ), encoding="utf-8")
    return launcher


def stage_qualified_launcher(work, backend, env, inventory):
    launcher = prepare_qualified_launcher(backend)
    image = pull_qualified_identity(work, env)
    identity_id = inventory.docker("image", "inspect", "--format", "{{.Id}}", image).strip()
    # Keep the byte-pinned Compose files and their ownership labels unchanged.
    service = compose_model(backend, env)["services"]["preview-identity"]
    inventory.docker("image", "tag", identity_id, service["image"])
    return launcher, identity_id


def require_qualified_identity_running(inventory, identity_id):
    actual_id = inventory.docker("container", "inspect", "--format", "{{.Image}}",
                                 f"{PROJECT}-preview-identity-1").strip()
    require(actual_id == identity_id, "Preview identity container did not use the qualified image")
    print(f"Running Preview identity matches pulled image ID: {identity_id}", flush=True)


def rehearse(work, backend, env):
    inventory = Inventory(backend, env)
    require_empty(inventory)
    services = compose_model(backend, env)["services"]
    mongo_image = services["mongo"]["image"]
    launcher, identity_id = stage_qualified_launcher(work, backend, env, inventory)
    for cycle in (1, 2):
        start = time.monotonic()
        start_preview(backend, env, inventory, cold=cycle == 1, launcher=launcher)
        require_qualified_identity_running(inventory, identity_id)
        smoke(backend, env)
        preflight(backend, PROJECT, "default")
        require_denied(backend, PROJECT + "-wrong", "select project")

        mongo = f"{PROJECT}-mongo-1"
        # Test for the absence of a persistent synthetic artifact without reading
        # database data or credentials.
        inventory.docker("exec", mongo, "test", "!", "-e", MARKER)
        inventory.docker("exec", mongo, "touch", MARKER)
        inventory.docker("exec", mongo, "test", "-f", MARKER)
        print(f"Cycle {cycle}: pinned seed jobs, owner readiness and default OIDC smoke passed "
              f"({time.monotonic() - start:.0f}s including build)", flush=True)

        foreign = inventory.docker(
            "create", "--mount", f"type=volume,source={PROJECT}_mongo-data,target=/data/db",
            mongo_image, "true",
        ).strip()
        try:
            require_denied(backend, PROJECT, "foreign container attachment")
            inventory.docker("exec", mongo, "test", "-f", MARKER)
        finally:
            inventory.docker("rm", "--volumes", foreign)
        preflight(backend, PROJECT, "default")
        run_launcher(backend, env, "reset", "--discard-preview-data", timeout=180)
        require_empty(inventory)
        require(not (backend / ".erp4us-preview").exists(), "Reset left active identity files")
        require(not (backend / "ui/public/demo-oidc.json").exists(), "Reset left the old browser config")
        require(len(list(backend.glob(".erp4us-preview-archive-*/identity"))) == cycle,
                "Reset did not archive this cycle's private identity")
        print(f"Cycle {cycle}: wrong project and shared volume refused; Preview stores removed", flush=True)


def main():
    require(os.environ.get("GITHUB_ACTIONS") == "true" and os.environ.get("RUNNER_ENVIRONMENT") == "github-hosted",
            "Run only in the dedicated GitHub-hosted reset/reseed job")
    with TemporaryDirectory(prefix="erp4us-reset-") as directory:
        work = Path(directory).resolve()
        backend = checkout(work, "erp4us", BACKEND)
        env = dict(clean_environment(), DOCKER_HOST=DOCKER[-1], DOCKER_CONFIG=str(work / "docker"),
                   COMPOSE_PARALLEL_LIMIT="2")
        rehearse(work, backend, env)


if __name__ == "__main__":
    main()
