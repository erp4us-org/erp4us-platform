#!/usr/bin/env python3
"""Run Master Data, Registry and Documents from a Backend checkout with the local overlays.

Usage: local_stack.py BACKEND_DIR. Needs a disposable local Docker daemon. Copies
Platform's Compose files into the checkout, generates local credentials with the
Backend and Platform init scripts, builds the three owner images and proves, with
synthetic OIDC tokens from the Backend identity fixture:
  1. an assistant question through Registry is answered via LiteLLM and the mock,
  2. a document uploaded to Documents is stored in Garage and downloads unchanged,
  3. an Article image uploaded to Master Data is stored in Garage and reads back.
"""

import argparse
from hashlib import sha256
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
from time import monotonic, sleep
from urllib.parse import urlencode
from uuid import uuid4

PLATFORM = Path(__file__).resolve().parents[2]
FILES = ["compose.yaml", "compose.assistant.yaml", "compose.documents.yaml"]
PORTS = {"master-data": 8080, "registry": 8095, "documents": 8100}
# Counts objects per bucket with the Garage admin API from inside the private network.
COUNT = """
import json, urllib.request
token = open("/run/erp4us/garage-admin-token").read().strip()
counts = {}
for bucket in ("documents", "article-images"):
    request = urllib.request.Request(f"http://object-storage:3903/v1/bucket?globalAlias={bucket}",
                                     headers={"Authorization": "Bearer " + token})
    counts[bucket] = json.load(urllib.request.urlopen(request, timeout=10))["objects"]
print(json.dumps(counts))
"""


def png(width=4, height=3):
    import struct
    import zlib

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    rows = b"".join(b"\x00" + bytes([40] * width) for _ in range(height))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


def pdf(label):
    body = f"%PDF-1.4\n1 0 obj\n<< /Type /Catalog /Title ({label}) >>\nendobj\n".encode()
    return body + (f"xref\n0 1\n0000000000 65535 f \ntrailer\n<< /Size 1 >>\n"
                   f"startxref\n{len(body)}\n%%EOF\n").encode()


class Client:
    def __init__(self, identity, scope):
        self.identity, self.scope = identity, scope

    def __call__(self, service, method, path, body=None, *, subject, content_type=None):
        headers = {"Accept": "application/json",
                   "Authorization": "Bearer " + self.identity.token(subject=subject),
                   "X-Erp4us-Tenant": self.scope[0], "X-Erp4us-Organization": self.scope[1]}
        if isinstance(body, (dict, list)):
            body, content_type = json.dumps(body).encode(), "application/json"
        if content_type:
            headers["Content-Type"] = content_type
        connection = HTTPConnection("127.0.0.1", PORTS[service], timeout=60)
        try:
            connection.request(method, path, body, headers)
            response = connection.getresponse()
            data = response.read()
            parsed = json.loads(data) if data and "json" in response.getheader("Content-Type", "") else data
            return response.status, parsed
        finally:
            connection.close()

    def ok(self, expected, *args, **kwargs):
        status, body = self(*args, **kwargs)
        if status != expected:
            raise RuntimeError(f"{args[0]} {args[1]} {args[2].split('?')[0]}: HTTP {status} {body!r:.300}")
        return body


def wait_http(port, path, accept, seconds=300):
    deadline = monotonic() + seconds
    while True:
        try:
            connection = HTTPConnection("127.0.0.1", port, timeout=5)
            connection.request("GET", path)
            if connection.getresponse().status in accept:
                return
        except OSError:
            pass
        finally:
            connection.close()
        if monotonic() > deadline:
            raise RuntimeError(f"Nothing answered on 127.0.0.1:{port}{path}")
        sleep(2)


def prove(backend, compose, env):
    sys.path.insert(0, str(backend / "tests/integration"))
    os.chdir(backend)  # The identity fixture reads its signing key from ./.dev-auth.
    import identity_fixture as identity

    call = Client(identity, (identity.TENANT, identity.ORGANIZATION))
    counts = lambda: json.loads(subprocess.check_output(
        [*compose, "run", "--rm", "--no-deps", "-T", "--entrypoint", "python", "object-storage-init",
         "-c", COUNT], cwd=backend, env=env, timeout=120))
    before = counts()

    article = call.ok(201, "master-data", "POST", "/v1/articles:register",
                      {"sku": "NM-MOTOR", "name": "Servo motor"}, subject="synthetic-article-steward")

    # (a) Registry assistant: one question, answered by the mock behind TLS LiteLLM.
    answer = call.ok(200, "registry", "POST", "/v1/workspace/goals",
                     {"text": "Which parts mention Servo motor?", "mode": "assistant_v1", "allow_model": True},
                     subject="synthetic-writer")
    if (answer.get("kind") != "assistant_answer" or answer.get("grounding") != "verified"
            or "NM-MOTOR" not in answer.get("answer", "") or answer["steps"][0]["tool"] != "article_search"
            or answer["usage"]["model_calls"] != 2):
        raise RuntimeError(f"Unexpected assistant result: {json.dumps(answer)[:600]}")
    print(f"(a) Assistant answered via Registry -> LiteLLM -> mock: {answer['answer']!r}, "
          f"charged {answer['usage']['charged_micro_eur']} micro-EUR to the ledger", flush=True)

    # (b) Documents: stage, upload, finalize, then redeem a download grant.
    data = pdf("Servo motor datasheet")
    staged = call.ok(201, "documents", "POST", "/v1/documents/uploads", {
        "command_id": uuid4().hex, "file_name": "datasheet.pdf", "media_type": "application/pdf",
        "size_bytes": len(data), "sha256": sha256(data).hexdigest(),
        "document": {"title": "Servo motor datasheet", "references": [{"kind": "article", "id": article["id"]}]},
    }, subject="synthetic-doc-author")
    upload = f"/v1/documents/uploads/{staged['upload_id']}"
    call.ok(200, "documents", "PUT", upload + "/content", data, subject="synthetic-doc-author",
            content_type="application/pdf")
    finalized = call.ok(201, "documents", "POST", upload + "/finalize", subject="synthetic-doc-author")
    document_id = finalized["document"]["document_id"]
    grant = call.ok(201, "documents", "POST", f"/v1/documents/{document_id}/versions/1/download-grants",
                    subject="synthetic-doc-author")
    downloaded = call.ok(200, "documents", "POST", grant["redeem_path"], {"grant": grant["grant"]},
                         subject="synthetic-doc-author")
    if downloaded != data:
        raise RuntimeError("The downloaded document differs from the upload")

    # (c) Master Data Article image: upload and read back through the owner.
    path = f"/v1/articles/{article['id']}/images"
    listing = call.ok(200, "master-data", "GET", path, subject="synthetic-article-steward")
    if listing["storage"]["configured"] is not True:
        raise RuntimeError("Master Data reports no image storage")
    image = png()
    query = urlencode({"alt_text": "Front view", "expected_images_revision": listing["images_revision"]})
    created = call.ok(201, "master-data", "POST", f"{path}?{query}", image, subject="synthetic-article-steward",
                      content_type="image/png")
    content = call.ok(200, "master-data", "GET", f"{path}/{created['created_image_id']}/content",
                      subject="synthetic-article-steward")
    if content != image:
        raise RuntimeError("The Article image read back differs from the upload")

    after = counts()
    if after["documents"] <= before["documents"] or after["article-images"] < before["article-images"] + 2:
        raise RuntimeError(f"Objects did not land in Garage: {before} -> {after}")
    print(f"(b) Document {len(data)} bytes uploaded and downloaded unchanged; "
          f"(c) Article image stored with its thumbnail. Garage objects: {before} -> {after}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("backend", type=Path)
    backend = parser.parse_args().backend.resolve()
    for name in FILES:
        shutil.copyfile(PLATFORM / name, backend / name)
    env = {key: value for key, value in os.environ.items() if not key.startswith("COMPOSE_")}
    env["COMPOSE_PROJECT_NAME"] = os.environ.get("COMPOSE_PROJECT_NAME", f"erp4us-local-{secrets.token_hex(4)}")
    for command in (["sh", "scripts/init-dev.sh"], [sys.executable, "tests/integration/identity_fixture.py"],
                    ["sh", str(PLATFORM / "scripts/init-local-services.sh")]):
        subprocess.run(command, cwd=backend, env=env, check=True, timeout=120)
    compose = ["docker", "compose", "--project-directory", str(backend)]
    for name in FILES:
        compose += ["-f", str(backend / name)]

    def run(*args, timeout=600):
        subprocess.run([*compose, *args], cwd=backend, env=env, check=True, timeout=timeout)

    started = monotonic()
    try:
        run("build", "master-data", "registry", "documents", timeout=3600)
        print(f"Built owner images in {monotonic() - started:.0f} s", flush=True)
        run("up", "-d")
        wait_http(PORTS["master-data"], "/health/live", (200, 204))
        wait_http(PORTS["registry"], "/health/live", (200, 204))
        wait_http(PORTS["documents"], "/health/ready", (200, 204))
        prove(backend, compose, env)
    except (KeyError, RuntimeError, subprocess.CalledProcessError, subprocess.TimeoutExpired):
        subprocess.run([*compose, "ps", "-a"], cwd=backend, env=env, timeout=60)
        subprocess.run([*compose, "logs", "--no-color", "--tail", "60"], cwd=backend, env=env, timeout=120)
        raise
    finally:
        subprocess.run([*compose, "down", "--volumes", "--remove-orphans"], cwd=backend, env=env, timeout=300)
    print(f"Local stack proven in {monotonic() - started:.0f} s", flush=True)


if __name__ == "__main__":
    main()
