#!/usr/bin/env python3
"""Start the local model gateway and object storage from the opt-in overlays and check them.

Needs a disposable local Docker daemon. Builds no Backend image: it checks that
Registry's TLS path through the bridge reaches LiteLLM and the synthetic mock, and
that Garage initialisation leaves both buckets writable. Pass --check-config to
validate the Compose model only.
"""

import argparse
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

PLATFORM = Path(__file__).resolve().parents[2]
FILES = ["compose.yaml", "compose.assistant.yaml", "compose.documents.yaml"]
PROBE = r"""
import http.client, json, socket, ssl, time
ca = %r
context = ssl.create_default_context(cadata=ca)
def connect():
    for _ in range(60):  # the bridge starts listening shortly after the container
        try:
            return socket.create_connection(("127.0.0.1", 4000), 10)
        except ConnectionRefusedError:
            time.sleep(0.5)
    raise SystemExit("The Registry bridge did not listen")
def call(path, body=None, key=None):
    raw = connect()
    connection = http.client.HTTPSConnection("model-gateway.erp4us.internal", 4000, context=context, timeout=30)
    connection.sock = context.wrap_socket(raw, server_hostname="model-gateway.erp4us.internal")
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = "Bearer " + key
    connection.request("POST", path, json.dumps(body), headers)
    response = connection.getresponse()
    return response.status, response.read()
question = {"question": "Which parts mention Servo motor?", "tool_results": []}
body = {"model": "erp-assistant", "max_completion_tokens": 512, "stream": False,
        "response_format": {"type": "json_object"},
        "messages": [{"role": "system", "content": "Tools:\n- article_search"},
                     {"role": "user", "content": json.dumps(question)}]}
status, _ = call("/v1/chat/completions", body)
assert status == 401, status
status, data = call("/v1/chat/completions", body, %r)
assert status == 200, status
data = json.loads(data)
decision = json.loads(data["choices"][0]["message"]["content"])
assert decision == {"action": "call_tool", "tool": "article_search", "arguments": {"query": "motor"}}, decision
assert data["usage"]["prompt_tokens"] > 0 and data["usage"]["completion_tokens"] > 0
print("Registry bridge reached the TLS gateway and the synthetic assistant model")
"""


def check_model(compose, env, cwd):
    model = json.loads(subprocess.check_output([*compose, "config", "--format", "json"],
                                               cwd=cwd, env=env, timeout=60))
    services, networks = model["services"], model["networks"]
    published = sorted((name, port.get("host_ip")) for name, service in services.items()
                       for port in service.get("ports", []))
    private = {"model-gateway": {"model"}, "model-mock": {"model"},
               "object-storage": {"objects"}, "object-storage-init": {"objects"}}
    if (published != [("documents", "127.0.0.1"), ("master-data", "127.0.0.1"), ("registry-peer", "127.0.0.1")]
            or not networks["model"].get("internal") or not networks["objects"].get("internal")
            or any(set(services[name]["networks"]) != nets for name, nets in private.items())
            or services["registry"].get("network_mode") != "service:registry-peer"
            or any(services[name].get("cap_drop") != ["ALL"] for name in
                   ("registry", "registry-peer", "documents", "object-storage", "model-gateway", "model-mock"))
            or any("@sha256:" not in services[name]["image"] for name in
                   ("model-gateway", "model-mock", "object-storage", "object-storage-init"))):
        raise SystemExit("Local services must stay private, hardened and digest pinned")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check-config", action="store_true")
    args = parser.parse_args()
    with TemporaryDirectory(prefix="erp4us-local-services-") as directory:
        work = Path(directory)
        for name in FILES:
            shutil.copyfile(PLATFORM / name, work / name)
        shutil.copyfile(PLATFORM / "tests/quality/compose.env", work / ".env")
        env = {key: value for key, value in os.environ.items() if not key.startswith("COMPOSE_")}
        env["COMPOSE_PROJECT_NAME"] = os.environ.get(
            "COMPOSE_PROJECT_NAME", f"erp4us-local-services-{secrets.token_hex(4)}")
        subprocess.run(["sh", str(PLATFORM / "scripts/init-local-services.sh")], cwd=work, env=env,
                       check=True, timeout=60)
        compose = ["docker", "compose", "--project-directory", str(work)]
        for name in FILES:
            compose += ["-f", str(work / name)]
        check_model(compose, env, work)
        if args.check_config:
            print("Local services Compose model is private, hardened and digest pinned")
            return

        def run(*command, **kwargs):
            return subprocess.run([*compose, *command], cwd=work, env=env, check=True, **kwargs)

        try:
            run("up", "-d", "--wait", "--wait-timeout", "180", "model-gateway", timeout=900)
            run("up", "-d", "--no-deps", "registry-peer", timeout=300)
            key = (work / ".dev-local/model-gateway.key").read_text().strip()
            probe = PROBE % ((work / ".dev-local/ca.pem").read_text(), key)
            run("exec", "-T", "registry-peer", "python", "-", input=probe.encode(), timeout=60)
            run("run", "--rm", "object-storage-init", timeout=300)
            # A second run must succeed against the existing layout, keys and buckets.
            run("run", "--rm", "--no-deps", "object-storage-init", timeout=120)
        except subprocess.CalledProcessError:
            subprocess.run([*compose, "logs", "--no-color", "--tail", "40"], cwd=work, env=env, timeout=60)
            raise
        finally:
            subprocess.run([*compose, "down", "--volumes", "--remove-orphans"], cwd=work, env=env, timeout=300)


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as error:
        sys.exit(f"Local services check failed: {error.cmd[-1] if error.cmd else ''}")
