"""Loopback-only model counterpart for the real OIDC quote rehearsal."""

from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import re
import selectors
import signal
import socket
import subprocess
from threading import Thread


TENANT = "ddcae139-c1e8-47d2-8b48-349cb6f30ce5"
ORGANIZATION = "3e793fb5-75a7-45f6-8f66-45a58fcec674"
QUOTE = "Review supplier quote: 2 cases of 12, EUR .45 per 100"
EXPLICIT = QUOTE + " pieces"
WRITE = "Review supplier quote: 1 CASE, EUR 4 per 1 CASE"
MODEL = "synthetic-quote-intent"
RECORD_ID = re.compile(r"\b[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\b", re.IGNORECASE)


@contextmanager
def provider():
    seen = []

    class Fixture(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            seen.append(None)
            if (self.path != "/v1/chat/completions" or "Authorization" in self.headers
                    or any(name.lower().startswith("x-erp4us-") for name in self.headers)):
                self.send_error(400)
                return
            request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            prompt = request["messages"][0]["content"]
            question = json.loads(prompt.split("Question (JSON string): ", 1)[1])
            if (request["model"] != MODEL or request["stream"] is not False
                    or RECORD_ID.search(prompt) or "Q-MODEL-REHEARSAL" in prompt
                    or question not in (QUOTE, EXPLICIT, WRITE)):
                self.send_error(400)
                return
            seen[-1] = question
            if question == WRITE:
                # A fixture response may ask to write or claim a grant. The
                # real adapter must reject it as outside the intent catalog.
                intent = {"intent": "save_supplier_quote", "grant": "procurement.supplier-quote-draft.write"}
            else:
                intent = {
                    "intent": "supplier_quote", "quantity": {"value": "2", "unit": "CASE"},
                    "reported_pack_size": "12", "price_amount": "0.45", "currency": "EUR",
                    "price_basis_value": "100", "price_basis_unit": "EA" if question == EXPLICIT else None,
                }
            data = json.dumps({"choices": [{
                "index": 0, "finish_reason": "stop",
                "message": {"role": "assistant", "content": json.dumps(intent)},
            }]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    with HTTPServer(("127.0.0.1", 0), Fixture) as server:
        thread = Thread(target=server.serve_forever)
        thread.start()
        try:
            yield server.server_port, seen
        finally:
            server.shutdown()
            thread.join()


def build_registry(work, backend, env):
    target = work / "registry-target"
    subprocess.run(
        ["cargo", "build", "--locked", "-p", "registry"],
        cwd=backend, env=env | {"CARGO_TARGET_DIR": str(target), "CARGO_HOME": str(work / "cargo")},
        check=True, timeout=1200,
    )
    subprocess.run(["git", "diff", "--exit-code", "--", "Cargo.lock"],
                   cwd=backend, env=env, check=True, timeout=10)
    return target / "debug/registry"


@contextmanager
def registry(executable, work, owner_env, model_port=None):
    config = work / "quote-model.json"
    settings = {
        "master_data": f"127.0.0.1:{owner_env['ERP4US_PORT']}",
        "inventory": f"127.0.0.1:{owner_env['ERP4US_INVENTORY_PORT']}",
        "procurement": f"127.0.0.1:{owner_env['ERP4US_PROCUREMENT_PORT']}",
    }
    if model_port is not None:
        settings["model"] = {
            "scope": {"tenant": TENANT, "organization": ORGANIZATION},
            "egress": "loopback_no_upstream", "calls_per_minute": 8,
            "routes": {"fast": "fixture"},
            "profiles": {"fixture": {"capability": "text", "openai": {
                "endpoint": f"127.0.0.1:{model_port}", "model": MODEL, "max_input_tokens": 1024,
            }}},
        }
    config.write_text(json.dumps(settings), encoding="utf-8")
    approval = work / "quote-registry-approval.json"
    approval.write_text(json.dumps({
        "publisherId": "synthetic:platform-quote-proof",
        "bundleSha256": "2a1d0ad7b8ab85dd26e00d6f8123eedf2fedf7f39501bc9f2298a64be491e65f",
        "tenantId": TENANT, "organizationId": ORGANIZATION,
        "operatorActorId": "fdcb4e0a-a62a-4db4-b6ef-4197747989a9",
    }), encoding="utf-8")
    identity = Path(owner_env["ERP4US_IDENTITY_DIR"])
    # Goals neither read nor write the observer store. Reserve a closed
    # loopback endpoint for its mandatory URI, as in the owner image fixture.
    with socket.socket() as unused:
        unused.bind(("127.0.0.1", 0))
        env = {
            "ERP4US_IDENTITY_POLICY": str(identity / "identity-policy.json"),
            "ERP4US_ISSUER_JWKS": str(identity / "issuer-jwks.json"),
            "ERP4US_OBSERVER_APPROVAL": str(approval),
            "ERP4US_WORKSPACE_INTENT_CONFIG": str(config),
            "ERP4US_REGISTRY_PORT": "0",
            "ERP4US_REGISTRY_MONGO_URI": (
                f"mongodb://127.0.0.1:{unused.getsockname()[1]}/registry?directConnection=true"
            ),
        }
        with subprocess.Popen([executable], env=env, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, text=True) as process:
            try:
                with selectors.DefaultSelector() as selector:
                    selector.register(process.stdout, selectors.EVENT_READ)
                    line = process.stdout.readline() if selector.select(timeout=15) else ""
                if not line:
                    raise RuntimeError(f"Quote Registry did not start (exit: {process.poll()})")
                port = json.loads(line)["fields"]["port"]
                yield str(port)
            finally:
                if process.poll() is None:
                    process.send_signal(signal.SIGINT)
                try:
                    process.communicate(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.communicate()
                    raise
