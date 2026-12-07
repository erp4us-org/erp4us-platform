"""Extend the pinned owner fixture with Platform profile and routing checks."""

from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import socket
import ssl
import subprocess
import sys
from threading import Thread

import registry_image as owner_fixture


TLS_NAME = "fixture-model.invalid"


def prepare_tls(work):
    driver = work / "driver"
    extensions = work / "tls.ext"
    extensions.write_text(f"subjectAltName=DNS:{TLS_NAME}\nextendedKeyUsage=serverAuth\n")
    commands = [
        ["req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
         "-subj", "/CN=Disposable model fixture CA", "-keyout", "ca.key", "-out", "ca.pem",
         "-addext", "basicConstraints=critical,CA:TRUE", "-addext", "keyUsage=critical,keyCertSign"],
        ["req", "-new", "-newkey", "rsa:2048", "-nodes", "-subj", f"/CN={TLS_NAME}",
         "-keyout", str(driver / "tls.key"), "-out", "tls.csr"],
        ["x509", "-req", "-in", "tls.csr", "-CA", "ca.pem", "-CAkey", "ca.key", "-CAcreateserial",
         "-days", "1", "-extfile", str(extensions), "-out", str(driver / "tls.pem")],
        ["x509", "-in", "ca.pem", "-outform", "DER", "-out", "registry/model-ca.der"],
    ]
    for args in commands:
        subprocess.run(["openssl", *args], cwd=work, check=True, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL)
    (work / "registry" / "model-ca.der").chmod(0o444)


def prepare(work, renderer, source_build):
    owner_fixture.prepare(work)
    config = work / "registry"
    off = json.loads((config / "deterministic.json").read_text())
    model = json.loads((config / "model.json").read_text())["model"]
    generation = model["profiles"]["fixture"]["openai"].copy()
    generation["model_id"] = generation.pop("model")
    embedding = {"model_id": "synthetic-embedding", "dimensions": 3, "index_version": "fixture-v1"}
    profiles = {
        "off": dict(off, mode="off", model=None, embedding=None, index=None),
        "on": dict(off, mode="on", embedding=embedding, index=embedding, model={
            "scope": model["scope"], "calls_per_minute": model["calls_per_minute"],
            "generation": generation,
        }),
    }
    if source_build:
        prepare_tls(work)
        for mode, hostname in (("https", TLS_NAME), ("https-wrong-name", "wrong-model.invalid")):
            endpoint = {"origin": f"https://{hostname}:{owner_fixture.PROVIDER}",
                        "connect_ip": "127.0.0.1", "ca_file": "/fixture/model-ca.der"}
            profiles[mode] = dict(off, mode="trusted-https", embedding=None, index=None, model={
                "scope": model["scope"], "calls_per_minute": 4,
                "generation": generation | {"endpoint": endpoint},
            })
    for mode, profile in profiles.items():
        source = work / f"{mode}.json"
        source.write_text(json.dumps(profile))
        output = config / f"platform-{mode}.json"
        subprocess.run([sys.executable, "-B", renderer, "--profile", source, "--output", output],
                       check=True)
        output.chmod(0o444)  # Synthetic inputs only; for operator files use the service UID.


def check_boundary():
    f = owner_fixture
    with f.counterpart(f.OWNER, "GET", f.owner) as owner_calls, \
            f.counterpart(f.PROVIDER, "POST", f.provider) as model_calls:
        assert f.goal("Order twenty pieces of SKU NM-1000")["kind"] == "clarification"
        f.goal(f.PARAPHRASE, status=403, tenant=f.identity.OTHER_TENANT)
        f.goal(f.PARAPHRASE, status=403, organization=f.identity.OTHER_ORGANIZATION)
        f.goal(f.PARAPHRASE, status=403, role="platform")
        # A separate write method and an adjacent route are not published by this pilot.
        f.request(f.GOAL, 405, method="PUT")
        f.request(f.GOAL + "/write", 404, method="POST")
        assert owner_calls == model_calls == []
        assert f.goal(f.PARAPHRASE) == f.answer("model")
        assert owner_calls == [("GET", f.ARTICLE)]
        assert model_calls == [("POST", "/v1/chat/completions")]
        health = f.request(f.HEALTH, 200, role="platform")
        assert health == {"fast": "configured", "last_observation": "responded",
                          "configuration_error": None}

    def proposed_write(request):
        response = f.provider(request)
        response["choices"][0]["message"]["content"] = '{"intent":"order","sku":"NM-1000"}'
        return response

    with f.counterpart(f.OWNER, "GET", f.owner) as owner_calls, \
            f.counterpart(f.PROVIDER, "POST", proposed_write) as model_calls:
        f.clarify("model_invalid")
        assert model_calls == [("POST", "/v1/chat/completions")]
        assert owner_calls == []


def check_timeout():
    f = owner_fixture
    # Accept a connection at the TCP boundary but never send a model response.
    # The fixture driver's own 10 s deadline bounds a missing Registry timeout.
    with socket.socket() as stalled:
        stalled.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        stalled.bind(("127.0.0.1", f.PROVIDER))
        stalled.listen(1)
        stalled.settimeout(1)
        f.clarify("model_timed_out")
        connection, _ = stalled.accept()
        connection.close()
    health = f.request(f.HEALTH, 200, role="platform")
    assert health["last_observation"] == "timed_out"
    with f.counterpart(f.OWNER, "GET", f.owner) as owner_calls:
        assert f.goal() == f.answer("deterministic")
        assert owner_calls == [("GET", f.ARTICLE)]


@contextmanager
def tls_provider():
    f = owner_fixture
    requests = []

    class Fixture(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            requests.append(self.path)
            assert self.headers["Host"] == f"{TLS_NAME}:{f.PROVIDER}"
            assert not any(key.lower().startswith("x-erp4us-") for key in self.headers)
            body = f.provider(self)
            if len(requests) == 2:
                self.send_response(307)
                self.send_header("Location", "/must-not-follow")
                self.end_headers()
                return
            if len(requests) == 1:
                body["usage"] = {"prompt_tokens": 500, "completion_tokens": 20}
            data = json.dumps(body).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain("/test/tls.pem", "/test/tls.key")
    with HTTPServer(("127.0.0.1", f.PROVIDER), Fixture) as server:
        server.socket = context.wrap_socket(server.socket, server_side=True)
        thread = Thread(target=server.serve_forever)
        thread.start()
        try:
            yield requests
        finally:
            server.shutdown()
            thread.join()


def check_tls(mode):
    f = owner_fixture
    with f.counterpart(f.OWNER, "GET", f.owner) as owner_calls, tls_provider() as model_calls:
        assert f.goal() == f.answer("deterministic")
        f.clarify("model_disabled", allow_model=False)
        f.goal(f.PARAPHRASE, status=401, role=None)
        f.goal(f.PARAPHRASE, status=403, tenant=f.identity.OTHER_TENANT)
        f.goal(f.PARAPHRASE, status=403, organization=f.identity.OTHER_ORGANIZATION)
        f.goal(f.PARAPHRASE, status=403, role="platform")
        f.request(f.HEALTH, 403)
        assert model_calls == []
        assert owner_calls == [("GET", f.ARTICLE)]
        if mode == "https":
            fast, observation = "configured", "rejected"
            assert f.goal(f.PARAPHRASE) == f.answer("model")
            assert f.request(f.HEALTH, 200, role="platform")["last_observation"] == "responded"
            f.clarify("model_invalid")  # Redirect must not be followed.
            f.clarify("model_invalid")  # Bounded usage is required.
            assert model_calls == ["/v1/chat/completions"] * 3
            assert owner_calls == [("GET", f.ARTICLE)] * 2
        elif mode == "https-wrong-name":
            fast, observation = "configured", "unavailable"
            f.clarify("model_unavailable")
            assert model_calls == []
            assert owner_calls == [("GET", f.ARTICLE)]
        else:
            fast, observation = "disabled", None
            f.clarify("model_disabled")
            assert model_calls == []
            assert owner_calls == [("GET", f.ARTICLE)]
        assert f.request(f.HEALTH, 200, role="platform") == {
            "fast": fast, "last_observation": observation, "embedding": "disabled",
            "configuration_error": None,
        }


if __name__ == "__main__":
    if sys.argv[1] == "prepare":
        prepare(Path(sys.argv[2]), sys.argv[3], sys.argv[4] == "true")
    elif sys.argv[1] == "boundary":
        check_boundary()
        print("Registry image: read-only boundary and redacted health checks passed")
    elif sys.argv[1] == "timeout":
        check_timeout()
        print("Registry image: model timeout and deterministic fallback checks passed")
    elif sys.argv[1] in ("https", "https-wrong-name", "off"):
        check_tls(sys.argv[1])
        print(f"Registry source: {sys.argv[1]} checks passed")
    else:
        sys.exit("Unknown alpha model fixture command")
