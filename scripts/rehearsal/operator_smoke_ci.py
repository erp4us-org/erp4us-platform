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
from tempfile import TemporaryDirectory
from threading import Event, Thread
import time

from material_allocation import BACKEND, UI, checkout
from operator_preflight import ORIGIN, check_running, listeners, preflight, resources
from reset_preflight import FILES, PROJECT, Inventory, clean_environment
from reset_reseed_ci import ISSUER, require, require_empty, run_launcher


SSH_PORT = 22222
SOCKS_PORT = 1080
FORWARD_IP = "127.0.0.2"
CURL = ["curl", "-fsS", "--noproxy", "*", "--max-time", "5"]
HERE = Path(__file__).resolve().parent
OPERATOR_TESTS = (
    ("ssh-sales-and-sign-out", "production user saves and confirms a priced order"),
    ("ssh-auditor-and-sign-out", "other tenant cannot read NovaMotion manufacturing data"),
)


def report(stage, **evidence):
    line = json.dumps({"stage": stage, **evidence}, sort_keys=True)
    print(line, flush=True)
    with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a") as summary:
        summary.write(f"- `{line}`\n")


def cpu_ticks():
    ticks = [int(value) for value in Path("/proc/stat").read_text().splitlines()[0].split()[1:9]]
    return sum(ticks), ticks[3] + ticks[4]  # idle and I/O wait


@contextmanager
def measure(stage, work, docker_root):
    before = resources(work, docker_root)
    minimum = before.copy()
    errors = []
    done = Event()

    def sample():
        try:
            while not done.wait(2):
                for key, value in resources(work, docker_root).items():
                    minimum[key] = min(minimum[key], value)
        except OSError as error:
            errors.append(error)

    total_before, idle_before = cpu_ticks()
    started = time.monotonic()
    sampler = Thread(target=sample)
    sampler.start()
    try:
        yield
    finally:
        done.set()
        sampler.join()
        after = resources(work, docker_root)
        total, idle = cpu_ticks()
        report(stage, elapsed_seconds=round(time.monotonic() - started, 1),
               host_cpu_busy_percent=round(100 * (1 - (idle - idle_before) / max(1, total - total_before)), 1),
               before=before, after=after,
               sampled_minimum={key: min(after[key], minimum[key]) for key in minimum if key.endswith("_bytes")})
        require(not errors, "could not sample host resources")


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
    # Keep the pinned sales and auditor assertions; adapt transport, private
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
            [*curl, "--connect-to", f"127.0.0.1:9443:{FORWARD_IP}:9443", "--cacert", cert,
             f"{ISSUER}/.well-known/openid-configuration"], cwd=work, env=env, timeout=30,
        ))
        require(discovery["issuer"] == ISSUER, "OIDC issuer through the fixed forward did not match")
        metadata = json.loads(subprocess.check_output(
            [*curl, "--connect-to", f"127.0.0.1:4200:{FORWARD_IP}:4200", f"{ORIGIN}/demo-oidc.json"],
            cwd=work, env=env, timeout=30,
        ))
        require(metadata == {"issuer": ISSUER, "clientId": "erp4us-workspace"},
                "Unexpected default browser metadata or opt-in features")
        quiet(["node", str(script), proxy, spki, ORIGIN, ISSUER], ui, env, 60)
        report("ssh-entry", fixed_tcp_forwards="UI, default browser metadata and TLS-verified OIDC discovery passed",
               browser="Keycloak login form and exact callback target via SSH SOCKS")
        for stage, test in OPERATOR_TESTS:
            with measure(stage, work, docker_root):
                # Never publish Playwright output: failures can contain browser
                # URLs, form inputs or headers from the disposable fixture.
                result = subprocess.run(
                    [str(ui / "node_modules/.bin/playwright"), "test",
                     "--config", "platform-operator-playwright.config.cjs", "--grep", test],
                    cwd=ui, env=browser_env, timeout=120,
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                )
                require(result.returncode == 0, f"{stage} browser proof failed (exit {result.returncode})")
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
    try:
        with measure("cold-launcher-build-and-seed", work, docker_root):
            run_launcher(backend, env, "start", timeout=2400)
        smoke_ui(work, backend, ui, env, docker_root, inventory, ssh_commands)
    finally:
        if (backend / ".erp4us-preview/compose.env").is_file():
            compose = ["docker", "compose", "-p", PROJECT, "--env-file", ".erp4us-preview/compose.env"]
            for path in FILES:
                compose.extend(("-f", path))
            quiet([*compose, "down"], backend, dict(env, ERP4US_IDENTITY_DIR="./.erp4us-preview"), 180)


def smoke_ui(work, backend, ui, env, docker_root, inventory, ssh_commands):
    with measure("ui-npm-ci", work, docker_root):
        quiet(["npm", "ci"], ui, env, 300)
    shutil.copyfile(backend / "ui/public/demo-oidc.json", ui / "public/demo-oidc.json")
    quiet([str(ui / "node_modules/.bin/playwright"), "install", "--with-deps", "chromium"], ui, env, 300)
    started = time.monotonic()
    with process(["npm", "start", "--", "--host", "127.0.0.1", "--live-reload=false", "--hmr=false"],
                 ui, env) as angular:
        quiet([*CURL, "--retry", "30", "--retry-connrefused", "--retry-delay", "2",
               "-o", os.devnull, f"{ORIGIN}/local-access"], ui, env, 90)
        containers = check_running(backend, env)
        report("ui-and-readiness", elapsed_seconds=round(time.monotonic() - started, 1),
               default_project="ready, loopback-only, and read-only reset preflight passed")
        with measure("steady-state-idle-sample", work, docker_root):
            stats = inventory.docker("stats", "--no-stream", "--format",
                                     "{{.Name}}\t{{.CPUPerc}}\t{{.MemUsage}}", *containers)
            rows = subprocess.check_output(["ps", "-eo", "pgid=,rss="], text=True, timeout=10)
            ui_rss = sum(int(rss) * 1024 for group, rss in (row.split() for row in rows.splitlines())
                         if int(group) == angular.pid)
            require(ui_rss > 0, "could not observe the Angular process group")
            report("steady-state-processes", angular_process_group_rss_bytes=ui_rss,
                   containers=[row.split("\t") for row in sorted(stats.splitlines())])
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
