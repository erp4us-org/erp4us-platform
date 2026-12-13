#!/usr/bin/env python3
"""Verify the disposable exact-plan grants against real JetStream."""

from contextlib import contextmanager
import json
import os
from pathlib import Path
import secrets
import signal
import subprocess
from tempfile import TemporaryDirectory
from uuid import uuid4

from material_allocation import require_unused_project
from source_checkout import checkout


HERE = Path(__file__).resolve().parent
BACKEND = "6aa1fdfe4fdb1cd5608896b4fd23eef504223178"
STREAM = "ERP4US_BUSINESS_EVENTS_V2"
DURABLE = "procurement-material-plans-v2"
CONSUMER = f"{STREAM}.{DURABLE}"
INFO = f"$JS.API.CONSUMER.INFO.{CONSUMER}"
PULL = f"$JS.API.CONSUMER.MSG.NEXT.{CONSUMER}"
PROVISIONER = "provisioner"
INVENTORY = "inventory_exact_plan_relay"
PROCUREMENT = "procurement_exact_inventory"
SECOND = 1_000_000_000


class Client:
    """Only the NATS frames needed for request/reply and explicit denials."""

    def __init__(self, process, user, password, *, headers=False):
        self.writer = process.stdin
        self.reader = process.stdout
        assert self.line().startswith(b"INFO "), "expected NATS greeting"
        credentials = json.dumps({"user": user, "pass": password, "verbose": False, "headers": headers})
        self.inbox = f"_INBOX.{user}.{uuid4().hex}"
        self.send(f"CONNECT {credentials}\r\nSUB {self.inbox} 1\r\nPING\r\n")
        assert self.line() == b"PONG", f"{user} could not open its reply inbox"

    def send(self, command):
        self.writer.write(command.encode("ascii"))
        self.writer.flush()

    def line(self):
        while True:
            line = self.reader.readline(8192).rstrip(b"\r\n")
            if line != b"PING":
                return line
            self.send("PONG\r\n")

    def request(self, subject, body, *, delivery_subject=None, headers=b""):
        if headers:
            self.send(f"HPUB {subject} {self.inbox} {len(headers)} {len(headers) + len(body)}\r\n")
        else:
            self.send(f"PUB {subject} {self.inbox} {len(body)}\r\n")
        self.writer.write(headers + body + b"\r\n")
        self.writer.flush()
        frame = self.line().split()
        expected = delivery_subject or self.inbox
        assert frame[:3] == [b"MSG", expected.encode(), b"1"], (
            f"expected JetStream reply to {subject}"
        )
        length = int(frame[-1])
        assert 0 <= length <= 8192, "reply exceeded fixture limit"
        data = self.reader.read(length)
        assert len(data) == length and self.reader.read(2) == b"\r\n", "incomplete reply"
        return frame[3].decode() if len(frame) == 5 else None, data

    def api(self, subject, payload=None):
        _, body = self.request(subject, json.dumps(payload).encode() if payload is not None else b"")
        response = json.loads(body)
        assert "error" not in response, f"JetStream rejected {subject}: {response.get('error')}"
        return response

    def denied(self, action, subject):
        if action == "publish":
            self.send(f"PUB {subject} 0\r\n\r\nPING\r\n")
        else:
            self.send(f"SUB {subject} 2\r\nPING\r\n")
        assert self.line().startswith(b"-ERR 'Permissions Violation"), (
            f"expected denial for {action} on {subject}"
        )
        assert self.line() == b"PONG", "connection did not survive permission denial"


def verify_grants(connect, restart, subject, body):
    create_stream = f"$JS.API.STREAM.CREATE.{STREAM}"
    create_consumer = f"$JS.API.CONSUMER.CREATE.{CONSUMER}.{subject}"
    policy = {
        "durable_name": DURABLE, "filter_subject": subject, "deliver_policy": "all",
        "ack_policy": "explicit", "ack_wait": 30 * SECOND, "max_ack_pending": 1,
        "max_deliver": -1, "max_waiting": 1, "max_batch": 1, "max_expires": 60 * SECOND,
    }
    with connect(PROVISIONER) as admin:
        stream = admin.api(create_stream, {
            "name": STREAM, "subjects": [subject], "storage": "file",
            "max_msgs": 10, "max_bytes": 64 * 1024, "max_age": 600 * SECOND,
        })
        assert stream["config"]["subjects"] == [subject]
        admin.api(create_consumer, {"stream_name": STREAM, "config": policy})
        admin.denied("publish", subject)
        admin.denied("publish", PULL)

    with connect(INVENTORY) as relay:
        relay.denied("publish", PULL)
        relay.denied("publish", subject.replace(".netted.v2", ".netted.v1"))
        other_tenant = "00000000-0000-4000-8000-000000000001"
        tokens = subject.split(".")
        tokens[2] = other_tenant
        relay.denied("publish", ".".join(tokens))
        relay.denied("subscribe", "_INBOX.procurement_exact_inventory.>")
        _, ack = relay.request(subject, body)
        assert json.loads(ack) == {"stream": STREAM, "seq": 1}, "missing Inventory publish ACK"

    with connect(PROCUREMENT) as buyer:
        buyer.denied("publish", subject)
        buyer.denied("publish", PULL.replace(DURABLE, "procurement-other"))
        buyer.denied("publish", "$JS.API.CONSUMER.MSG.NEXT.ERP4US_BUSINESS_EVENTS_V1.procurement-material-plans-v1")
        buyer.denied("publish", f"$JS.API.STREAM.MSG.GET.{STREAM}")
        buyer.denied("publish", create_consumer)
        buyer.denied("publish", f"$JS.ACK.{STREAM}.procurement-other.1.1.1.1.0")
        buyer.denied("subscribe", subject)
        buyer.denied("subscribe", "_INBOX.>")
        info = buyer.api(INFO)
        assert info["stream_name"] == STREAM and info["name"] == DURABLE
        assert "deliver_subject" not in info["config"], "expected pull durable"
        assert all(info["config"].get(key) == value for key, value in policy.items())
        reply, received = buyer.request(
            PULL, b'{"batch":1,"expires":5000000000}', delivery_subject=subject,
        )
        assert reply.startswith(f"$JS.ACK.{CONSUMER}.1.1.") and received == body
        # Leave the delivery unacknowledged, as on consumer interruption.
        assert buyer.api(INFO)["num_ack_pending"] == 1

    restart()
    with connect(PROCUREMENT) as buyer:
        reply, received = buyer.request(
            PULL, b'{"batch":1,"expires":40000000000}', delivery_subject=subject,
        )
        assert reply.startswith(f"$JS.ACK.{CONSUMER}.2.1.") and received == body
        buyer.request(reply, b"+ACK")
        info = buyer.api(INFO)
        assert info["ack_floor"]["stream_seq"] == 1
        assert info["num_ack_pending"] == info["num_pending"] == 0


def run_broker(subject, body):
    project = os.environ.get("COMPOSE_PROJECT_NAME") or f"erp4us-exact-plan-{uuid4().hex[:12]}"
    passwords = {user: secrets.token_hex(24) for user in (PROVISIONER, INVENTORY, PROCUREMENT)}
    with TemporaryDirectory(prefix="exact-plan-docker-") as config:
        env = dict(os.environ, COMPOSE_PROJECT_NAME=project, DOCKER_CONFIG=config,
                   EXACT_PROVISIONER_PASSWORD=passwords[PROVISIONER],
                   EXACT_INVENTORY_PASSWORD=passwords[INVENTORY],
                   EXACT_PROCUREMENT_PASSWORD=passwords[PROCUREMENT])
        require_unused_project(HERE, env)
        compose = ["docker", "compose", "--env-file", os.devnull, "-f",
                   str(HERE / "compose.exact-plan.yaml")]

        def run(*args):
            return subprocess.check_output([*compose, *args], env=env, text=True, timeout=120).strip()

        @contextmanager
        def connect(user):
            # Use a fresh broker connection over container loopback. No host
            # ports, client image, host bind mounts or forwarded credentials.
            command = [*compose, "exec", "-T", "exact-plan-nats",
                       "timeout", "-s", "KILL", "50", "nc", "127.0.0.1", "4222"]
            with subprocess.Popen(command, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as process:
                try:
                    yield Client(process, user, passwords[user])
                finally:
                    process.kill()
                    process.wait(timeout=5)

        def restart():
            run("restart", "--timeout", "5", "exact-plan-nats")
            run("up", "--no-build", "--no-recreate", "--wait", "--wait-timeout", "25")

        run("config", "--quiet")
        try:
            run("up", "--build", "--wait", "--wait-timeout", "25")
            verify_grants(connect, restart, subject, body)
        finally:
            run("down", "--volumes", "--rmi", "local")


def main():
    if not __debug__:
        raise RuntimeError("Run the grant proof with Python assertions enabled")
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    with TemporaryDirectory(prefix="exact-plan-owner-") as work:
        backend = checkout(Path(work), "erp4us", BACKEND)
        fixture = backend / "contracts/proposals/examples/exact-planned-purchasing.json"
        envelope = json.loads(fixture.read_text(encoding="utf-8"))["netted"]["envelope"]
        run_broker(envelope["messageType"], json.dumps(envelope).encode())
    print("Exact plan grants verified: publish, pull, restart/redelivery, ACK and denied access.")


if __name__ == "__main__":
    main()
