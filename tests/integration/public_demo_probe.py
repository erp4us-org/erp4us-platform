"""Disposable HTTP stubs and TLS probe; no real user, Keycloak, or owner credentials."""

import http.client
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import ssl
import sys
import time


WORKSPACE = "workspace.example.test"
IDENTITY = "identity.example.test"
REALM = "/realms/erp4us-preview"
REGISTER = "/v1/articles:register"
ARTICLE = "/v1/articles/02112f54-8c3d-4c36-8ddd-f6d02aed3fe7"
RECORD = b'{"sku":"SYNTHETIC-DEMO-FIXTURE"}'
JSON_HEADERS = {"Content-Type": "application/json"}
PROOF = Path("/data/article")
TLS = Path("/etc/erp4us/edge")


class Fixture(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def respond(self, status, body=b""):
        self.send_response(status)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        for header in ("Forwarded", "X-Forwarded-Host", "X-Forwarded-Proto", "X-Forwarded-For"):
            if self.headers.get(header):
                return self.respond(400)
        if self.path == ARTICLE:
            return self.respond(200, PROOF.read_bytes()) if PROOF.exists() else self.respond(404)
        return self.respond(200, self.headers["Host"].encode())

    def do_HEAD(self):
        self.respond(200)

    def do_POST(self):
        if self.path != REGISTER:
            return self.respond(200)
        # Append every received write so a rejected request reaching the stub
        # would change retention readback, even if its body were identical.
        with PROOF.open("ab") as file:
            file.write(self.rfile.read(int(self.headers["Content-Length"])))
        return self.respond(201)


def serve(identity):
    with HTTPServer(("", 8443 if identity else 8080), Fixture) as server:
        if identity:
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(TLS / "localhost.crt", TLS / "localhost.key")
            server.socket = context.wrap_socket(server.socket, server_side=True)
        server.serve_forever()


def request(host, path, method="GET", body=None, headers=None, *, status=200, chunked=False):
    context = ssl.create_default_context(cafile="/fixture/ca.crt")
    client = http.client.HTTPSConnection(host, 8443, context=context, timeout=3)
    try:
        client.request(method, path, body=body, headers={"Host": host, **(headers or {})},
                       encode_chunked=chunked)
        response = client.getresponse()
        assert response.status == status, (method, host, path, status, response.status)
        return response.read()
    finally:
        client.close()


def ready():
    deadline = time.monotonic() + 10
    while True:
        try:
            assert request(WORKSPACE, "/local-access") == WORKSPACE.encode()
            return
        except (OSError, AssertionError):
            if time.monotonic() >= deadline:
                raise
            time.sleep(0.1)


def verify():
    ready()
    forged = {"Forwarded": "host=ignored.example.test", "X-Forwarded-Host": IDENTITY,
              "X-Forwarded-Proto": "http", "X-Forwarded-For": "192.0.2.1"}
    discovery = f"{REALM}/.well-known/openid-configuration"
    assert request(IDENTITY, discovery, headers=forged) == IDENTITY.encode()
    request(IDENTITY, f"{REALM}/protocol/openid-connect/token", "POST", b"fixture")
    request(IDENTITY, f"{REALM}/login-actions/authenticate?session_code=fixture", "POST", b"fixture")
    request(IDENTITY, "/resources/synthetic/login.css")
    request(WORKSPACE, "/auth/callback?code=fixture&iss=https%3A%2F%2Fidentity.example.test")
    request(WORKSPACE, "/demo-oidc.json", headers=forged)
    request(WORKSPACE, "/v1/session")
    request(WORKSPACE, "/v1/articles:find-by-sku?sku=FIXTURE")
    request(WORKSPACE, "/v1/manufacturing/products")
    request(WORKSPACE, "/local-access", headers={"Host": IDENTITY}, status=421)
    request(WORKSPACE, "/local-access", headers={"Host": "unexpected.example.test"}, status=421)
    try:
        request("domain-edge", "/")
    except ssl.SSLError as error:
        assert error.reason == "TLSV1_UNRECOGNIZED_NAME", error.reason
    else:
        raise AssertionError("unknown SNI completed a TLS handshake")

    for path in ("/admin", "/administration", "/v1/admin/application-health", "/v1/admin/runtime",
                 "/v1/admin/diagnostic-logs", "/v1/admin/restart", "/v2/procurement/orders",
                 "/v1/workspace/goals"):
        request(WORKSPACE, path, status=404)
    for path in ("/admin/", "/realms/master/.well-known/openid-configuration",
                 f"{REALM}/account", f"{REALM}/login-actions/registration",
                 f"{REALM}/protocol/openid-connect/introspect", "/health", "/metrics"):
        request(IDENTITY, path, status=404)
    for host in (WORKSPACE, IDENTITY):
        for path in ("/v1/%61dmin", "/resources/../admin", "/resources//a"):
            request(host, path, status=400)
    request(WORKSPACE, ARTICLE, "DELETE", status=405)
    request(WORKSPACE, "/local-access", "POST", b"fixture", status=405)
    request(IDENTITY, "/resources/synthetic/login.css", "POST", b"fixture", status=405)
    request(WORKSPACE, REGISTER, "POST", RECORD, status=415)
    request(WORKSPACE, REGISTER, "POST", RECORD, {**JSON_HEADERS, "Content-Encoding": "gzip"}, status=415)
    request(WORKSPACE, REGISTER, "POST", b"x" * 8193, JSON_HEADERS, status=413)
    request(IDENTITY, f"{REALM}/protocol/openid-connect/token", "POST", b"x" * 16385, status=413)
    request(WORKSPACE, ARTICLE, status=404)
    request(WORKSPACE, REGISTER, "POST", RECORD, JSON_HEADERS, status=201)
    request(WORKSPACE, REGISTER, "POST", RECORD, JSON_HEADERS, status=201)
    request(WORKSPACE, REGISTER, "POST", RECORD,
            {**JSON_HEADERS, "X-Forwarded-For": "192.0.2.2"}, status=429)
    assert request(WORKSPACE, ARTICLE) == RECORD * 2
    # Use one TLS connection so the test measures the shared request budget,
    # independent of per-connection TLS overhead on a hosted runner.
    context = ssl.create_default_context(cafile="/fixture/ca.crt")
    client = http.client.HTTPSConnection(WORKSPACE, 8443, context=context, timeout=3)
    try:
        for _ in range(120):
            client.request("GET", "/", headers={"Host": WORKSPACE})
            result = client.getresponse()
            result.read()
            if result.status == 429:
                break
            assert result.status == 200, result.status
        else:
            raise AssertionError("shared request rate never rejected the burst")
    finally:
        client.close()


def verify_demo_routes():
    ready()
    request(WORKSPACE, "/administration")
    request(WORKSPACE, "/administration", "HEAD")
    request(WORKSPACE, "/administration", "POST", status=405)
    for path in ("/v1/admin/application-health", "/v1/admin/runtime"):
        assert request(WORKSPACE, path) == WORKSPACE.encode()
        for method in ("HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"):
            request(WORKSPACE, path, method, status=405)
        request(WORKSPACE, path + "/", status=404)
    for path in ("/v1/admin/restart", "/v1/admin/diagnostic-logs", "/v1/admin/secrets",
                 "/v1/admin/workspace-model-health", "/v2/admin/runtime", "/admin"):
        request(WORKSPACE, path, status=404)
        request(WORKSPACE, path, "POST", status=404)
    for path in ("/v1/%61dmin/runtime", "/v1/admin//runtime"):
        request(WORKSPACE, path, status=400)
    request(IDENTITY, "/admin/", status=404)
    request(IDENTITY, "/metrics", status=404)
    request(WORKSPACE, "/v1/session")
    request(WORKSPACE, "/v1/manufacturing/products")
    assert request(WORKSPACE, ARTICLE) == RECORD * 2


def verify_restricted_alpha3():
    ready()
    scoped = "/realms/erp4us-alpha3-demo"
    discovery = "/.well-known/openid-configuration"
    token = "/protocol/openid-connect/token"
    assert request(IDENTITY, scoped + discovery) == IDENTITY.encode()
    request(IDENTITY, scoped + token, "POST", b"fixture")
    request(IDENTITY, scoped + token, status=405)
    request(IDENTITY, scoped + discovery, "POST", status=405)
    request(IDENTITY, scoped + "/login-actions/authenticate?session_code=fixture", "POST", b"fixture")
    for path in (REALM + discovery, "/realms/master" + discovery, "/admin/", scoped + "/account"):
        request(IDENTITY, path, status=404)
    for path in ("/auth/callback?code=fixture&iss=https%3A%2F%2Fidentity.example.test",
                 "/demo-oidc.json", "/administration", "/v1/session", "/v1/classification/classes",
                 "/v1/manufacturing/bom-revisions/NM2-AUT-00002/A", "/v1/sales/orders",
                 "/v1/admin/application-health", "/v1/admin/runtime"):
        assert request(WORKSPACE, path) == WORKSPACE.encode()
    request(WORKSPACE, "/v1/sales/orders", "POST", b"{}", JSON_HEADERS)
    request(WORKSPACE, "/v1/articles:search", "POST", b"{}", JSON_HEADERS)
    request(WORKSPACE, "/v1/sales/orders", "PATCH", status=405)
    request(WORKSPACE, "/v1/classification/classes", "POST", status=405)
    request(WORKSPACE, "/v1/admin/runtime", "HEAD", status=405)
    request(WORKSPACE, "/administration", "POST", status=405)
    identifier = ARTICLE.rsplit("/", 1)[-1]
    reservation = f"/v1/inventory/reservations/{identifier}/{identifier}"
    proposal = f"/v1/procurement/proposals/by-plan/{identifier}"
    for path in (f"{reservation}/material-plan/procurement-handoff", f"{proposal}/purchase-orders"):
        assert request(WORKSPACE, path) == WORKSPACE.encode()
        request(WORKSPACE, path, "POST", status=405)
    request(WORKSPACE, f"{proposal}/purchase-orders/receipt-source", status=404)
    for path in (REGISTER, "/v1/manufacturing/bom-revisions", f"/v1/sales/orders/{identifier}/confirm",
                 "/v1/admin/restart", "/v1/admin/diagnostic-logs", "/v1/admin/secrets",
                 "/v1/admin/workspace-model-health", "/v1/workspace/goals"):
        request(WORKSPACE, path, "POST", status=404)
    request(WORKSPACE, "/v1/admin/%72untime", status=400)


if __name__ == "__main__":
    mode = sys.argv[1]
    if mode == "verify":
        verify()
    elif mode == "retained":
        ready()
        request(WORKSPACE, REGISTER, "POST", iter([b"x" * 4096, b"x" * 4097]),
                {**JSON_HEADERS, "Transfer-Encoding": "chunked"}, status=413, chunked=True)
        assert request(WORKSPACE, ARTICLE) == RECORD * 2
        assert request(IDENTITY, f"{REALM}/.well-known/openid-configuration") == IDENTITY.encode()
    elif mode == "verify-demo-routes":
        verify_demo_routes()
    elif mode == "verify-restricted-alpha3":
        verify_restricted_alpha3()
    else:
        serve(mode == "identity")
