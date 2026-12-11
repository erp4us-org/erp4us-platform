"""HTTPS domain profile for the isolated, synthetic pull-only rehearsal."""

import re

DOMAIN_ALPHA = "domain-alpha-rehearsal"
DOMAIN_PRIVATE = "domain-alpha-private"
ALPHA3_PRIVATE = "alpha3-restricted-private"
DOMAIN_PROFILES = (DOMAIN_ALPHA, DOMAIN_PRIVATE)
REALM = "erp4us-preview"
SCOPED_DEMO_REALM = "erp4us-alpha3-demo"
CLIENT = "erp4us-workspace"
AUDIENCE = "erp4us-master-data"
DNS_LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
HTTPS_ORIGIN = re.compile(rf"https://(?:{DNS_LABEL}\.)+[a-z][a-z0-9-]{{0,62}}")


def origins(document):
    if not isinstance(document, dict) or document.keys() != {"workspace", "identity"}:
        raise ValueError("two named HTTPS origins are required")
    workspace, identity = document["workspace"], document["identity"]
    for origin in (workspace, identity):
        if (not isinstance(origin, str) or not HTTPS_ORIGIN.fullmatch(origin)
                or len(origin) > 8 + 253 or origin.endswith((".localhost", ".local"))
                or origin.endswith("-")):
            raise ValueError("expected a canonical HTTPS DNS origin on port 443")
    if workspace == identity:
        raise ValueError("Workspace and identity origins must be distinct")
    return workspace, identity


def configure_model(model, domain, *, port=443):
    _, identity = origins(domain)
    services = model["services"]
    ui = services["workspace-ui"]
    del ui["ports"]
    keycloak = services["preview-identity"]
    del keycloak["ports"]
    keycloak["command"] = [
        "start-dev", "--import-realm", f"--hostname={identity}", "--hostname-strict=true",
        "--http-enabled=false",
        "--https-certificate-file=/opt/keycloak/preview/localhost.crt",
        "--https-certificate-key-file=/opt/keycloak/preview/localhost.key",
    ]
    services["domain-edge"] = {
        "image_role": "workspace-ui",
        "platform": "linux/amd64",
        "entrypoint": ["nginx"],
        "command": ["-g", "daemon off;", "-c", "/etc/erp4us/edge/nginx.conf"],
        "read_only": True,
        "cap_drop": ["ALL"],
        "security_opt": ["no-new-privileges:true"],
        "tmpfs": ui["tmpfs"],
        "ports": [{"target": 8443, "published": str(port), "host_ip": "127.0.0.1"}],
        "volumes": [{"type": "volume", "source": "domain-edge", "target": "/etc/erp4us/edge",
                     "read_only": True, "volume": {"nocopy": True}}],
    }
    model["volumes"]["domain-edge"] = {}


def public_workspace_locations(demo_route_fixture):
    demo_locations = ""
    if demo_route_fixture:
        demo_locations = """        location = /administration {
            if ($request_method !~ ^(GET|HEAD)$) { return 405; }
            proxy_pass $ui;
        }
        location = /v1/admin/application-health {
            if ($request_method != GET) { return 405; }
            proxy_pass $ui;
        }
        location = /v1/admin/runtime {
            if ($request_method != GET) { return 405; }
            proxy_pass $ui;
        }
"""
    return demo_locations + r"""        location = /v1/articles:register {
            if ($request_method != POST) { return 405; }
            if ($http_content_type !~* "^application/json([ ]*;|$)") { return 415; }
            if ($http_content_encoding != "") { return 415; }
            client_max_body_size 8k;
            limit_req zone=public_requests burst=30 nodelay;
            limit_req zone=public_article_writes burst=1 nodelay;
            proxy_pass $ui;
        }
        location ~ "^/v1/(session|articles(:find-by-(sku|name)|/[0-9a-f-]{36})?|manufacturing/products)$" {
            if ($request_method != GET) { return 405; }
            proxy_pass $ui;
        }
        location ~ ^/(v[0-9]+|admin|administration|management|metrics)(/|$) { return 404; }
        location / {
            if ($request_method !~ ^(GET|HEAD)$) { return 405; }
            proxy_pass $ui;
        }
"""


def restricted_workspace_locations(multi_company=False):
    identifier = r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}"
    segment = r"[A-Za-z0-9._-]+"
    routes = {
        "GET": (
            r"/v1/(?:session|admin/(?:application-health|runtime))",
            r"/v1/articles(?::find-by-(?:sku|name))?",
            rf"/v1/articles/{identifier}(?:/unit-roles|/classification(?:/revisions/{segment})?)?",
            rf"/v1/classification/(?:attributes(?:/{identifier})?|classes(?:/{identifier}/revisions/{segment}(?:/articles)?)?)",
            rf"/v1/partners(?:/{identifier})?|/v1/units/{segment}|/v1/supplier-catalog",
            rf"/v1/sales/orders/{identifier}|/v1/manufacturing/products",
            rf"/v1/manufacturing/bom-revisions/{segment}/{segment}",
        ),
        "POST": (
            r"/v1/(?:articles:search|partners:search|supplier-catalog:preview-prices|manufacturing/requirements:preview)",
        ),
        "(GET|POST)": (r"/v1/sales/orders",),
        "(GET|HEAD)": (r"/administration",),
    }
    if multi_company:
        reservation = rf"/v1/inventory/reservations/{identifier}/{identifier}"
        proposal = rf"/v1/procurement/proposals/by-plan/{identifier}"
        routes["GET"] += (
            rf"{reservation}(?:/material-plan(?:/procurement-handoff|/{identifier}/shortages)?)?",
            rf"/v1/inventory/warehouses/{identifier}/stock-threshold",
            rf"{proposal}(?:/terms(?:/configured-quote)?|/approval|/purchase-orders(?:/expected-supply|/lifecycle)?|/configured-quote-drafts)?",
            rf"/v1/procurement/(?:manual-drafts/{identifier}|supplier-quote-drafts/{identifier}(?:/policy-versioned)?)",
        )
    return "".join(
        f'        location ~ "^(?:{path})$" {{\n'
        f"            if ($request_method !~ ^{methods}$) {{ return 405; }}\n"
        "            proxy_pass $ui;\n"
        "        }\n"
        for methods, paths in routes.items() for path in paths
    ) + """        location ~ ^/(v[0-9]+|admin|administration|management|metrics)(/|$) { return 404; }
        location / {
            if ($request_method !~ ^(GET|HEAD)$) { return 405; }
            proxy_pass $ui;
        }
"""


def edge_config(domain, *, public_synthetic=False, demo_route_fixture=False, restricted=False,
                multi_company=False):
    workspace, identity = (origin.removeprefix("https://") for origin in origins(domain))
    if demo_route_fixture and (not public_synthetic or
                               not all(host.endswith(".test") for host in (workspace, identity))):
        raise ValueError("the Demo route fixture requires two .test origins and the public edge model")
    public_limits = public_server = identity_methods = ""
    identity_login_path = f"location /realms/{REALM}/login-actions/"
    identity_assets = "proxy_pass $keycloak;"
    realm = SCOPED_DEMO_REALM if restricted else REALM
    oidc = f"/realms/{realm}/protocol/openid-connect"
    workspace_locations = f"""        # These GET-only diagnostics are authorized by the owning service.
        location ~ ^/v1/admin/(application-health|runtime|diagnostic-logs)$ {{
            limit_except GET {{ deny all; }}
            proxy_set_header Host {workspace};
            set $ui http://workspace-ui:8080;
            proxy_pass $ui;
        }}
        location /v1/admin {{ return 404; }}
        location / {{
            proxy_set_header Host {workspace};
            set $ui http://workspace-ui:8080;
            proxy_pass $ui;
        }}
"""
    request_buffering = "off"
    if public_synthetic or restricted:
        request_buffering = "on"
        # Keys are independent of client IP and forwarding headers: the budget
        # is shared by all visitors, including clients behind different proxies.
        public_limits = """    limit_req_zone $server_name zone=public_requests:1m rate=10r/s;
    limit_req_zone $server_name zone=public_article_writes:1m rate=2r/m;
    limit_conn_zone $server_name zone=public_connections:1m;
    limit_req_status 429;
    limit_conn_status 429;
    client_max_body_size 16k;
    client_body_buffer_size 16k;
    client_header_timeout 10s;
    client_body_timeout 10s;
    send_timeout 15s;
    proxy_read_timeout 15s;
    proxy_send_timeout 15s;
"""
        public_server = r"""        if ($ssl_server_name != $http_host) { return 421; }
        if ($request_uri !~ "^/[A-Za-z0-9._:/-]*(\?|$)") { return 400; }
        if ($request_uri ~ "^[^?]*(//|/\.\.?(/|\?|$))") { return 400; }
        limit_req zone=public_requests burst=30 nodelay;
        limit_conn public_connections 16;
        proxy_set_header Forwarded "";
        proxy_set_header X-Forwarded-For "";
        proxy_set_header X-Forwarded-Host "";
        proxy_set_header X-Forwarded-Port "";
        proxy_set_header X-Forwarded-Proto "";
        proxy_set_header X-Real-IP "";
        proxy_set_header X-HTTP-Method-Override "";
        proxy_set_header X-Method-Override "";
        proxy_set_header X-HTTP-Method "";
"""
        workspace_locations = (f"        proxy_set_header Host {workspace};\n"
                               "        set $ui http://workspace-ui:8080;\n"
                               + (restricted_workspace_locations(multi_company) if restricted
                                  else public_workspace_locations(demo_route_fixture)))
        identity_methods = "        if ($request_method !~ ^(GET|HEAD|POST|OPTIONS)$) { return 405; }\n"
        identity_login_path = f"location ~ ^/realms/{realm}/login-actions/(authenticate|restart|required-action)$"
        identity_assets = "if ($request_method !~ ^(GET|HEAD)$) { return 405; } proxy_pass $keycloak;"
    identity_locations = f"""        location = /realms/{realm}/.well-known/openid-configuration {{ proxy_pass $keycloak; }}
        location ~ ^{oidc}/(auth|token|certs|logout|logout/logout-confirm|login-status-iframe\\.html(/init)?|3p-cookies/step[12]\\.html)$ {{
            proxy_pass $keycloak;
        }}
        {identity_login_path} {{ proxy_pass $keycloak; }}
"""
    if restricted:
        identity_locations = "".join(
            f'        location ~ "^(?:{path})$" {{\n'
            f"            if ($request_method !~ ^{methods}$) {{ return 405; }}\n"
            "            proxy_pass $keycloak;\n"
            "        }\n"
            for path, methods in (
                (rf"/realms/{realm}/\.well-known/openid-configuration|{oidc}/(?:auth|certs|login-status-iframe\.html(?:/init)?|3p-cookies/step[12]\.html)", "GET"),
                (f"{oidc}/token", "(POST|OPTIONS)"),
                (f"{oidc}/logout(?:/logout-confirm)?|/realms/{realm}/login-actions/(?:authenticate|restart|required-action)", "(GET|POST)"),
            )
        )
    return f"""pid /tmp/domain-edge.pid;
error_log /dev/stderr crit;
events {{}}
http {{
    access_log off;
    server_tokens off;
    resolver 127.0.0.11 valid=5s ipv6=off;
    resolver_timeout 2s;
    proxy_connect_timeout 3s;
    proxy_buffering off;
    proxy_request_buffering {request_buffering};
    client_body_temp_path /tmp/client;
    proxy_temp_path /tmp/proxy;
    fastcgi_temp_path /tmp/fastcgi;
    uwsgi_temp_path /tmp/uwsgi;
    scgi_temp_path /tmp/scgi;
    ssl_protocols TLSv1.2 TLSv1.3;
    ssl_certificate /etc/erp4us/edge/localhost.crt;
    ssl_certificate_key /etc/erp4us/edge/localhost.key;
    add_header Referrer-Policy no-referrer always;
{public_limits}
    server {{
        listen 8443 ssl default_server;
        ssl_reject_handshake on;
        return 421;
    }}
    server {{
        listen 8443 ssl;
        server_name {workspace};
        if ($ssl_server_name != $host) {{ return 421; }}
{public_server}{workspace_locations}    }}
    server {{
        listen 8443 ssl;
        server_name {identity};
        if ($ssl_server_name != $host) {{ return 421; }}
{public_server}{identity_methods}        if ($request_uri !~ "^/[A-Za-z0-9._/-]*(\\?|$)") {{ return 400; }}
        proxy_ssl_verify on;
        proxy_ssl_server_name on;
        proxy_ssl_name {identity};
        proxy_ssl_trusted_certificate /etc/erp4us/edge/issuer-ca.crt;
        proxy_set_header Host {identity};
        set $keycloak https://preview-identity:8443;
{identity_locations}        location /resources/ {{ {identity_assets} }}
        location / {{ return 404; }}
    }}
}}
""".encode()


def configure_identity(realm, policy, domain, *, realm_name=REALM):
    workspace, identity = origins(domain)
    issuer = f"{identity}/realms/{realm_name}"
    if (realm["realm"], policy["issuer"], policy["audience"]) != (
            realm_name, f"https://127.0.0.1:9443/realms/{realm_name}", AUDIENCE):
        raise ValueError("unexpected synthetic identity policy")
    client, = realm["clients"]
    if (client["clientId"] != CLIENT or client["publicClient"] is not True
            or client["attributes"]["pkce.code.challenge.method"] != "S256"
            or client["directAccessGrantsEnabled"] is not False
            or client["protocolMappers"][0]["config"]["included.custom.audience"] != AUDIENCE):
        raise ValueError("unexpected synthetic OIDC client")
    client["redirectUris"] = [f"{workspace}/auth/callback"]
    client["webOrigins"] = [workspace]
    client["attributes"]["post.logout.redirect.uris"] = f"{workspace}/local-access"
    policy["issuer"] = issuer
    return issuer, {"workspaceOrigin": workspace, "issuer": issuer, "clientId": CLIENT}
