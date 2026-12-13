"""Use the pinned Backend Automation assertions with Keycloak access tokens."""

import base64
from hashlib import sha256
from html.parser import HTMLParser
from http.cookiejar import CookieJar
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import ssl
import subprocess
import sys
from time import monotonic
from unittest.mock import patch
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit
from urllib.request import (
    HTTPCookieProcessor, HTTPRedirectHandler, HTTPSHandler, ProxyHandler, build_opener,
)

import warehouse_history


ORIGIN = "https://127.0.0.1:9443"
ISSUER = ORIGIN + "/realms/erp4us-preview"
CALLBACK = "http://127.0.0.1:4200/auth/callback"
CLIENT = "erp4us-workspace"
DISPATCH_REALM = "erp4us-execution"
DISPATCH_ISSUER = f"https://127.0.0.1:19443/realms/{DISPATCH_REALM}"
DISPATCH_READER = "synthetic-automation-confirmer"
DISPATCH_DENIED = "synthetic-automation-receiver"
EXECUTION_ACTORS = {
    "AUTOMATION_COMPLETER_ACTOR": "synthetic-automation-run-completer",
    "AUTOMATION_DISPATCHER_ACTOR": "synthetic-automation-dispatcher",
}
SUBJECTS = (
    "synthetic-writer", "synthetic-nm2-aut-buyer", "synthetic-planned-quote-receiver",
    *EXECUTION_ACTORS.values(),
    *(f"synthetic-automation-{role}" for role in (
        "planner", "seller", "confirmer", "allocator", "handoff-check", "proposal-reader",
        "unit-role-steward", "department-approver", "budget-approver", "purchase-issuer",
        "receipt-source-reader", "receiver", "run-releaser",
    )),
)


def prepare(seed_identity, identity, *, realm="erp4us-preview", issuer=ISSUER, subjects=SUBJECTS,
            warehouse=False):
    seed = json.loads((seed_identity / "identity-policy.json").read_text())
    policy_path = identity / "identity-policy.json"
    policy = json.loads(policy_path.read_text())
    if policy["issuer"] != issuer or policy["audience"] != seed["audience"]:
        raise RuntimeError("The Automation realm must use its loopback issuer and owner audience")
    if warehouse:
        [grant] = seed["principals"][warehouse_history.STEWARD]["grants"]
        grant["permissions"].extend(warehouse_history.PERMISSIONS)
        # Only the legacy writer's primary business grant; its other scopes
        # are denial fixtures for the warehouse API.
        [legacy_grant] = [
            grant for grant in seed["principals"]["synthetic-writer"]["grants"]
            if "inventory.material-plan.create" in grant["permissions"]
        ]
        legacy_grant["permissions"].extend(warehouse_history.PERMISSIONS + warehouse_history.TRANSFER_PERMISSIONS)

    realm_path = identity / "realm" / f"{realm}-realm.json"
    realm = json.loads(realm_path.read_text())
    credentials = {}
    realm["users"] = []
    policy["principals"] = {}
    for name in subjects:
        principal = seed["principals"][name]
        subject = principal["actor_id"]
        if subject in policy["principals"]:
            raise RuntimeError("Automation fixture actors must have distinct Keycloak subjects")
        # Preserve the Backend fixture's business actor IDs and scoped grants.
        # Only the authentication subject and issuer source change.
        policy["principals"][subject] = principal
        password = secrets.token_urlsafe(24)
        credentials[name] = password
        realm["users"].append({
            "id": subject, "username": name, "enabled": True,
            "firstName": "Demo", "lastName": name, "email": f"{name}@example.invalid",
            "emailVerified": True,
            "credentials": [{"type": "password", "value": password, "temporary": False}],
        })
    realm_path.write_text(json.dumps(realm))
    policy_path.write_text(json.dumps(policy))
    # The Backend prepare command created this private file with mode 0600.
    (identity / "credentials.json").write_text(json.dumps(credentials))


class LoginForm(HTMLParser):
    action = None

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == "form" and attributes.get("id") == "kc-form-login":
            self.action = attributes.get("action")


class LocalRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        parts = urlsplit(newurl)
        if parts._replace(query="", fragment="").geturl() == CALLBACK:
            # The test handles the callback itself; no Workspace server is needed.
            return None
        if not newurl.startswith(ISSUER + "/"):
            raise RuntimeError("Unexpected redirect outside the disposable Keycloak realm")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def access_token(context, username, password):
    # Use the actual public Preview client, Authorization Code and PKCE S256.
    opener = build_opener(ProxyHandler({}), HTTPSHandler(context=context),
                          HTTPCookieProcessor(CookieJar()), LocalRedirects())
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(sha256(verifier.encode()).digest()).decode().rstrip("=")
    state = secrets.token_urlsafe(24)
    oidc = ISSUER + "/protocol/openid-connect"
    query = urlencode({
        "client_id": CLIENT, "redirect_uri": CALLBACK, "response_type": "code", "scope": "openid",
        "state": state, "code_challenge": challenge, "code_challenge_method": "S256",
    })
    try:
        with opener.open(oidc + "/auth?" + query, timeout=15) as page:
            form = LoginForm()
            form.feed(page.read().decode())
            action = urljoin(page.url, form.action or "")
        if not action.startswith(ISSUER + "/login-actions/authenticate?"):
            raise RuntimeError("Expected the disposable Keycloak login form")
        try:
            with opener.open(action, urlencode({"username": username, "password": password}).encode(),
                             timeout=15):
                raise RuntimeError("Keycloak login did not return an authorization code")
        except HTTPError as redirect:
            with redirect:
                location = urlsplit(redirect.headers.get("Location", ""))
            if location._replace(query="", fragment="").geturl() != CALLBACK:
                raise RuntimeError("Keycloak login did not return to the exact callback") from None
            parameters = parse_qs(location.query)
        if parameters.get("state") != [state] or len(parameters.get("code", [])) != 1:
            raise RuntimeError("Keycloak callback did not bind the authorization code to the request")
        with opener.open(oidc + "/token", urlencode({
            "grant_type": "authorization_code", "client_id": CLIENT, "redirect_uri": CALLBACK,
            "code": parameters["code"][0], "code_verifier": verifier,
        }).encode(), timeout=15) as response:
            token = json.load(response)
            return token["access_token"], token["expires_in"]
    except (URLError, TimeoutError, ValueError, KeyError) as error:
        raise RuntimeError(f"Keycloak token acquisition failed for {username} ({type(error).__name__})") from None


def observe_receipt_checkpoints(fixture, verify, *, posted=None, numbered_purchase=False):
    """Run the pinned owner assertions, pausing for a reader at each observed lot."""
    verify_receiving = fixture.verify_receiving
    owner_call = fixture.call

    def receiving(proposal, purchase_path, order, line, scope, timber, legacy, issuer):
        batch = owner_call(fixture.PROCUREMENT, purchase_path, **issuer)
        order_id, line_id = order["purchase_order_id"], line["purchase_line_id"]
        status_path = f"{purchase_path}/{order_id}/lines/{line_id}/receipt-status"
        sales_line = f"{proposal['order_id']}/{proposal['line_id']}"
        receiving_path = (f"/v1/inventory/reservations/{sales_line}/material-plan"
                          f"/purchase-orders/{order_id}/lines/{line_id}/receipts")
        selection = {
            "tenant": scope[0], "organization": scope[1], "plan": proposal["plan_id"],
            "batch": batch["batch_id"], "order": order_id, "line": line_id,
            "foreignTenant": fixture.OTHER_TENANT, "foreignOrganization": timber[1],
        }
        sequences = []
        final_directory = None

        def purchase_directory(observation):
            root = "/v1/procurement/purchase-orders"
            by_id = owner_call(fixture.PROCUREMENT, f"{root}?purchase_order_id={order_id}", **issuer)
            entry, = by_id["items"]
            number = entry["purchase_order_number"]
            assert re.fullmatch(r"PO-[0-9]{8,19}", number)
            assert by_id["next_cursor"] is None
            expected_evidence = {key: observation[key] for key in (
                "purchase_line_id", "state", "received_pieces", "through_receipt_sequence", "projected_at",
            )}
            assert entry == {
                "plan_id": batch["plan_id"], "batch_id": batch["batch_id"], "state": "issued",
                "issued_at": batch["issued_at"], "currency": batch["currency"], "order": order,
                "purchase_order_number": number, "receipt_evidence": [expected_evidence],
            }
            exact = f"{root}?purchase_order_number={number}"
            assert owner_call(fixture.PROCUREMENT, exact, **issuer) == by_id
            owner_call(fixture.PROCUREMENT, exact, **{**issuer, "scope": timber}, expected=403)
            return entry

        def call(origin, path, *, subject, scope, expected=200, body=None):
            nonlocal final_directory
            result = owner_call(origin, path, subject=subject, scope=scope, expected=expected, body=body)
            if posted is not None and (origin, path, scope, expected) == (
                fixture.INVENTORY, receiving_path, issuer["scope"], 201,
            ):
                posted(result)
            if (origin, path, subject, scope, expected, body) == (
                fixture.PROCUREMENT, status_path, issuer["subject"], issuer["scope"], 200, None,
            ) and result["state"] == "observed":
                sequence = result["through_receipt_sequence"]
                if sequence not in sequences:
                    if numbered_purchase and sequence == 2:
                        final_directory = purchase_directory(result)
                    verify({**selection, "directory": final_directory} if final_directory else selection, result)
                    sequences.append(sequence)
            return result

        # The owner fixture still posts, restarts, replays and asserts every
        # result. Observe its successful reads before it advances to the next lot.
        with patch.object(fixture, "call", call):
            verify_receiving(proposal, purchase_path, order, line, scope, timber, legacy, issuer)
        if sequences != [1, 2]:
            raise RuntimeError("The owner fixture did not expose both Automation receipt checkpoints")
        if numbered_purchase:
            final = owner_call(fixture.PROCUREMENT, status_path, **issuer)
            assert final_directory is not None and purchase_directory(final) == final_directory
            print(f"Numbered issued purchase {final_directory['purchase_order_number']}: "
                  f"{line['pieces']} EA ordered, {final['received_pieces']} EA received, "
                  "same directory entry after restart and replay", flush=True)

    with patch.object(fixture, "verify_receiving", receiving):
        fixture.main()


def run_browser(ui, spec, env):
    subprocess.run(
        ["npm", "run", "test:e2e", "--", "--workers=1", "--trace=off", f"tests/platform-{spec}.spec.ts"],
        cwd=ui, env=env, check=True, timeout=180,
    )


def workspace_reader(ui):
    def verify(selection, observation):
        run_browser(ui, "automation-receipt-status", os.environ | {
            "ERP4US_AUTOMATION_RECEIPT_CHECKPOINT": json.dumps({
                "selection": selection,
                "observation": observation,
            }),
        })

    return verify


def rehearse(identity, verify_receipt, evidence, *, warehouse=False):
    # Only this pinned fixture's token provider changes. The owner calls,
    # persistence assertions and broker recovery checks stay in Backend.
    sys.path.insert(0, str(Path.cwd() / "tests/integration"))
    import novamotion_sales_admission as fixture

    if not (fixture.production_enabled() and fixture.dispatch_enabled()):
        raise RuntimeError("The joined Keycloak rehearsal requires both production and dispatch overlays")

    passwords = json.loads((identity / "credentials.json").read_text())
    context = ssl.create_default_context(cafile=identity / "provider/localhost.crt")
    sessions = {}

    def token(*, subject="synthetic-writer"):
        started = monotonic()
        bearer, expires_at = sessions.get(subject, (None, 0))
        if started + 30 >= expires_at:
            bearer, lifetime = access_token(context, subject, passwords[subject])
            sessions[subject] = bearer, started + lifetime
        return bearer

    fixture.token = token
    for origin in (fixture.INVENTORY, fixture.PROCUREMENT):
        fixture.wait_until_ready(origin)

    verify_dispatch = fixture.verify_dispatch
    dispatches = []
    started = monotonic()
    observations = []
    lots = []
    completed = []

    def receipt(selection, observation):
        verify_receipt(selection, observation)
        if warehouse:
            observations.append((selection, observation))

    def dispatch(plan, production, scope, timber, legacy, buyer):
        verify_dispatch(plan, production, scope, timber, legacy, buyer)
        order, line = plan["order_id"], plan["line_id"]
        record = fixture.call(fixture.SALES, f"{fixture.ORDERS}/{order}/lines/{line}/dispatch",
                              subject=DISPATCH_READER, scope=scope)
        if (record["state"], record["order_id"], record["line_id"]) != ("shipped", order, line):
            raise RuntimeError("Sales did not return the same saved dispatch after replay")
        dispatches.append({
            "tenant": scope[0], "organization": scope[1],
            "foreignTenant": fixture.OTHER_TENANT, "foreignOrganization": timber[1],
            "record": record,
        })
        if warehouse:
            saved = fixture.call(fixture.INVENTORY,
                                 f"/v1/inventory/reservations/{order}/{line}/material-plan", **buyer)
            assert {key: saved[key] for key in ("id", "order_id", "line_id")} == plan
            assert saved["warehouse_id"] == production["warehouseId"] == fixture.AUTOMATION_WAREHOUSE
            path = f"{warehouse_history.WAREHOUSES}/{saved['warehouse_id']}/stock?sku={fixture.COMPONENT}"
            fixture.call(fixture.INVENTORY, path, subject=warehouse_history.STEWARD, scope=scope, expected=404)
            print(f"Automation proof role: GET {path} returned HTTP 404", flush=True)
            completed.append((saved, production, record, scope, timber, legacy))

    with patch.object(fixture, "verify_dispatch", dispatch):
        observe_receipt_checkpoints(
            fixture, receipt, posted=lots.append if warehouse else None,
            numbered_purchase=os.environ.get("ERP4US_AUTOMATION_NUMBERED_PURCHASE") == "1",
        )
    if len(dispatches) != 1:
        raise RuntimeError("Expected one owner-verified saved Automation dispatch")
    evidence.write_text(json.dumps(dispatches[0]))
    print("Automation receipt, production and dispatch proof passed with distinct Keycloak actors", flush=True)
    if warehouse:
        [(plan, production, record, scope, timber, legacy)] = completed
        [(selection, _), (final_selection, final)] = observations
        assert selection == {key: value for key, value in final_selection.items() if key != "directory"}
        assert selection["plan"] == plan["id"]
        for sequence, lot in enumerate(lots, start=1):
            allocation = lot["allocation_after"]
            assert (allocation["plan_id"], allocation["purchase_order_id"], allocation["purchase_line_id"],
                    allocation["through_receipt_sequence"]) == (plan["id"], selection["order"], selection["line"], sequence)
        assert len(lots) == final["through_receipt_sequence"]
        assert sum(int(lot["pieces"]) for lot in lots) == int(final["received_pieces"])
        warehouse_history.verify(
            fixture, scope, timber, plan, lots, production, record, legacy, selection, final,
        )
        print("NovaMotion Automation linked execution: " + json.dumps({
            "organization": scope[1], "salesOrders": len(dispatches), "savedPlans": len(completed),
            "issuedPurchases": len({selection["order"]}),
            "receiptLots": len(lots), "receivedComponentEA": final["received_pieces"],
            "productionOrders": len({production["runId"]}),
            "shippedFinishedEA": record["pieces"],
            "elapsedSeconds": monotonic() - started,
        }), flush=True)


def review_dispatch(ui):
    identity = Path(os.environ["ERP4US_IDENTITY_DIR"])
    shutil.copyfile(identity / "demo-oidc.json", ui / "public/demo-oidc.json")
    run_browser(ui, "automation-saved-dispatch", os.environ)


if __name__ == "__main__":
    arguments = sys.argv[1:]
    warehouse = arguments[-1:] == ["--warehouse-history"]
    if warehouse:
        arguments.pop()
    match arguments:
        case ["prepare", seed_identity, identity]:
            prepare(Path(seed_identity), Path(identity), warehouse=warehouse)
        case ["prepare-dispatch", seed_identity, identity]:
            prepare(Path(seed_identity), Path(identity), realm=DISPATCH_REALM,
                    issuer=DISPATCH_ISSUER, subjects=(DISPATCH_READER, DISPATCH_DENIED))
        case ["rehearse", identity, ui, evidence]:
            rehearse(Path(identity), workspace_reader(Path(ui)), Path(evidence), warehouse=warehouse)
        case ["review-dispatch", ui]:
            review_dispatch(Path(ui))
        case _:
            raise SystemExit("Expected prepare, prepare-dispatch, rehearse or review-dispatch")
