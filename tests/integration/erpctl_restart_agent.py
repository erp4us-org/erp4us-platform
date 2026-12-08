#!/usr/bin/env python3
"""Rehearse the host protocol against an isolated, synthetic Compose project."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import copy
import fcntl
import json
import os
from pathlib import Path
import socket
import subprocess
import tempfile
import time
from uuid import uuid4


FIXTURE = Path(__file__).with_name("compose.restart-agent.yaml").resolve()


def run(*args, **kwargs):
    return subprocess.run(args, check=True, text=True, timeout=90, **kwargs)


def exchange(path, request):
    with socket.socket(socket.AF_UNIX) as client:
        client.settimeout(45)
        client.connect(str(path))
        client.sendall(json.dumps(request).encode())
        client.shutdown(socket.SHUT_WR)
        with client.makefile("rb") as response:
            data = response.read(1025)
        assert len(data) <= 1024, "unbounded response"
        return json.loads(data) if data else None


def eventually(check):
    deadline = time.monotonic() + 10
    while not check():
        assert time.monotonic() < deadline, "fixture did not reach expected state"
        time.sleep(0.1)


def rehearse(erpctl, directory, project, docker_socket):
    root = directory / "demo"
    endpoint = directory / "agent.sock"
    config = root / "restart-agent.json"
    cli = (erpctl, "--root", root, "--output", "json")
    serve = (*cli, "restart-agent", "serve", "--socket", endpoint)
    compose = ("docker", "compose", "--env-file", "/dev/null", "-f", FIXTURE)
    deployment = json.loads(run(*cli, "init", "--profile", "demo", capture_output=True).stdout)
    target = {"deployment_id": deployment["deployment_id"], "service_id": "manufacturing"}
    snapshot = {"operation": "snapshot", "target": target}
    actor = str(uuid4())

    def configure(uid=os.getuid(), engine=docker_socket):
        config.touch(mode=0o600, exist_ok=True)
        config.write_text(json.dumps({
            "project": project,
            "working_directory": str(FIXTURE.parent),
            "docker_socket": str(engine),
            "actor_id": actor,
            "diagnostics_uid": uid,
        }))

    @contextmanager
    def agent():
        with subprocess.Popen(serve) as server:
            try:
                eventually(lambda: endpoint.is_socket() or server.poll() is not None)
                assert server.poll() is None, "restart agent failed at startup"
                yield server
            finally:
                server.kill()
                server.wait(timeout=5)
                endpoint.unlink(missing_ok=True)

    def ask(request):
        return exchange(endpoint, request)

    def confirm():
        current = ask(snapshot)
        assert set(current) == {"revision", "state"}, current
        return {
            "operation": "execute",
            "dispatch": {
                "actor_id": actor,
                "confirm_restart": True,
                "preview": {
                    "preview_id": str(uuid4()),
                    "target": target,
                    "snapshot": current,
                    "expires_at_unix_ms": time.time_ns() // 1_000_000 + 60_000,
                },
            },
        }

    def outcome(request, expected):
        result = ask(request)
        state = {
            "restart_verified": "restarted",
            "recovery_required": "recovery_required",
        }.get(expected, "not_started")
        assert result == {"state": state, "reason": expected}, result

    def container(service):
        container_id = run(*compose, "ps", "-aq", service, capture_output=True).stdout.strip()
        return run(
            "docker", "container", "inspect", "--format", "{{.Id}} {{.State.StartedAt}}",
            container_id, capture_output=True,
        ).stdout.split()

    def manufacture(*command, **kwargs):
        return run(*compose, "exec", "-T", "manufacturing", *command, **kwargs)

    # Missing registration, unavailable daemon and wrong kernel-authenticated peer.
    missing = subprocess.run(serve, capture_output=True, timeout=5)
    assert missing.returncode and not endpoint.exists()
    configure(engine=directory / "absent.sock")
    with agent():
        outcome(snapshot, "host_unavailable")
    configure(uid=os.getuid() + 1)
    with agent():
        try:
            assert ask(snapshot) is None
        except (BrokenPipeError, ConnectionResetError):
            # The wrong peer can be disconnected before its request is written.
            pass

    configure()
    inventory = ("docker", "container", "ls", "-aq", "--filter",
                 f"label=com.docker.compose.project={project}")
    assert not run(*inventory, capture_output=True).stdout.strip(), "fixture project is in use"
    for kind in ("network", "volume"):
        assert not run("docker", kind, "ls", "-q", "--filter",
                       f"label=com.docker.compose.project={project}", capture_output=True).stdout.strip()
    try:
        run(*compose, "up", "--detach", "--no-build", "--wait", "--wait-timeout", "30")
        manufacture("python", "-c", "from pathlib import Path; Path('/data/proof').write_text('kept')")
        unrelated = container("unrelated")
        before = container("manufacturing")
        with agent():
            request = confirm()
            denied = copy.deepcopy(request)
            denied["dispatch"]["actor_id"] = str(uuid4())
            outcome(denied, "target_denied")
            outcome({**snapshot, "target": {**target, "deployment_id": str(uuid4())}}, "target_denied")
            outcome({**snapshot, "target": {**target, "service_id": "unrelated"}}, "invalid_request")
            outcome({"operation": "snapshot", "target": target, "command": "stop"}, "invalid_request")
            denied["dispatch"]["actor_id"] = actor
            denied["dispatch"]["confirm_restart"] = False
            outcome(denied, "confirmation_required")
            with (root / "operation.lock").open("r+") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                outcome(request, "host_unavailable")
            assert container("manufacturing") == before

            # Two confirmations racing for one ID produce one actual restart.
            with ThreadPoolExecutor(max_workers=2) as pool:
                replies = [pool.submit(outcome, request, "restart_verified") for _ in range(2)]
                for reply in replies:
                    reply.result()
            restarted = container("manufacturing")
            assert restarted[0] == before[0] and restarted[1] > before[1]
            assert manufacture("cat", "/data/boots", capture_output=True).stdout == "2"
            assert container("unrelated") == unrelated
            assert manufacture("cat", "/data/proof", capture_output=True).stdout == "kept"

        with agent():
            outcome(request, "restart_verified")
            assert container("manufacturing") == restarted
            altered = copy.deepcopy(request)
            altered["dispatch"]["preview"]["snapshot"]["revision"] = str(uuid4())
            outcome(altered, "preview_gone")
            expired = confirm()
            expired["dispatch"]["preview"]["expires_at_unix_ms"] = 1
            outcome(expired, "preview_gone")

            stale = confirm()
            run(*compose, "restart", "--timeout", "1", "manufacturing")
            outcome(stale, "state_changed")
            run(*compose, "up", "--detach", "--wait", "--wait-timeout", "30")

            # The next boot is unhealthy, while the confirmed snapshot is still healthy.
            manufacture("touch", "/data/fail-next-start")
            failed = confirm()
            outcome(failed, "recovery_required")
            outcome(snapshot, "recovery_required")
            failed_incarnation = container("manufacturing")

        recovery = (*cli, "restart-agent", "recover", "--operation-id",
                    failed["dispatch"]["preview"]["preview_id"])
        rejected = subprocess.run(recovery, capture_output=True, timeout=10)
        assert rejected.returncode, "unhealthy container was reconciled"
        with agent() as server:
            outcome(failed, "recovery_required")
            assert container("manufacturing") == failed_incarnation
            manufacture("rm", "/data/fail-next-start")
            with (root / "operation.lock").open("r+") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                run(*compose, "restart", "--timeout", "1", "manufacturing")
                run(*compose, "up", "--detach", "--wait", "--wait-timeout", "30")
            run(*recovery)
            outcome(failed, "recovery_required")

            run(*compose, "stop", "manufacturing")
            stopped = confirm()
            assert stopped["dispatch"]["preview"]["snapshot"]["state"] == "exited"
            outcome(stopped, "restart_verified")
            assert container("manufacturing")[0] == before[0]
            assert container("unrelated") == unrelated
            assert manufacture("cat", "/data/proof", capture_output=True).stdout == "kept"

            # Interrupt the agent after dispatch and before health verification.
            manufacture("touch", "/data/fail-next-start")
            interrupted = confirm()
            before_interrupt = container("manufacturing")
            with ThreadPoolExecutor(max_workers=1) as pool:
                pending = pool.submit(ask, interrupted)
                eventually(lambda: container("manufacturing")[1] != before_interrupt[1])
                server.kill()
                assert pending.result() is None

        with agent():
            after_interrupt = container("manufacturing")
            outcome(interrupted, "recovery_required")
            outcome(snapshot, "recovery_required")
            assert container("manufacturing") == after_interrupt
            assert container("unrelated") == unrelated
    finally:
        run(*compose, "down", "--volumes")
    assert not run(*inventory, capture_output=True).stdout.strip()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--erpctl", type=Path, required=True)
    args = parser.parse_args()
    project = os.environ["COMPOSE_PROJECT_NAME"]
    host = os.environ.get("DOCKER_HOST", "unix:///var/run/docker.sock")
    docker_socket = Path(host.removeprefix("unix://"))
    assert os.getuid() != 0 and host.startswith("unix://") and docker_socket.is_socket()
    with tempfile.TemporaryDirectory(prefix="restart-agent-") as directory:
        rehearse(args.erpctl.resolve(), Path(directory).resolve(), project, docker_socket)
    print("Authenticated manufacturing restart, denials, replay and recovery verified")


if __name__ == "__main__":
    main()
