#!/usr/bin/env python3
"""Measure and smoke the ordinary Preview launcher on a disposable hosted VM."""

import base64
from contextlib import contextmanager
import hashlib
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import pwd
import shutil
import signal
import socket
import subprocess
from tempfile import TemporaryDirectory, TemporaryFile
from threading import Thread
import time

from material_allocation import BACKEND, UI
from operator_preflight import ORIGIN, check_running, container_stats, listeners, preflight, verify_browser_metadata
from operator_resources import measure
from reset_preflight import FILES, PROJECT, Inventory, clean_environment
from reset_reseed_ci import (
    CURL, ISSUER, require, require_empty, require_qualified_identity_running,
    stage_qualified_launcher, start_preview,
)
from source_checkout import checkout


SSH_PORT = 22222
SOCKS_PORT = 1080
FORWARD_IP = "127.0.0.2"
HERE = Path(__file__).resolve().parent
OPERATOR_TESTS = (
    ("ssh-sales-and-sign-out", "production user saves and confirms a priced order"),
    ("ssh-auditor-and-sign-out", "other tenant cannot read NovaMotion manufacturing data"),
    ("ssh-platform-monitor-and-sign-out", "platform monitor sees actual application health"),
)


def report(stage, **evidence):
    line = json.dumps({"stage": stage, **evidence}, sort_keys=True)
    print(line, flush=True)
    with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a") as summary:
        summary.write(f"- `{line}`\n")


@contextmanager
def measure_phase(stage, work, docker_root):
    evidence = None
    try:
        with measure(work, docker_root) as evidence:
            yield
    finally:
        if evidence:
            report(stage, **evidence)


def quiet(args, cwd, env, timeout):
    result = subprocess.run(args, cwd=cwd, env=env, timeout=timeout,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    # Do not expose command arguments or runtime diagnostics in failure logs.
    require(result.returncode == 0, f"{Path(args[0]).name} failed (exit {result.returncode})")


@contextmanager
def process(args, cwd, env, *, report_stderr=False):
    with subprocess.Popen(args, cwd=cwd, env=env, start_new_session=True,
                          stdout=subprocess.DEVNULL,
                          stderr=None if report_stderr else subprocess.DEVNULL) as child:
        try:
            yield child
        finally:
            if child.poll() is None:
                # sudo forwards TERM to its sshd child; npm processes share the session.
                os.killpg(child.pid, signal.SIGTERM)
                try:
                    child.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    os.killpg(child.pid, signal.SIGKILL)


def wait_for_ssh():
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", SSH_PORT), timeout=1):
                return
        except ConnectionRefusedError:
            time.sleep(0.2)
    raise RuntimeError("the loopback-only fixture SSH server did not start")


def prepare_ssh(work, env):
    require(Path("/usr/sbin/sshd").is_file(), "the hosted image must provide OpenSSH server")
    host_key, client_key, config, known_hosts = (work / name for name in (
        "ssh-host", "ssh-client", "sshd.conf", "known_hosts",
    ))
    for key in (host_key, client_key):
        quiet(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(key)], work, env, 15)
    known_hosts.write_text(f"[127.0.0.1]:{SSH_PORT} " + host_key.with_suffix(".pub").read_text())
    account = pwd.getpwuid(os.getuid()).pw_name
    config.write_text(
        f"Port {SSH_PORT}\nListenAddress 127.0.0.1\nHostKey {host_key}\n"
        f"PidFile {work / 'sshd.pid'}\nAuthorizedKeysFile {client_key.with_suffix('.pub')}\n"
        f"AllowUsers {account}\nAuthenticationMethods publickey\nPasswordAuthentication no\n"
        # Use the runner's ordinary account policy; only public-key auth is enabled.
        "UsePAM yes\nMaxSessions 0\nAllowAgentForwarding no\nX11Forwarding no\n"
        "AllowTcpForwarding local\nPermitOpen 127.0.0.1:4200 127.0.0.1:9443\n"
    )
    quiet(["sudo", "-n", "install", "-d", "-m", "0755", "/run/sshd"], work, env, 15)
    sshd = ["sudo", "-n", "/usr/sbin/sshd", "-f", str(config)]
    quiet([*sshd, "-t"], work, env, 15)
    ssh = ["ssh", "-F", "/dev/null", "-N", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5",
           "-o", "IdentitiesOnly=yes",
           "-o", "IdentityAgent=none",
           "-o", "ExitOnForwardFailure=yes", "-o", "StrictHostKeyChecking=yes",
           "-o", f"UserKnownHostsFile={known_hosts}", "-o", "GlobalKnownHostsFile=/dev/null",
           "-i", str(client_key), "-p", str(SSH_PORT), "-D", f"127.0.0.1:{SOCKS_PORT}"]
    for port in (4200, 9443):
        ssh.extend(("-L", f"{FORWARD_IP}:{port}:127.0.0.1:{port}"))
    ssh.append(f"{account}@127.0.0.1")
    return [*sshd, "-D", "-e"], ssh


@contextmanager
def ssh_forwarding(work, env, ssh_commands):
    occupied = listeners(work, env)
    require(SSH_PORT not in occupied and SOCKS_PORT not in occupied
            and all(occupied.get(port, set()) <= {"127.0.0.1"} for port in (4200, 9443)),
            "fixture SSH or forwarding port already occupied")
    sshd, ssh = ssh_commands
    with process(sshd, work, env, report_stderr=True):
        wait_for_ssh()
        with process(ssh, work, env, report_stderr=True):
            retries = ["--retry", "5", "--retry-connrefused", "--retry-delay", "1"]
            yield [*CURL, *retries]


def verify_ssh_fixture(work, env, ssh_commands):
    class Probe(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(204)
            self.end_headers()

    # Check authentication and an actual forwarded request before a cold build.
    with HTTPServer(("127.0.0.1", 4200), Probe) as server:
        worker = Thread(target=server.serve_forever)
        worker.start()
        try:
            with ssh_forwarding(work, env, ssh_commands) as curl:
                quiet([*curl, "--connect-to", f"127.0.0.1:4200:{FORWARD_IP}:4200",
                       "-o", os.devnull, ORIGIN], work, env, 30)
        finally:
            server.shutdown()
            worker.join()
    report("ssh-fixture", prebuild="strict host key, public-key authentication and fixed TCP forwarding passed")


def prepare_operator_tests(ui, backend):
    tests = ui / "tests"
    spec = (tests / "preview-signin.spec.ts").read_text()
    # Keep the pinned role assertions; adapt transport, private
    # fixture path, and the additional operator-specific identity checks.
    replacements = (
        ("test.use({ ignoreHTTPSErrors: true }); // Only for the locally generated preview certificate.",
         """import { assertAuthorizationTarget, browserGet, signOut, submitSignIn } from './platform-operator-journey';

test.afterEach(async ({ page }, testInfo) => {
  if (testInfo.status === 'passed') await signOut(page);
});"""),
        (": '../.erp4us-preview';", ": process.env.PLATFORM_OPERATOR_IDENTITY;"),
        ("    await page.locator('#username').fill(user);",
         "    await assertAuthorizationTarget(page);\n    await page.locator('#username').fill(user);"),
        ("    await page.locator('#kc-login').click();", "    await submitSignIn(page);"),
        ("  await login(page, 'production');\n  await page.getByRole('link', { name: 'Sales orders' }).click();",
         """  await login(page, 'production');
  await page.getByLabel('Company and organization').selectOption({ label: 'NovaMotion' });
  await page.getByRole('link', { name: 'Sales orders' }).click();"""),
        ("page.request.get('/v1/manufacturing/products'", "browserGet(page, '/v1/manufacturing/products'"),
        ("expect(result.status()).toBe(403);", "expect(result).toBe(403);"),
        ("      await page.request.get('/v1/admin/application-health', {\n"
         "        headers: { Authorization: authorization },\n      })\n    ).status(),",
         "      await browserGet(page, '/v1/admin/application-health', {\n"
         "        headers: { Authorization: authorization },\n      })\n    ),"),
        ("  await login(page, 'platform-monitor');",
         """  const session = page.waitForRequest((request) => request.url().endsWith('/v1/session'));
  await login(page, 'platform-monitor');
  const authorization = (await (await session).allHeaders()).authorization;
  expect(await browserGet(page, '/v1/manufacturing/products', {
    headers: {
      Authorization: authorization,
      'X-Erp4us-Tenant': 'ddcae139-c1e8-47d2-8b48-349cb6f30ce5',
      'X-Erp4us-Organization': '3e793fb5-75a7-45f6-8f66-45a58fcec674',
    },
  })).toBe(403);"""),
    )
    for anchor, replacement in replacements:
        require(spec.count(anchor) == 1, "The pinned browser fixture no longer matches the operator adapter")
        spec = spec.replace(anchor, replacement)
    (tests / "platform-operator-journey.spec.ts").write_text(spec)
    shutil.copyfile(HERE / "operator-journey.ts", tests / "platform-operator-journey.ts")
    shutil.copyfile(HERE / "operator-playwright.config.cjs", ui / "platform-operator-playwright.config.cjs")
    return dict(ERP4US_REAL_OIDC_E2E="1", PLATFORM_OPERATOR_IDENTITY=str(backend / ".erp4us-preview"))


def browser_through_ssh(work, backend, ui, env, docker_root, ssh_commands):
    cert = str(backend / ".erp4us-preview/provider/localhost.crt")
    # Chromium gets only this fixture's public-key exception; curl verifies the
    # certificate and exact issuer through the fixed TCP forward.
    pubkey = subprocess.check_output(["openssl", "x509", "-in", cert, "-pubkey", "-noout"], timeout=10)
    der = subprocess.check_output(["openssl", "pkey", "-pubin", "-outform", "DER"], input=pubkey, timeout=10)
    spki = base64.b64encode(hashlib.sha256(der).digest()).decode()
    proxy = f"socks5://127.0.0.1:{SOCKS_PORT}"
    script = ui / "platform-operator-browser.cjs"
    shutil.copyfile(HERE / "operator-browser.cjs", script)
    browser_env = dict(env, **prepare_operator_tests(ui, backend),
                       PLATFORM_OPERATOR_SOCKS=proxy, PLATFORM_OPERATOR_SPKI=spki)
    with ssh_forwarding(work, env, ssh_commands) as curl:
        quiet([*curl, "--connect-to", f"127.0.0.1:4200:{FORWARD_IP}:4200",
               "-o", os.devnull, f"{ORIGIN}/local-access"], work, env, 30)
        discovery = json.loads(subprocess.check_output(
            [*curl, "--max-filesize", "65536", "--connect-to", f"127.0.0.1:9443:{FORWARD_IP}:9443",
             "--cacert", cert, f"{ISSUER}/.well-known/openid-configuration"],
            cwd=work, env=env, timeout=30, stderr=subprocess.DEVNULL,
        ))
        require(discovery["issuer"] == ISSUER, "OIDC issuer through the fixed forward did not match")
        verify_browser_metadata(subprocess.check_output(
            [*curl, "--max-filesize", "65536", "--connect-to", f"127.0.0.1:4200:{FORWARD_IP}:4200",
             f"{ORIGIN}/demo-oidc.json"], cwd=work, env=env, timeout=30, stderr=subprocess.DEVNULL,
        ))
        quiet(["node", str(script), proxy, spki, ORIGIN, ISSUER], ui, env, 60)
        report("ssh-entry", fixed_tcp_forwards="UI, default browser metadata and TLS-verified OIDC discovery passed",
               browser="Keycloak login form and exact callback target via SSH SOCKS")
        for stage, test in OPERATOR_TESTS:
            with measure_phase(stage, work, docker_root):
                # Only report counts: failures can contain browser URLs,
                # form inputs or headers from the disposable fixture.
                result = subprocess.run(
                    [str(ui / "node_modules/.bin/playwright"), "test", "--reporter=json",
                     "--config", "platform-operator-playwright.config.cjs", "--grep", test],
                    cwd=ui, env=browser_env, timeout=120,
                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                )
                require(result.returncode == 0, f"{stage} browser proof failed (exit {result.returncode})")
                try:
                    stats = json.loads(result.stdout)["stats"]
                    counts = tuple(stats[key] for key in ("expected", "skipped", "unexpected", "flaky"))
                except (ValueError, KeyError, TypeError):
                    raise RuntimeError(f"{stage} did not return browser test counts") from None
                require(counts == (1, 0, 0, 0), f"{stage} did not pass exactly one test")
            report(f"{stage}-passed")


def rehearse(work, ssh_directory, env):
    started = time.monotonic()
    backend = checkout(work, "erp4us", BACKEND)
    ui = checkout(work, "erp4us-ui", UI)
    platform_root = Path(__file__).resolve().parents[2]
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=platform_root, text=True, timeout=10)
    report("source-checkout", platform=revision.strip(), pr_head=os.environ.get("PLATFORM_OPERATOR_PR_HEAD"),
           backend=BACKEND, ui=UI,
           elapsed_seconds=round(time.monotonic() - started, 1))
    docker_root = preflight(backend, ui, env)
    env = dict(env, DOCKER_HOST="unix:///var/run/docker.sock", DOCKER_CONFIG=str(work / "docker"),
               COMPOSE_PARALLEL_LIMIT="2", NPM_CONFIG_USERCONFIG=os.devnull,
               NPM_CONFIG_GLOBALCONFIG=str(work / "npm-global.conf"), NPM_CONFIG_CACHE=str(work / "npm-cache"))
    inventory = Inventory(backend, env)
    require_empty(inventory)
    ssh_commands = prepare_ssh(ssh_directory, env)
    verify_ssh_fixture(work, env, ssh_commands)
    # Check browser tooling while the disposable host is still empty.
    prepare_browser(work, ui, env, docker_root)
    try:
        with measure_phase("qualified-identity-pull", work, docker_root):
            launcher, identity_id = stage_qualified_launcher(work, backend, env, inventory)
        with measure_phase("cold-launcher-build-and-seed", work, docker_root):
            # Keep BuildKit vertices in the private launcher stream so a
            # backend build failure can be attributed without retrying it.
            start_preview(backend, dict(env, BUILDKIT_PROGRESS="plain", COMPOSE_PROGRESS="plain"),
                          inventory, cold=False, launcher=launcher, diagnose=True)
        require_qualified_identity_running(inventory, identity_id)
        smoke_ui(work, backend, ui, env, docker_root, inventory, ssh_commands)
    finally:
        if (backend / ".erp4us-preview/compose.env").is_file():
            compose = ["docker", "compose", "-p", PROJECT, "--env-file", ".erp4us-preview/compose.env"]
            for path in FILES:
                compose.extend(("-f", path))
            quiet([*compose, "down", "--volumes"], backend,
                  dict(env, ERP4US_IDENTITY_DIR="./.erp4us-preview"), 180)


def install_chromium_dependencies(playwright, ui, env):
    deadline = time.monotonic() + 600
    for attempt in (1, 2):
        remaining = deadline - time.monotonic()
        require(remaining > 0, "Chromium system dependency setup exhausted its time budget")
        # APT output can include URLs. Inspect the terminal lines privately and
        # report only fixed labels, like the launcher diagnostics.
        with TemporaryFile() as output:
            try:
                result = subprocess.run(
                    [playwright, "install-deps", "chromium"], cwd=ui, env=dict(env, LC_ALL="C"),
                    stdout=output, stderr=subprocess.STDOUT, timeout=remaining,
                )
            except subprocess.TimeoutExpired:
                raise RuntimeError("Chromium system dependency setup timed out") from None
            if result.returncode == 0:
                return
            end = output.seek(0, os.SEEK_END)
            output.seek(max(0, end - 32 * 1024))
            tail = output.read(32 * 1024)
        fetch_failed = b"E: Failed to fetch " in tail or b"W: Failed to fetch " in tail
        outcome = "APT fetch error" if fetch_failed else "no recognized APT fetch error"
        message = f"Chromium system dependency setup failed (exit {result.returncode}; {outcome})"
        if attempt == 2 or result.returncode < 0 or not fetch_failed:
            raise RuntimeError(message)
        print(f"{message}; retrying once within the same time budget", flush=True)


def prepare_browser(work, ui, env, docker_root):
    with measure_phase("ui-npm-ci", work, docker_root):
        quiet(["npm", "ci"], ui, env, 300)
    playwright = str(ui / "node_modules/.bin/playwright")
    with measure_phase("ui-chromium-system-deps", work, docker_root):
        install_chromium_dependencies(playwright, ui, env)
    quiet([playwright, "install", "chromium"], ui, env, 300)


def smoke_ui(work, backend, ui, env, docker_root, inventory, ssh_commands):
    shutil.copyfile(backend / "ui/public/demo-oidc.json", ui / "public/demo-oidc.json")
    started = time.monotonic()
    with process(["npm", "start", "--", "--host", "127.0.0.1", "--live-reload=false", "--hmr=false"],
                 ui, env) as angular:
        quiet([*CURL, "--retry", "30", "--retry-connrefused", "--retry-delay", "2",
               "-o", os.devnull, f"{ORIGIN}/local-access"], ui, env, 90)
        containers = check_running(backend, env)
        report("ui-and-readiness", elapsed_seconds=round(time.monotonic() - started, 1),
               default_project="ready, loopback-only, and read-only reset preflight passed")
        with measure_phase("steady-state-idle-sample", work, docker_root):
            stats = container_stats(inventory, containers)
            rows = subprocess.check_output(["ps", "-eo", "pgid=,rss="], text=True, timeout=10)
            ui_rss = sum(int(rss) * 1024 for group, rss in (row.split() for row in rows.splitlines())
                         if int(group) == angular.pid)
            require(ui_rss > 0, "could not observe the Angular process group")
            report("steady-state-processes", angular_process_group_rss_bytes=ui_rss,
                   containers=stats)
        browser_through_ssh(work, backend, ui, env, docker_root, ssh_commands)


def main():
    require(os.environ.get("GITHUB_ACTIONS") == "true" and os.environ.get("RUNNER_ENVIRONMENT") == "github-hosted",
            "Run only in the dedicated GitHub-hosted operator smoke job")
    env = {key: value for key, value in clean_environment().items()
           if not key.upper().startswith(("NPM_CONFIG_", "NODE_OPTIONS"))}
    # StrictModes checks AuthorizedKeysFile and its ancestors. Keep keys under
    # the runner's home, outside the group/world-writable temporary hierarchy.
    with TemporaryDirectory(prefix="erp4us-operator-") as directory, TemporaryDirectory(
        prefix=".erp4us-operator-ssh-", dir=Path.home(),
    ) as ssh_directory:
        rehearse(Path(directory).resolve(), Path(ssh_directory).resolve(), env)


if __name__ == "__main__":
    main()
