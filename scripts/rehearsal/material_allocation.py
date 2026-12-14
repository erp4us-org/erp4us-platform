#!/usr/bin/env python3
"""Rehearse delivery-date review and material allocation in a disposable execution realm."""

import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
import shutil
import signal
import socket
import ssl
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic
from urllib.error import HTTPError, URLError
from urllib.request import HTTPSHandler, ProxyHandler, build_opener
from uuid import uuid4

import novamotion_v2
import quote_model
from qualified_identity import write_qualified_identity_override
from source_checkout import checkout
from source_workspace_sandbox import IDENTITY_START_TIMEOUT, SandboxWorkspace, forward_loopback


HERE = Path(__file__).resolve().parent
SCENARIO = json.loads((HERE / "scenario-v1.json").read_text(encoding="utf-8"))
BACKEND = SCENARIO["backend"]["revision"]
UI = SCENARIO["ui"]["revision"]
QUOTE_BACKEND = "8c466f3b1dd9404a335325d3f212e1ebe513dfea"
QUOTE_UI = "2400f9af2b03256aeb2bac742e7f7e31d181c2a2"
CONFIGURED_UNITS_BACKEND = "8f5d836706a5e6142587720154f8870320a10c98"
CONFIGURED_UNITS_UI = "86c368bac538f2bc5294ecbae3eda4c4b5de8cad"
SAVED_OFFERS_BACKEND = "4a7eb325629614b10dfb9e29c8c8030b67da993a"
SAVED_OFFERS_UI = "c4f841a433677f33aba4a400e8be2d37067f73e8"
# Joined v1 reference: the UI execution walkthrough also verifies saved outcomes
# from the Workspace goal. Keep the v2 Automation and HTTPS bookmark pins separate.
ARTICLE_SEARCH_BACKEND = "f422b30763dc785df15c7b1b6f2d42b52d818b74"
ARTICLE_SEARCH_UI = "93ee3a4b74d971ae57f6931130877ad705b9748a"
SOURCE_WORKSPACE_BACKEND = "a91b68f61fd427b12da7fd1ae2ac487b7236c6af"
SOURCE_WORKSPACE_UI = "def04d94541590db4ea13f2b89af123d0371f9d0"
EXECUTION_OVERLAY = "tests/integration/compose.execution-proof.yaml"
PREVIEW_ISSUER = "https://127.0.0.1:9443/realms/erp4us-preview"
SEED_SERVICES = ("manufacturing-seed", "master-data-seed", "inventory-seed")
DATASET_COUNTS = ("companies", "customers", "suppliers", "articles", "products")


def load_seed_profile(path):
    profile = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(profile, dict) or set(profile) != {"schema_version", "profile", "expected_counts"}:
        raise ValueError("expected schema_version, profile and expected_counts")
    if type(profile["schema_version"]) is not int or profile["schema_version"] != 1:
        raise ValueError("unsupported seed profile schema_version")
    if profile["profile"] != "novamotion-v1":
        raise ValueError("the pinned owners only support novamotion-v1")
    counts = profile["expected_counts"]
    if (not isinstance(counts, dict) or set(counts) != set(DATASET_COUNTS)
            or any(type(counts[key]) is not int or not 1 <= counts[key] <= 50 for key in DATASET_COUNTS)):
        raise ValueError("expected positive integer counts (at most 50) for " + ", ".join(DATASET_COUNTS))
    if counts["companies"] != 1:
        raise ValueError("novamotion-v1 seeds exactly one company")
    return profile


def prepare_spec(ui, backend, supplier_quote, configured_units=False, saved_offers=False,
                 seed_profile=None, article_search=False):
    tests = ui / "tests"
    # Keep upstream login, order, netting, approval and issuance assertions.
    # Insert the Platform checks only into a generated copy of the spec.
    spec = (tests / "preview-signin.spec.ts").read_text()
    allocation = "    await verifyMaterialAllocation(browser, login, origin, id, line.id);"
    if seed_profile is not None:
        allocation = """    const walkthrough = executionWalkthrough(browser, login, origin, id, line.id);
    await verifyMaterialAllocation(browser, login, origin, id, line.id, (afterPartial) =>
      verifyReceiptBrowser(browser, login, id, {
        baseURL: origin, splitRails: true,
        afterPartial: async () => {
          await afterPartial();
          await walkthrough.afterPartialReceipt();
        },
      }));
    await test.step('Release and complete three exact runs through distinct actors', walkthrough.manufacture);
    await test.step('Ship all ten and reopen the saved shipment from Workspace', walkthrough.dispatch);"""
    allocation_imports = "verifyMaterialAllocation"
    if article_search:
        allocation_imports += ", verifySavedPlanOwner"
    insertions = [
        ("test.use({ ignoreHTTPSErrors:",
         f"import {{ {allocation_imports} }} from './platform-material-allocation';\n"
         "import { readIssuedBatch, reopenRequestedDate, saveRequestedDate, verifyDeliveryDateReview } from './platform-delivery-date';\n\n"
         "test.use({ ignoreHTTPSErrors:"),
        ("    | 'production'\n", "    | 'material-evidence-planner'\n    | 'production'\n"),
        ("    | 'sales-dispatcher',\n) {", "    | 'sales-dispatcher',\n  allocationProof = false,\n) {"),
        ("route.fulfill({ json: config })",
         "route.fulfill({ json: { ...config, currentLeafAllocation: allocationProof, purchaseSupplyEvidence: false } })"),
        ("  } catch (error) {\n    // Keep diagnostics",
         "  } catch {\n    // Keep diagnostics"),
        ("    throw error;\n  } finally {",
         "    throw new Error(`Keycloak login failed for ${user}`);\n  } finally {"),
        ("  const ref = await proposalRef.innerText();",
         "  const ref = await proposalRef.innerText();\n"
         "  let buyerDate: Awaited<ReturnType<typeof saveRequestedDate>> | undefined;"),
        ("    await page\n      .getByRole('button', { name: 'Save draft purchase terms' })\n"
         "      .click();\n    await expect(page.getByText(/Draft total:",
         "    const savedTerms = page.waitForResponse((response) => {\n"
         "      const url = new URL(response.url());\n"
         "      return response.request().method() === 'GET' && url.search === '?expected_revision=1' &&\n"
         "        /^\\/v2\\/procurement\\/proposals\\/by-plan\\/[^/]+\\/terms$/.test(url.pathname);\n"
         "    });\n"
         "    await page.getByRole('button', { name: 'Save draft purchase terms' }).click();\n"
         "    await expect(page.getByText(/Draft total:"),
        ("    const saved = page.getByRole('table', {\n"
         "      name: 'Saved draft purchase terms',\n"
         "    });\n"
         "    const endPlateTerms = saved.getByRole('row', { name: /^NM-ENDPLATE/ });\n"
         "    await expect(endPlateTerms).toContainText('No requested date recorded');\n"
         "    await page\n"
         "      .getByLabel('New requested delivery date NM-ENDPLATE', { exact: true })\n"
         "      .fill('2027-03-12');\n"
         "    await page\n"
         "      .getByRole('button', { name: 'Save draft purchase terms' })\n"
         "      .click();\n"
         "    await expect(endPlateTerms).toContainText('March 12, 2027');",
         "    buyerDate = await saveRequestedDate(page, await savedTerms);"),
        ("  await match.getByRole('link', { name: 'Check reservation' }).click();\n"
         "  await expect(proposalRef).toHaveText(ref);",
         "  const reopen = () => match.getByRole('link', { name: 'Check reservation' }).click();\n"
         "  if (buyerDate) await reopenRequestedDate(page, buyerDate, reopen);\n"
         "  else await reopen();\n"
         "  await expect(proposalRef).toHaveText(ref);"),
        # Snapshot the issued response before the upstream bookmark reload.
        ("    const response = await retrieved;\n"
         "    expect(response.status()).toBe(200);\n"
         "    const batch = await response.json();",
         "    const issuedBatch = await readIssuedBatch(await retrieved);\n"
         "    const { batch } = issuedBatch;"),
        ("    if (receiptProbe) {", "    if (!buyerDate) throw new Error('Missing saved buyer date evidence');\n"
          "    await verifyDeliveryDateReview(page, issued, issuedBatch, buyerDate);\n"
          f"{allocation}\n"
         "    if (receiptProbe) {"),
    ]
    if seed_profile is not None:
        spec = "import { verifySeedDataset } from './platform-seed-dataset';\n" + spec
        insertions += [
            ("  await login(page, 'production');\n  await page.getByRole('link', { name: 'Sales orders' }).click();",
             "  const seeded = await verifySeedDataset(page, login);\n"
             "  await page.getByRole('link', { name: 'Sales orders' }).click();"),
            ("  const { id, line } = await draft.json();",
             "  const { id, line, customer } = await draft.json();\n"
             "  expect(customer.id).toBe(seeded.customerId);"),
            ("      purchaseOrderId = result.purchase_orders[0].purchase_order_id;",
             "      expect(result.purchase_orders[0].supplier.id).toBe(seeded.supplierId);\n"
             "      purchaseOrderId = result.purchase_orders[0].purchase_order_id;"),
        ]
        shutil.copyfile(HERE / "seed-dataset.ts", tests / "platform-seed-dataset.ts")
    if saved_offers:
        spec = "import { verifySavedOffers } from './platform-saved-offers';\n" + spec
        insertions += [
            ("import { readFileSync } from 'node:fs';",
             "import { readFileSync, writeFileSync } from 'node:fs';"),
            ("    if (receiptProbe) {",
             "    const selectionFile = process.env.ERP4US_SAVED_OFFERS_SELECTION;\n"
             "    if (!selectionFile) throw new Error('Missing saved-offer fixture path');\n"
             "    writeFileSync(selectionFile, JSON.stringify({ order: id, line: line.id,\n"
             "      plan: buyerDate.expected.plan_id }));\n"
             "    if (receiptProbe) {"),
        ]
        spec += """
test('real OIDC: saved offers in the classic browser and Registry', async ({ browser, page }) => {
  test.setTimeout(120000);
  await verifySavedOffers(browser, page, login, origin);
});
"""
        shutil.copyfile(HERE / "saved-offers.ts", tests / "platform-saved-offers.ts")
    if article_search:
        spec = ("import { verifyArticleSearch } from './platform-article-search';\n"
                "import { reopenIssuedReservation } from './platform-delivery-date';\n" + spec)
        # Chromium cannot retrieve the first response body after the reload.
        insertions += [
            ("      expect(await response.json()).toMatchObject({\n        id: planId,",
             "      const plan = await response.json();\n"
             "      expect(plan).toMatchObject({\n        id: planId,"),
            ("      ).toHaveText(['20 EA', '8 EA', '12 EA']);\n    };",
             "      ).toHaveText(['20 EA', '8 EA', '12 EA']);\n      return plan;\n    };"),
            ("      await verifyPlan(opened);",
             "      const openedPlan = await verifyPlan(opened);"),
             ("      await verifyPlan(reopened);",
              "      const reopenedPlan = await verifyPlan(reopened);\n"
              "      await test.step('Verify the persisted legacy plan and both scope denials', () =>\n"
              "        verifySavedPlanOwner(page, openedPlan, reopenedPlan, reopened));"),
            # The issued-purchase bookmark has no delivery-date review links.
            ("        expect(batchRequests).toEqual(['GET', 'GET']);\n"
             "      } finally {\n"
             "        page.off('request', recordBatch);\n"
             "      }\n"
             "    });",
             "        expect(batchRequests).toEqual(['GET', 'GET']);\n"
             "      } finally {\n"
             "        page.off('request', recordBatch);\n"
             "      }\n"
             "    });\n"
              "    await page.getByRole('navigation', { name: 'Modules' })\n"
              "      .getByRole('link', { name: 'Sales orders', exact: true }).click();\n"
              "    await reopenIssuedReservation(page, issuedBatch, reopen);"),
        ]
        spec += """
test('real OIDC: deterministic Workspace Article search', async ({ page }) => {
  test.setTimeout(120000);
  await verifyArticleSearch(page, login, origin);
});
"""
        shutil.copyfile(HERE / "article-search.ts", tests / "platform-article-search.ts")
    if supplier_quote:
        for fixture_path in ("supplier-quote-draft-v1.json", "supplier-quote-reviewed-save.json"):
            owner_fixture = backend / "contracts/examples/procurement" / fixture_path
            ui_fixture = tests / "fixtures" / fixture_path
            if json.loads(owner_fixture.read_text()) != json.loads(ui_fixture.read_text()):
                raise RuntimeError(f"The pinned UI and Backend fixtures disagree: {fixture_path}")
        spec = ("import { verifyAssistedSupplierQuote, verifyReviewedSupplierQuote, verifySupplierQuote } "
                "from './platform-supplier-quote';\n" + spec)
        insertions += [
            ("    | 'platform-monitor'\n", "    | 'platform-monitor'\n    | 'catalog-steward'\n"),
            ("  const identity = execution\n",
             "  const identity = execution || process.env.ERP4US_PREVIEW_SUPPLIER_QUOTE_PROOF === '1'\n"),
        ]
        spec += """
for (const quote of [
  { title: 'legacy supplier quote', verify: verifySupplierQuote },
  { title: 'reviewed half-up supplier quote', verify: verifyReviewedSupplierQuote },
  { title: 'model-assisted supplier quote', verify: verifyAssistedSupplierQuote },
]) {
  test(`real OIDC: buyer saves and reopens a ${quote.title}`, async ({ browser, page }) => {
    if (process.env.ERP4US_PREVIEW_SUPPLIER_QUOTE_PROOF !== '1' || execution) {
      throw new Error('Supplier quote proof requires the isolated Preview profile');
    }
    test.setTimeout(120000);
    const steward = await browser.newContext({ baseURL: origin, ignoreHTTPSErrors: true });
    try {
      await quote.verify(page, await steward.newPage(), login);
    } finally {
      await steward.close();
    }
  });
}
"""
        shutil.copyfile(HERE / "supplier-quote.ts", tests / "platform-supplier-quote.ts")
        proxy = ui / "proxy.cjs"
        proxy_source = proxy.read_text(encoding="utf-8")
        if configured_units:
            anchor = "!allowedSupplierQuoteRequest.test(`${request.method} ${raw}`)"
            if proxy_source.count(anchor) != 1:
                raise RuntimeError("The pinned proxy no longer has the expected quote allowlist")
            proxy_source = proxy_source.replace(anchor, anchor + """ &&
        !(process.env.ERP4US_PREVIEW_CONFIGURED_UNITS_PROOF === '1' &&
          new RegExp(
            `^(?:(?:GET|POST) /v1/procurement/supplier-quote-drafts/${uuid}/configured-units|` +
            `POST /v1/procurement/supplier-quote-drafts/${uuid}/configured-units/preview)$`,
          ).test(`${request.method} ${raw}`))""")
        proxy.write_text(proxy_source + """
module.exports = { ...require('./platform-quote-model-proxy.cjs'), ...module.exports };
""", encoding="utf-8")
        shutil.copyfile(HERE / "quote-model-proxy.cjs", ui / "platform-quote-model-proxy.cjs")
    if configured_units:
        spec = ("import { verifyConfiguredUnits, verifyConfiguredModelHandoff } "
                "from './platform-configured-units';\n" + spec)
        spec += """
for (const quote of [
  { title: 'Article browser configuration and configured quote browser', verify: verifyConfiguredUnits },
  { title: 'configured quote model handoff', verify: verifyConfiguredModelHandoff },
]) {
  test(`real OIDC: ${quote.title}`, async ({ browser, page }) => {
    if (process.env.ERP4US_PREVIEW_CONFIGURED_UNITS_PROOF !== '1' || execution) {
      throw new Error('Configured units proof requires the isolated Preview profile');
    }
    test.setTimeout(120000);
    const steward = await browser.newContext({ baseURL: origin, ignoreHTTPSErrors: true });
    try {
      await quote.verify(page, await steward.newPage(), login);
    } finally {
      await steward.close();
    }
  });
}
"""
        shutil.copyfile(HERE / "configured-units.ts", tests / "platform-configured-units.ts")
        for owner, name in (
            ("master-data", "article-unit-roles-v1.json"),
            ("procurement", "supplier-quote-configured-units.json"),
        ):
            shutil.copyfile(backend / "contracts/examples" / owner / name, tests / "fixtures" / name)
    for anchor, replacement in insertions:
        if spec.count(anchor) != 1:
            raise RuntimeError("The pinned browser fixture no longer has the expected insertion point")
        spec = spec.replace(anchor, replacement)
    (tests / "platform-material-allocation.spec.ts").write_text(spec)
    shutil.copyfile(HERE / "material-allocation.ts", tests / "platform-material-allocation.ts")
    shutil.copyfile(HERE / "delivery-date.ts", tests / "platform-delivery-date.ts")


def disposable_environment(work):
    env = {name: value for name, value in os.environ.items()
           if not name.startswith(("DEV_", "COMPOSE_", "ERP4US_", "DOCKER_", "BUILDX_"))}
    project = os.environ.get("COMPOSE_PROJECT_NAME") or f"erp4us-allocation-{uuid4().hex[:12]}"
    docker_host = os.environ.get("DOCKER_HOST") or "unix:///var/run/docker.sock"
    if not docker_host.startswith("unix:///"):
        raise RuntimeError("The rehearsal needs a disposable daemon on a local Unix socket")
    env.update(
        CI="1",
        COMPOSE_PROJECT_NAME=project,
        COMPOSE_PARALLEL_LIMIT="1",
        DOCKER_HOST=docker_host,
        DOCKER_CONFIG=str(work / "docker"),
        NPM_CONFIG_CACHE=str(work / "npm-cache"),
        NPM_CONFIG_USERCONFIG=os.devnull,
        NPM_CONFIG_GLOBALCONFIG=str(work / "npm-global.conf"),
        PLAYWRIGHT_BROWSERS_PATH=str(work / "browsers"),
        ERP4US_ENV_FILE=str(work / "compose.env"),
        ERP4US_MASTER_DATA_IMAGE=f"{project}-master-data",
        ERP4US_REAL_OIDC_E2E="1",
    )
    return env


def execution_environment(work, backend, execution, stock_credentials, stock_users):
    env = disposable_environment(work)
    identity = work / "identity"
    env.update(execution.PORTS)
    env.update(
        ERP4US_IDENTITY_DIR=str(identity),
        ERP4US_PROCUREMENT_BUDGET_POLICY_FILE=str(backend / "contracts/examples/procurement/budget-policy-v1.json"),
        ERP4US_EXECUTION_E2E="1",
        ERP4US_PURCHASE_TERMS_E2E="1",
        ERP4US_PREVIEW_BUDGET_APPROVALS="1",
        ERP4US_BUDGET_APPROVAL_E2E="1",
        ERP4US_PREVIEW_PURCHASE_ISSUANCE="1",
        ERP4US_PURCHASE_ISSUANCE_E2E="1",
        ERP4US_PREVIEW_RECEIVING="1",
        ERP4US_PREVIEW_MATERIAL_EVIDENCE_PROOF="1",
    )
    execution.run(["sh", "scripts/init-dev.sh"], env, timeout=30)
    execution.run(["python3", "scripts/preview-identity.py", "prepare-execution", str(identity)], env, timeout=30)
    policy_path = identity / "identity-policy.json"
    policy = json.loads(policy_path.read_text())
    if policy["issuer"] != "https://127.0.0.1:19443/realms/erp4us-execution":
        raise RuntimeError("The browser proof requires the isolated execution issuer")
    # Authorize the buyer's explicit apply only in this throwaway OIDC realm.
    # The ordinary Preview launcher never uses this policy.
    [(actor, buyer_grant)] = [
        (entry["actor_id"], grant)
        for entry in policy["principals"].values()
        for grant in entry["grants"]
        if grant["tenant_id"] == "ddcae139-c1e8-47d2-8b48-349cb6f30ce5"
        and grant["organization_id"] == "3e793fb5-75a7-45f6-8f66-45a58fcec674"
        and "procurement.proposal.terms.write" in grant["permissions"]
        and "procurement.purchase-order.read" in grant["permissions"]
    ]
    buyer_grant["permissions"].append("procurement.purchase-order.confirmation.write")
    policy_path.write_text(json.dumps(policy))
    env["ERP4US_TEST_CONFIRMATION_BUYER"] = actor
    for key, permission in (
        ("ERP4US_MFG_COMPLETER_ACTOR_ID", "manufacturing.production-run.complete"),
        ("ERP4US_SALES_DISPATCHER_ACTOR_ID", "sales.order.dispatch"),
    ):
        [env[key]] = [entry["actor_id"] for entry in policy["principals"].values()
                    if any(permission in grant["permissions"] for grant in entry["grants"])]

    # The upstream overlay requires its scoped execution broker inputs even
    # when only the reservation and plan workers are started.
    credentials = stock_credentials()
    env.update({f"ERP4US_NATS_{name.upper()}": value for name, value in credentials.items()})
    marker = "    # Isolated execution fixture appends its scoped users here."
    config = (backend / "infrastructure/compose/article-nats.conf").read_text()
    before, tail = config.split(marker)
    users = ",\n".join(f"    {json.dumps(user)}" for user in stock_users(credentials))
    broker = work / "execution-nats.conf"
    broker.write_text(before.rstrip() + ",\n" + users + tail)
    broker.chmod(0o444)
    env["ERP4US_EXECUTION_NATS_CONFIG"] = str(broker)
    return env


def preview_environment(backend, execution, env, configured_units, article_search):
    preview = env | {
        "ERP4US_IDENTITY_DIR": str(backend / ".erp4us-preview"),
        "ERP4US_EXECUTION_E2E": "0",
        "ERP4US_PREVIEW_SUPPLIER_QUOTE_PROOF": "1",
    }
    execution.run(["python3", "scripts/preview-identity.py", "prepare"], preview, timeout=30)
    if configured_units:
        policy_path = Path(preview["ERP4US_IDENTITY_DIR"]) / "identity-policy.json"
        policy = json.loads(policy_path.read_text())
        if policy["issuer"] != PREVIEW_ISSUER:
            raise RuntimeError("Configured units require the isolated Preview issuer")
        for marker, permissions in (
            ("master-data.article-pack-rule.write", (
                "master-data.article.read", "master-data.unit.read",
                "master-data.article-unit-roles.read", "master-data.article-unit-roles.write",
            )),
            ("procurement.supplier-quote-draft.write", ("master-data.article-unit-roles.read",)),
        ):
            [grant] = [grant for entry in policy["principals"].values() for grant in entry["grants"]
                       if marker in grant["permissions"]]
            grant["permissions"].extend(permissions)
        if article_search:
            [production] = [
                entry for entry in policy["principals"].values()
                if any("master-data.article.register" in grant["permissions"] for grant in entry["grants"])
            ]
            # A second selectable scope for stale UI context and permission
            # denial, with no Article access or data seeded in that scope.
            production["grants"].append({
                "tenant_id": quote_model.TENANT,
                "organization_id": "2886c61e-85d8-4688-813a-b59c6641f9f8",
                "permissions": ["manufacturing.plan.read"],
            })
        policy_path.write_text(json.dumps(policy), encoding="utf-8")
    return preview


def write_quote_review_override(path):
    # Match the owner proof: Procurement generates its own key on tmpfs.
    # Only the reviewed Preview model can opt in; no key crosses the host.
    path.write_text(json.dumps({"services": {"procurement": {
        "environment": {
            "ERP4US_PROCUREMENT_SUPPLIER_QUOTE_REVIEW_KEY_FILE": "/tmp/quote-review-key",
        },
        "entrypoint": [
            "/bin/sh", "-ec",
            "umask 077; head -c 32 /dev/urandom > /tmp/quote-review-key; "
            "exec /usr/local/bin/procurement serve",
        ],
        "tmpfs": ["/tmp"],
    }}}), encoding="utf-8")


def report_preview_readiness(backend, compose, env):
    # Keep provider logs, environment, keys and HTTP payloads out of CI output.
    for args in (
        ("ps", "--all", "--format", "{{.State}} exit={{.ExitCode}} health={{.Health}}"),
        ("port", "preview-identity", "8443"),
    ):
        command = [*compose, *args]
        if args[0] == "ps":
            command.append("preview-identity")
        try:
            result = subprocess.run(command, cwd=backend, env=env, text=True, timeout=5,
                                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            print(f"Preview identity {args[0]}: {result.stdout.strip() or 'unavailable'}", flush=True)
        except (OSError, subprocess.SubprocessError):
            print(f"Preview identity {args[0]}: unavailable", flush=True)
    certificate = Path(env["ERP4US_IDENTITY_DIR"]) / "provider/localhost.crt"
    try:
        context = ssl.create_default_context(cafile=certificate)
        opener = build_opener(ProxyHandler({}), HTTPSHandler(context=context))
        with opener.open(PREVIEW_ISSUER + "/.well-known/openid-configuration", timeout=5) as response:
            issuer_matches = json.loads(response.read(65536)).get("issuer") == PREVIEW_ISSUER
        outcome = "expected issuer" if issuer_matches else "issuer mismatch"
    except HTTPError as error:
        outcome = f"HTTP {error.code} with fixture certificate"
    except URLError as error:
        outcome = type(error.reason).__name__
    except (OSError, ValueError):
        outcome = "invalid certificate, response or connection"
    print(f"Preview identity TLS discovery: {outcome}", flush=True)


def start_quote_identity(backend, execution, compose, preview, *, isolated_sandbox=False):
    try:
        execution.run([*compose, "up", "--no-build", "--renew-anon-volumes",
                       "-d", "preview-identity"], preview, timeout=180)
        if isolated_sandbox:
            from article_pim import wait_https

            wait_https(Path(preview["ERP4US_IDENTITY_DIR"]), PREVIEW_ISSUER + "/protocol/openid-connect/certs",
                       timeout=IDENTITY_START_TIMEOUT)
        execution.run(["python3", "scripts/preview-identity.py", "configure"], preview, timeout=120)
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
        report_preview_readiness(backend, compose, preview)
        raise


def rehearse_supplier_quote(work, backend, ui, execution, compose, review_compose, preview,
                            configured_units, saved_offers, article_search):
    def run_quote_test(title, env):
        subprocess.run(
            ["npm", "run", "test:e2e", "--", "--workers=1", "--trace=off", "--grep",
             title, "tests/platform-material-allocation.spec.ts"],
            cwd=ui, env=env, check=True, timeout=300,
        )

    start_quote_identity(backend, execution, compose, preview)
    config = json.loads((backend / "ui/public/demo-oidc.json").read_text())
    config["supplierQuoteDrafts"] = True
    browser_config = ui / "public/demo-oidc.json"
    executable = None
    if configured_units:
        # Register EA/CASE in the new phase while the unit codes are still
        # absent, so the browser can look up the assigned unit record IDs.
        execution.run([*review_compose, "up", "--no-build", "--no-deps", "--force-recreate",
                       "-d", "master-data", "procurement"], preview, timeout=180)
        if article_search:
            # Only the reviewed Preview origin can opt in. Measure at the v1
            # checkpoint before the configured-unit and saved-offer fixtures.
            executable = quote_model.build_registry(work, backend, preview)
            browser_config.write_text(json.dumps(config | {
                "workspaceArticleSearch": True,
                "workspaceIntentGateway": True,
            }), encoding="utf-8")
            with quote_model.registry(executable, work, preview) as registry_port:
                run_quote_test("deterministic Workspace Article search", preview | {
                    "ERP4US_QUOTE_REGISTRY_PORT": registry_port,
                })
        browser_config.write_text(json.dumps(config | {
            "articleUnitRoles": True, "supplierQuoteConfiguredUnits": True,
        }), encoding="utf-8")
        run_quote_test("Article browser configuration and configured quote browser", preview | {
            "ERP4US_PREVIEW_CONFIGURED_UNITS_PROOF": "1",
        })
        if saved_offers:
            # The discovery route reopens the existing reservation with the
            # Preview issuer. Keep the execution plan, terms and issued order.
            execution.run([*compose, "up", "--no-build", "--no-deps", "--force-recreate",
                           "-d", "sales", "inventory"], preview, timeout=180)
            if executable is None:
                executable = quote_model.build_registry(work, backend, preview)
            browser_config.write_text(json.dumps(config | {
                "plannedQuoteSelection": True,
                "workspaceIntentGateway": True,
            }), encoding="utf-8")
            with quote_model.registry(executable, work, preview) as registry_port:
                run_quote_test("saved offers in the classic browser and Registry", preview | {
                    "ERP4US_PREVIEW_CONFIGURED_UNITS_PROOF": "1",
                    "ERP4US_QUOTE_REGISTRY_PORT": registry_port,
                })
    browser_config.write_text(json.dumps(config), encoding="utf-8")
    # Switch only the two HTTP owners to the Preview issuer; keep the images,
    # initialized stores and supplier seed from the completed execution phase.
    owners = ["procurement"] if configured_units else ["master-data", "procurement"]
    execution.run([*compose, "up", "--no-build", "--no-deps", "--force-recreate",
                   "-d", *owners], preview, timeout=180)
    run_quote_test("legacy supplier quote", preview)

    # Opt in only for the second browser phase; keep the same Preview realm,
    # seeded stores and owner images. Only Procurement needs to be recreated.
    config["supplierQuoteReviewedSave"] = True
    browser_config.write_text(json.dumps(config), encoding="utf-8")
    execution.run([*review_compose, "up", "--no-build", "--no-deps", "--force-recreate",
                   "-d", "procurement"], preview, timeout=180)
    run_quote_test("reviewed half-up supplier quote", preview | {
        "ERP4US_PREVIEW_QUOTE_COMPOSE": json.dumps(review_compose[1:]),
        "ERP4US_PREVIEW_QUOTE_BACKEND": str(backend),
    })
    if executable is None:
        executable = quote_model.build_registry(work, backend, preview)
    config.update(workspaceIntentGateway=True, supplierQuoteModelAssistance=True)
    browser_config.write_text(json.dumps(config), encoding="utf-8")
    with quote_model.provider() as (model_port, seen):
        with quote_model.registry(executable, work, preview, model_port) as registry_port:
            run_quote_test("model-assisted supplier quote", preview | {
                "ERP4US_QUOTE_REGISTRY_PORT": registry_port,
            })
            expected = [quote_model.WRITE, quote_model.QUOTE, quote_model.QUOTE,
                        quote_model.EXPLICIT, quote_model.EXPLICIT]
            if configured_units:
                # Exercise only the configured review path in the handoff.
                config["supplierQuoteReviewedSave"] = False
                config["supplierQuoteConfiguredUnits"] = True
                browser_config.write_text(json.dumps(config), encoding="utf-8")
                run_quote_test("configured quote model handoff", preview | {
                    "ERP4US_PREVIEW_CONFIGURED_UNITS_PROOF": "1",
                    "ERP4US_QUOTE_REGISTRY_PORT": registry_port,
                })
                expected.append(quote_model.EXPLICIT)
        if seen != expected:
            raise RuntimeError("The quote model received unexpected requests or missed an allowed request")


def require_unused_project(backend, env):
    # Cleanup removes the project's volumes and local source images.
    project = env["COMPOSE_PROJECT_NAME"]
    label = f"label=com.docker.compose.project={project}"
    listings = (
        ("container", "ls", "--all", "--filter", label),
        ("network", "ls", "--filter", label),
        ("volume", "ls", "--filter", label),
        ("image", "ls", "--filter", f"reference={project}-*"),
    )
    for listing in listings:
        if subprocess.check_output(["docker", *listing, "--quiet"], cwd=backend,
                                   env=env, text=True, timeout=30).strip():
            raise RuntimeError(f"Compose project {project} already has {listing[0]} resources")


def clean_project(backend, execution, compose, env):
    try:
        execution.run([*compose, "down", "--volumes", "--remove-orphans"], env, timeout=180)
    finally:
        images = subprocess.check_output(
            ["docker", "image", "ls", "--filter", f"reference={env['COMPOSE_PROJECT_NAME']}-*",
             "--format", "{{.Repository}}:{{.Tag}}"], env=env, text=True, timeout=30,
        ).splitlines()
        if images:
            execution.run(["docker", "image", "rm", *images], env, timeout=60)


def install_browser(ui, env, *, install_system_deps=True):
    commands = [(("ci",), 300), (("run", "typecheck:tests"), 90)]
    if install_system_deps:
        # Give slow APT mirrors a separate budget from the browser download.
        commands.append((("exec", "--", "playwright", "install-deps", "chromium"), 600))
    commands.append((("exec", "--", "playwright", "install", "chromium"), 300))
    for args, timeout in commands:
        subprocess.run(["npm", *args], cwd=ui, env=env, check=True, timeout=timeout)


def rehearse_company_catalogs(work, backend, check_config, use_qualified_identity, counts,
                              company_reference, development, company_history=None,
                              workspace_artifacts=None, serve=False, quotations=0, source_extension=None,
                              isolated_sandbox=False, bounded_build=False):
    total, customers, suppliers = counts
    history_profiles = (novamotion_v2.SOURCE_HISTORY_PROFILES if workspace_artifacts
                        else novamotion_v2.HISTORY_PROFILES)
    sys.path.insert(0, str(backend / "tests/integration"))
    import execution_browser as execution

    env = disposable_environment(work) | execution.PORTS | {
        "ERP4US_IDENTITY_DIR": str(backend / ".erp4us-preview"),
    }
    execution.run(["sh", "scripts/init-dev.sh"], env, timeout=30)
    execution.run(["python3", "scripts/preview-identity.py", "prepare"], env, timeout=30)
    manifest = novamotion_v2.prepare_memberships(
        backend, Path(env["ERP4US_IDENTITY_DIR"]), PREVIEW_ISSUER, company_reference,
        company_history=company_history is not None, source_workspace=workspace_artifacts is not None,
    )
    https_identity = work / "manual-draft-identity"
    ui = None
    if source_extension:
        ui = checkout(work, "erp4us-ui", source_extension.ui_revision)
        env = source_extension.prepare(work, backend, ui, https_identity, manifest, env)
    if bounded_build:
        from source_workspace_https import ANGULAR_BUILD_ENV, bound_source_builds

        bound_source_builds(backend, ui, shortage_inbox=source_extension.shortage_inbox)
        env.update(ANGULAR_BUILD_ENV)
    https_env = env | {"ERP4US_IDENTITY_DIR": str(https_identity)}
    if workspace_artifacts is None:
        novamotion_v2.prepare_https_identity(backend, https_identity)
        novamotion_v2.prepare_memberships(
            backend, https_identity, novamotion_v2.HTTPS_ISSUER, manual_draft=True,
        )
    https_overlay = ["-f", str(HERE / "compose.manual-draft.yaml")]
    synthetic_identity = work / "catalog-seed-identity"
    seed_env = env | {
        "ERP4US_IDENTITY_DIR": str(synthetic_identity),
        "ERP4US_TEST_IDENTITY_DIR": str(synthetic_identity),
        "ERP4US_TEST_ENV_FILE": env["ERP4US_ENV_FILE"],
        "ERP4US_TEST_NOVAMOTION_V2": "1",
    }
    compose = ["docker", "compose"] if shutil.which("docker") else ["docker-compose"]
    compose += ["--env-file", env["ERP4US_ENV_FILE"], "-f", "compose.yaml",
                "-f", "compose.delivery.yaml", "-f", "compose.manufacturing.yaml",
                "-f", "compose.procurement.yaml", "-f", "compose.preview-identity.yaml"]
    if workspace_artifacts is None:
        compose += ["-f", "tests/integration/compose.novamotion-v2.yaml"]
    else:
        # The newer owner's v2 overlay also configures Inventory workers.
        # This catalog/history run only needs Procurement's local review key.
        review_override = work / "quote-review.yaml"
        write_quote_review_override(review_override)
        compose += ["-f", str(review_override), "-f", "compose.inventory.yaml",
                     "-f", "tests/integration/compose.order-admission.yaml",
                     "-f", str(HERE / "compose.source-inventory.yaml")]
    if source_extension:
        for overlay in source_extension.store_overlays:
            compose += ["-f", str(overlay)]
        if source_extension.documents:
            compose += ["-f", "compose.procurement-approvals.yaml"]
    reference = None
    if company_reference:
        compose += ["-f", "compose.sales.yaml"]
        reference = {
            "prefix": novamotion_v2.REFERENCE_COMPANY,
            "manufacturing": f"http://127.0.0.1:{env['ERP4US_MANUFACTURING_PORT']}",
            "sales": f"http://127.0.0.1:{env['ERP4US_SALES_PORT']}",
        }
    override = work / "identity-image.yaml"
    if not use_qualified_identity:
        override.write_text(
            "services:\n  preview-identity:\n    image: ${COMPOSE_PROJECT_NAME}-identity\n",
            encoding="utf-8",
        )
        compose += ["-f", str(override)]
    execution.run([*compose, "config", "--quiet"], env, timeout=30)
    extension_compose = None
    if source_extension:
        extension_compose = source_extension.https_model(compose, ui)
        https_model = source_extension.check_networks(extension_compose, https_env, cwd=backend)
    if use_qualified_identity and isolated_sandbox:
        write_qualified_identity_override(work, env, override)
        compose += ["-f", str(override)]
        extension_compose += ["-f", str(override)]
    sandbox = None
    seed_compose = compose
    if isolated_sandbox:
        from source_workspace_https import compose_model, report_runner_requirements

        sandbox = SandboxWorkspace(work, env)
        seed_compose, seed_ports, seed_fixtures = sandbox.render(
            compose, "seed", compose_model(compose, seed_env, backend, include_profiles=True), seed_env,
        )
        compose, _, preview_fixtures = sandbox.render(
            compose, "catalog", compose_model(compose, env, backend, include_profiles=True), env,
        )
        https_model = compose_model(extension_compose, https_env, backend, include_profiles=True)
        extension_compose, https_ports, https_fixtures = sandbox.render(
            extension_compose, "https", https_model, https_env,
        )
    if check_config:
        if source_extension and source_extension.documents and source_extension.model_routing:
            from source_workspace_https import compose_model, report_runner_requirements

            report_runner_requirements(
                "synthetic seed", compose_model(seed_compose, seed_env, backend, include_profiles=isolated_sandbox),
            )
            report_runner_requirements(
                "Keycloak catalog/history", compose_model(compose, env, backend, include_profiles=isolated_sandbox),
            )
            report_runner_requirements("joined HTTPS", https_model)
            print("Compose models validated; Docker daemon capabilities and live rehearsal not tested.")
        else:
            execution.run([*compose, "config", "--quiet"], seed_env, timeout=30)
            if workspace_artifacts is None:
                execution.run([*compose, *https_overlay, "config", "--quiet"], https_env, timeout=30)
        return
    if source_extension and env["COMPOSE_PROJECT_NAME"] in ("erp4us", "erp4us-preview"):
        raise RuntimeError("Use a disposable Compose project for the source Workspace HTTPS rehearsal")
    require_unused_project(backend, env)
    ports = [4200, 9443, int(env["ERP4US_PORT"]), int(env["ERP4US_PROCUREMENT_PORT"])]
    if workspace_artifacts is None or source_extension:
        ports.append(novamotion_v2.WORKSPACE_HTTPS_PORT)
    if reference:
        ports += [int(env["ERP4US_MANUFACTURING_PORT"]), int(env["ERP4US_SALES_PORT"])]
    if workspace_artifacts:
        ports.append(int(env["ERP4US_INVENTORY_PORT"]))
    for port in ports:
        with socket.socket() as probe:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            probe.bind(("127.0.0.1", port))
            probe.listen(1)

    if ui is None:
        ui = checkout(work, "erp4us-ui", SOURCE_WORKSPACE_UI if workspace_artifacts else novamotion_v2.UI)
    shutil.copyfile(HERE / "company-catalogs.ts", ui / "tests/platform-company-catalogs.spec.ts")
    shutil.copyfile(HERE / "company-history.ts", ui / "tests/platform-company-history.ts")
    shutil.copyfile(HERE / "quotation-history.ts", ui / "tests/platform-quotation-history.ts")
    shutil.copyfile(HERE / "source-workspace.ts", ui / "tests/platform-source-workspace.ts")
    shutil.copyfile(HERE / "located-history.ts", ui / "tests/platform-located-history.ts")
    if source_extension:
        source_extension.prepare_browser(ui)
    if workspace_artifacts is None:
        shutil.copyfile(HERE / "manual-draft.playwright.ts", ui / "playwright.manual-draft.ts")
        shutil.copyfile(HERE / "quote-model-proxy.cjs", ui / "platform-quote-model-proxy.cjs")
        with (ui / "proxy.cjs").open("a", encoding="utf-8") as output:
            output.write("\nmodule.exports = { ...require('./platform-quote-model-proxy.cjs'), ...module.exports };\n")

    install_browser(ui, env, install_system_deps=not isolated_sandbox)
    if use_qualified_identity and not isolated_sandbox:
        write_qualified_identity_override(work, env, override)
        compose += ["-f", str(override)]
        seed_compose = compose
        if extension_compose is not None:
            extension_compose += ["-f", str(override)]
    https_compose = [*compose, *https_overlay]
    transports = ExitStack()
    sandbox_https_started = False
    preview_jwks = Path(env["ERP4US_IDENTITY_DIR"]) / "issuer-jwks.json"
    try:
        if not use_qualified_identity:
            execution.run([*compose, "build", "preview-identity"], env, timeout=900)
        execution.run(["python3", "tests/integration/identity_fixture.py"], seed_env, timeout=30)
        catalog_services = ["master-data", "procurement"]
        if workspace_artifacts is not None:
            catalog_services.append("manufacturing")
        reference_services = ["sales", "inventory"] if workspace_artifacts else ["manufacturing", "sales"]
        build = "--build"
        if bounded_build:
            # One build at a time, before starting Keycloak, Mongo or Chromium.
            for service in (*catalog_services, *reference_services):
                execution.run([*seed_compose, "build", service], seed_env, timeout=2400)
            build = "--no-build"
        if sandbox:
            sandbox.stage(seed_fixtures, seed_env, pending=(preview_jwks,))
            transports.enter_context(forward_loopback(seed_compose, seed_ports, seed_env))
        # Use the owners' synthetic writers before switching to real OIDC.
        execution.run([*seed_compose, "up", build, "--wait", "--wait-timeout", "90",
                       *catalog_services], seed_env, timeout=1500 if workspace_artifacts else 1200)
        seed = novamotion_v2.seed_command(seed_compose, total, customers, suppliers)
        started = monotonic()
        execution.run(seed, seed_env, timeout=420)
        print(f"NovaMotion v2 initial catalog seed ({total} Articles, {customers} "
              f"customers, {suppliers} suppliers): {monotonic() - started:.2f}s "
              "Compose wall time", flush=True)
        quote_samples = novamotion_v2.seed_supplier_quotes(
            backend, manifest, seed_env, min(novamotion_v2.QUOTES_PER_COMPANY, total // 6),
        )
        if workspace_artifacts is not None:
            novamotion_v2.seed_bom_explorer(backend, seed_env)
        if source_extension and source_extension.documents:
            import source_documents

            execution.run([*seed_compose, "run", "--rm", "-T", "--no-deps", "master-data-seed"],
                          seed_env, timeout=60)
            source_documents.seed_purchase(work, backend, seed_compose, seed_env)
        # Replace the write-capable synthetic issuer, retaining the same Mongo
        # volume. Reference commands, when requested, use only real Keycloak.
        if sandbox:
            sandbox.stage(preview_fixtures, env, pending=(preview_jwks,))
        start_quote_identity(backend, execution, compose, env, isolated_sandbox=isolated_sandbox)
        if sandbox:
            sandbox.stage(preview_fixtures, env)
            # Browser seed replays must use the active issuer's resolved model.
            seed = novamotion_v2.seed_command(compose, total, customers, suppliers)
        execution.run([*compose, "up", "--no-build", "--wait", "--wait-timeout", "90",
                       *catalog_services], env, timeout=180)
        if reference:
            execution.run([*compose, "up", build, "--wait", "--wait-timeout", "90",
                           *reference_services],
                          env, timeout=1500 if workspace_artifacts else 1200)
        located = None
        if workspace_artifacts:
            owner_manifest = json.loads(manifest.read_text(encoding="utf-8"))
            [automation] = [company for company in owner_manifest["companies"]
                            if company["prefix"] == novamotion_v2.REFERENCE_COMPANY]
            located = {
                "inventory": f"http://127.0.0.1:{env['ERP4US_INVENTORY_PORT']}",
                "legacyOrganization": novamotion_v2.LEGACY_ORGANIZATION,
                "legacyWarehouse": novamotion_v2.LEGACY_WAREHOUSE,
                "automationWarehouse": novamotion_v2.AUTOMATION_WAREHOUSE,
            }
            run_seed = [*compose, "run", "--rm", "-T", "--no-deps"]
            started = monotonic()
            if not (source_extension and source_extension.documents):
                execution.run([*run_seed, "master-data-seed"], env, timeout=60)
            for command in (
                ["-e", "ERP4US_NOVAMOTION_PROFILE=v1", "master-data-catalog-seed"],
                ["manufacturing-seed"],
                ["inventory-seed", "provision-warehouse"],
                ["inventory-seed"],
                ["-e", "ERP4US_INVENTORY_AUTOMATION_PROOF=1",
                 "-e", f"INVENTORY_TENANT_ID={owner_manifest['tenant']}",
                 "-e", f"INVENTORY_ORGANIZATION_ID={automation['organization']}",
                 "-e", f"INVENTORY_WAREHOUSE_ID={located['automationWarehouse']}", "inventory-seed"],
            ):
                execution.run([*run_seed, *command], env, timeout=60)
            print(f"NovaMotion located owner fixture seed: {monotonic() - started:.2f}s", flush=True)
        config = json.loads((backend / "ui/public/demo-oidc.json").read_text(encoding="utf-8"))
        config["workspaceArticleSearch"] = True
        if workspace_artifacts is None:
            config["workspaceIntentGateway"] = True
        (ui / "public/demo-oidc.json").write_text(json.dumps(config), encoding="utf-8")

        def verify_catalogs(**browser_env):
            subprocess.run(
                ["npm", "run", "test:e2e", "--", "--workers=1", "--trace=off", "--grep",
                 "NovaMotion v2 company catalogs", "tests/platform-company-catalogs.spec.ts"],
                cwd=ui, env=env | {
                    **browser_env,
                    "ERP4US_COMPANY_CATALOGS": json.dumps({
                        "manifest": str(manifest), "backend": str(backend), "compose": compose,
                         "total": total, "seed": seed, "customers": customers, "suppliers": suppliers,
                         "development": development,
                         "procurement": f"http://127.0.0.1:{env['ERP4US_PROCUREMENT_PORT']}",
                         "quoteSamples": quote_samples,
                         "reference": reference,
                          "history": history_profiles.get(company_history),
                         "quotations": quotations,
                         "workspaceArtifacts": str(workspace_artifacts) if workspace_artifacts else None,
                         "located": located,
                         "isolatedSandbox": isolated_sandbox,
                         "combinedSalesDirectory": (
                             source_extension.combined_sales_directory if source_extension else False
                         ),
                     }),
                 }, check=True, timeout=1800 if company_history == "rich" else 960,
            )
        if workspace_artifacts is None:
            executable = quote_model.build_registry(work, backend, env)
            with quote_model.registry(executable, work, env) as registry_port:
                verify_catalogs(ERP4US_QUOTE_REGISTRY_PORT=registry_port)
            rehearse_manual_draft_bookmark(ui, execution, https_compose, https_env, manifest)
        else:
            verify_catalogs()
            if source_extension:
                # Replace the loopback-HTTP/owner-port network and issuer while
                # retaining the stores used by the quick catalog and history.
                transports.close()
                execution.run([*compose, "down", "--remove-orphans"], env, timeout=180)
                stage_late_fixtures = None
                if sandbox:
                    sandbox_https_started = True
                    sandbox.stage(https_fixtures, https_env,
                                  pending=(https_identity / "issuer-jwks.json", work / "s3-key"))
                    transports.enter_context(forward_loopback(extension_compose, https_ports, https_env))
                    stage_late_fixtures = lambda: sandbox.stage(https_fixtures, https_env)
                source_extension.rehearse(work, backend, ui, execution, extension_compose,
                                          https_env, workspace_artifacts, serve,
                                          stage_late_fixtures=stage_late_fixtures)
            elif serve:
                print("Workspace: http://127.0.0.1:4200/local-access (Ctrl-C to tear down). "
                      f"Disposable Preview login file: {env['ERP4US_IDENTITY_DIR']}/credentials.json",
                      flush=True)
                try:
                    subprocess.run(["npm", "start", "--", "--host", "127.0.0.1"],
                                   cwd=ui, env=env, check=True)
                except KeyboardInterrupt:
                    pass
    finally:
        try:
            transports.close()
            if sandbox_https_started:
                execution.run([*extension_compose, "down", "--volumes", "--remove-orphans"],
                              https_env, timeout=180)
            elif workspace_artifacts is None:
                execution.run([*https_compose, "down", "--volumes", "--remove-orphans"],
                              https_env, timeout=180)
        finally:
            # The original Keycloak volume is no longer mounted in the HTTPS
            # model. Tear down the original model to remove that volume too.
            clean_project(backend, execution, compose, env)


def rehearse_manual_draft_bookmark(ui, execution, compose, env, manifest):
    # Keep the owner stores; change only the local identity fixture and the
    # Workspace origin. The pinned HTTPS profile disallows loopback feature flags.
    execution.run([*compose, "up", "--no-build", "-d", "preview-identity"], env, timeout=180)
    identity = Path(env["ERP4US_IDENTITY_DIR"])
    jwks = identity / "issuer-jwks.json"
    execution.run(
        ["curl", "--silent", "--show-error", "--fail", "--noproxy", "*",
         "--cacert", str(identity / "provider/localhost.crt"),
         "--resolve", "login.novamotion.localhost:9443:127.0.0.1",
         "--connect-timeout", "3", "--max-time", "5", "--retry", "25", "--retry-all-errors",
         "--retry-delay", "2", "--retry-max-time", "90", "--output", str(jwks),
         novamotion_v2.HTTPS_ISSUER + "/protocol/openid-connect/certs"],
        env, timeout=100,
    )
    jwks.chmod(0o644)
    execution.run([*compose, "up", "--no-build", "--wait", "--wait-timeout", "90",
                   "master-data", "procurement"], env, timeout=180)
    (ui / "public/demo-oidc.json").write_text(json.dumps({
        "workspaceOrigin": novamotion_v2.WORKSPACE_ORIGIN,
        "issuer": novamotion_v2.HTTPS_ISSUER,
        "clientId": "erp4us-workspace",
    }), encoding="utf-8")
    subprocess.run(
        ["npm", "run", "test:e2e", "--", "--config=playwright.manual-draft.ts",
         "--workers=1", "--trace=off", "--grep", "owner-saved manual purchase draft bookmark",
         "tests/platform-company-catalogs.spec.ts"],
        cwd=ui, env=env | {
            "ERP4US_CATALOG_WORKSPACE_ORIGIN": novamotion_v2.WORKSPACE_ORIGIN,
            "ERP4US_CATALOG_ISSUER": novamotion_v2.HTTPS_ISSUER,
            "ERP4US_MANUAL_DRAFT_BOOKMARK": json.dumps({
                "manifest": str(manifest),
                "procurement": f"http://127.0.0.1:{env['ERP4US_PROCUREMENT_PORT']}",
                "prefix": novamotion_v2.MANUAL_DRAFT_COMPANY,
            }),
        }, check=True, timeout=240,
    )


def rehearse(work, backend, ui, check_config, use_qualified_identity, supplier_quote,
             identity_transition_only, configured_units, saved_offers, seed_profile=None,
             article_search=False):
    sys.path.insert(0, str(backend / "tests/integration"))
    import execution_browser as execution
    from fixture_stock_broker import stock_credentials, stock_users

    if not check_config:
        execution.fresh_ports()
        if supplier_quote:
            for port in (4200, 9443):
                with socket.socket() as probe:
                    probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                    probe.bind(("127.0.0.1", port))
                    probe.listen(1)
    env = execution_environment(work, backend, execution, stock_credentials, stock_users)
    if saved_offers:
        env["ERP4US_SAVED_OFFERS_SELECTION"] = str(work / "saved-offers-selection.json")
    base = ["docker", "compose"]
    if check_config and not shutil.which("docker"):
        base = ["docker-compose"]
    base += ["--env-file", env["ERP4US_ENV_FILE"]]
    compose = base.copy()
    for path in execution.FILES:
        compose += ["-f", path]
    execution.run([*compose, "config", "--quiet"], env, timeout=30)
    if supplier_quote:
        preview = preview_environment(backend, execution, env, configured_units, article_search)
        quote_compose = base.copy()
        for path in execution.FILES:
            if path != EXECUTION_OVERLAY:
                quote_compose += ["-f", path]
    override = work / "identity-image.yaml"
    if use_qualified_identity:
        write_qualified_identity_override(work, env, override)
        compose += ["-f", str(override)]
        execution.run([*compose, "config", "--quiet"], env, timeout=30)
    elif supplier_quote:
        override.write_text(
            "services:\n  preview-identity:\n"
            "    image: ${COMPOSE_PROJECT_NAME}-identity\n"
            "    build: !reset null\n",
            encoding="utf-8",
        )
    if supplier_quote:
        # The Preview realm has its own import and signing keys. Do not mount
        # the execution realm's H2 store under it. The attached anonymous
        # volume is removed by the existing project down --volumes.
        storage = work / "quote-identity-storage.yaml"
        storage.write_text(
            "services:\n  preview-identity:\n    volumes:\n      - /opt/keycloak/data\n",
            encoding="utf-8",
        )
        quote_compose += ["-f", str(override), "-f", str(storage)]
        execution.run([*quote_compose, "config", "--quiet"], preview, timeout=30)
        review = work / "quote-review.json"
        write_quote_review_override(review)
        review_compose = [*quote_compose, "-f", str(review)]
        execution.run([*review_compose, "config", "--quiet"], preview, timeout=30)
    if check_config:
        return
    require_unused_project(backend, env)
    if seed_profile is not None:
        env["ERP4US_SEED_DATASET"] = json.dumps({
            "profile": seed_profile,
            "backend": str(backend),
            "compose": compose,
            "seeds": [*SEED_SERVICES, "master-data-catalog-seed"],
        })

    def npm(*args, timeout):
        subprocess.run(["npm", *args], cwd=ui, env=env, check=True, timeout=timeout)

    if not identity_transition_only:
        install_browser(ui, env)
    try:
        build = "--no-build" if use_qualified_identity else "--build"
        execution.run([*compose, "up", build, "-d", "preview-identity"], env, timeout=900)
        execution.run(["python3", "scripts/preview-identity.py", "configure-execution",
                       env["ERP4US_IDENTITY_DIR"]], env, timeout=120)
        if identity_transition_only:
            start_quote_identity(backend, execution, quote_compose, preview)
            print("Execution and Preview OIDC readiness passed", flush=True)
            return
        # The worker dependencies share the delivery image built by delivery-init.
        execution.run([*compose, "up", "--build", "-d", "master-data", "manufacturing",
                       "sales", "sales-relay", "inventory", "procurement", "delivery-init"],
                      env, timeout=2400)
        # With a dataset profile, the browser probe reads live owner state
        # between the two seed passes before creating the first order.
        if seed_profile is None:
            for seed in SEED_SERVICES:
                execution.run([*compose, "run", "--rm", "-T", seed], env, timeout=120)
        workers = ("inventory-worker", "inventory-plan-relay", "procurement-worker")
        worker_images = subprocess.check_output(
            [*compose, "config", "--images", *workers], cwd=backend, env=env, text=True, timeout=30,
        ).splitlines()
        local_images = sorted({image for image in worker_images
                               if image.startswith(f"{env['COMPOSE_PROJECT_NAME']}-")})
        execution.run(["docker", "image", "inspect", "--format", "{{.RepoTags}}", *local_images],
                      env, timeout=30)
        execution.run([*compose, "up", "--no-build", "-d", *workers], env, timeout=180)
        if seed_profile is not None:
            execution.run([*compose, "up", "--no-build", "-d", "manufacturing-completion-relay",
                           "inventory-production-worker", "sales-dispatch-relay", "inventory-dispatch-worker",
                           "inventory-dispatch-result-relay", "sales-dispatch-result-worker"], env, timeout=240)
        npm("run", "test:e2e", "--", "--workers=1", "--trace=off", "--grep",
             "production user saves and confirms a priced order",
             "tests/platform-material-allocation.spec.ts", timeout=540)
        if seed_profile is not None:
            execution.reconcile_inventory(compose, env)
        if supplier_quote:
            rehearse_supplier_quote(work, backend, ui, execution, quote_compose, review_compose,
                                    preview, configured_units, saved_offers, article_search)
    finally:
        clean_project(backend, execution, compose, env)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check-config", action="store_true", help="render the pinned Compose model only")
    mode.add_argument("--qualified-identity", action="store_true", help="use the qualified identity digest")
    parser.add_argument("--supplier-quote", action="store_true",
                        help="also prove the synthetic WP1 quote flow at its exact owner revisions")
    parser.add_argument("--configured-units", action="store_true",
                        help="also prove Article configuration and the configured quote browser")
    parser.add_argument("--saved-offers", action="store_true",
                        help="also compare planned-line discovery in the browser and Registry")
    parser.add_argument("--identity-transition-only", action="store_true",
                        help="exercise the two WP1 issuers without building owners or running the browser")
    parser.add_argument("--seed-profile", type=Path,
                        help="rehearse a versioned owner seed and its expected counts in the saved-offers stack")
    parser.add_argument("--article-search", action="store_true",
                        help="join live deterministic Workspace search to the NovaMotion seed")
    catalog = parser.add_mutually_exclusive_group()
    catalog.add_argument("--company-catalogs", nargs="?", const=novamotion_v2.DEFAULT_ARTICLES,
                         type=novamotion_v2.article_count, metavar="6..10000",
                         help="run the standalone v2 catalog and quote proof (default: 120 Articles)")
    catalog.add_argument("--company-profile", choices=novamotion_v2.DEVELOPMENT_PROFILES,
                         help="run a bilingual v2 development fixture (quick or rich)")
    catalog.add_argument("--source-workspace", type=Path, metavar="SCREENSHOT_DIR",
                          help="rehearse search, BOM Explorer and linked history on the pinned source Workspace")
    parser.add_argument("--model-routing", action="store_true",
                        help="also rehearse editable loopback model routing on the quick source Workspace")
    parser.add_argument("--article-documents", action="store_true",
                        help="also rehearse Article PDFs and linked supplier evidence in the HTTPS Workspace")
    parser.add_argument("--partial-fulfillment", action="store_true",
                        help="include the partial-delivery reference in the quick joined HTTPS Workspace")
    parser.add_argument("--shortage-inbox", action="store_true",
                        help="include verified company names and the shortage inbox in the quick joined HTTPS Workspace")
    parser.add_argument("--managed-kanban", action="store_true",
                        help="include managed Kanban replenishment in the quick joined HTTPS Workspace")
    parser.add_argument("--isolated-sandbox", action="store_true",
                        help="stage joined fixtures in volumes and forward loopback without Docker port publication")
    parser.add_argument("--bounded-build", action="store_true",
                        help="build joined owners serially and limit Rust and Angular build workers")
    parser.add_argument("--serve", action="store_true",
                        help="keep the source Workspace running on loopback after readback")
    parser.add_argument("--quotation-history", choices=("quick", "rich"),
                        help="convert two (default) or all eligible source Workspace history orders from quotes")
    parser.add_argument("--company-reference", action="store_true",
                        help="also author one v2 BOM and verify the priced Sales order and requirements")
    parser.add_argument("--company-history", nargs="?", const="quick",
                        choices=novamotion_v2.HISTORY_PROFILES,
                        help="also rehearse linked v2 business history (quick by default)")
    args = parser.parse_args()
    source_extension = None
    if args.partial_fulfillment and not (args.article_documents and args.model_routing):
        parser.error("--partial-fulfillment requires both --article-documents and --model-routing")
    if args.shortage_inbox and not (args.article_documents and args.model_routing):
        parser.error("--shortage-inbox requires both --article-documents and --model-routing")
    if args.managed_kanban and not (args.article_documents and args.model_routing):
        parser.error("--managed-kanban requires both --article-documents and --model-routing")
    if args.isolated_sandbox and not (args.article_documents and args.model_routing):
        parser.error("--isolated-sandbox requires both --article-documents and --model-routing")
    if args.bounded_build and not (args.article_documents and args.model_routing):
        parser.error("--bounded-build requires both --article-documents and --model-routing")
    if args.model_routing or args.article_documents:
        if args.source_workspace is None or "rich" in (
            args.company_history, args.quotation_history, args.company_profile,
        ):
            option = "--article-documents" if args.article_documents else "--model-routing"
            parser.error(f"{option} requires the quick --source-workspace")
        from source_workspace_https import SourceWorkspaceHttps

        source_extension = SourceWorkspaceHttps(documents=args.article_documents, model_routing=args.model_routing,
                                                partial_fulfillment=args.partial_fulfillment,
                                                shortage_inbox=args.shortage_inbox, managed_kanban=args.managed_kanban)
    if args.serve and (args.source_workspace is None or args.check_config):
        parser.error("--serve requires a live --source-workspace rehearsal")
    workspace_artifacts = None
    quotations = 0
    if args.quotation_history and args.source_workspace is None:
        parser.error("--quotation-history requires --source-workspace")
    if args.source_workspace is not None:
        # An explicit rich quotation request already implies the rich Sales batch.
        args.company_history = args.company_history or args.quotation_history or "quick"
        workspace_artifacts = args.source_workspace.resolve()
        quotations = 2
        if args.quotation_history == "rich":
            if args.company_history != "rich":
                parser.error("--quotation-history rich requires rich company history")
            quotations = novamotion_v2.SOURCE_HISTORY_PROFILES["rich"][0] - 1
    if args.company_history:
        if args.company_catalogs is not None:
            parser.error("--company-history uses --company-profile, not --company-catalogs")
        args.company_profile = args.company_profile or args.company_history
        if args.company_history == "rich" and args.company_profile != "rich":
            parser.error("rich history requires the rich catalog")
        args.company_reference = True
    counts = None
    if args.company_profile:
        counts = novamotion_v2.DEVELOPMENT_PROFILES[args.company_profile]
    elif args.company_catalogs is not None:
        counts = (args.company_catalogs, novamotion_v2.CUSTOMERS, novamotion_v2.SUPPLIERS)
    if counts is not None and any((
        args.supplier_quote, args.configured_units, args.saved_offers, args.identity_transition_only,
        args.seed_profile, args.article_search,
    )):
        parser.error("v2 company catalogs run separately from the v1 execution/quote profiles")
    if args.company_reference and (counts is None or counts[0] < 7):
        parser.error("--company-reference requires a v2 company catalog with at least 7 Articles")
    if args.identity_transition_only and not (args.supplier_quote and args.qualified_identity):
        parser.error("--identity-transition-only requires --supplier-quote and --qualified-identity")
    if args.configured_units and not args.supplier_quote:
        parser.error("--configured-units requires --supplier-quote")
    if args.saved_offers and (not args.configured_units or args.identity_transition_only):
        parser.error("--saved-offers requires --configured-units and the full browser rehearsal")
    if args.article_search and args.seed_profile is None:
        parser.error("--article-search requires --seed-profile")
    seed_profile = None
    if args.seed_profile is not None:
        if not args.saved_offers:
            parser.error("--seed-profile requires --saved-offers")
        try:
            seed_profile = load_seed_profile(args.seed_profile)
        except (OSError, ValueError) as error:
            parser.error(f"{args.seed_profile}: {error}")
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    with TemporaryDirectory(prefix="erp4us-allocation-") as directory:
        work = Path(directory)
        if counts is not None:
            backend_pin = SOURCE_WORKSPACE_BACKEND if workspace_artifacts else novamotion_v2.BACKEND
            backend = checkout(work, "erp4us", source_extension.backend_revision if source_extension else backend_pin)
            if args.company_profile:
                print(f"NovaMotion development profile: {args.company_profile}", flush=True)
                novamotion_v2.apply_development_catalog(backend)
            rehearse_company_catalogs(work, backend, args.check_config, args.qualified_identity,
                                       counts, args.company_reference, args.company_profile,
                                       args.company_history, workspace_artifacts, args.serve, quotations,
                                       source_extension, isolated_sandbox=args.isolated_sandbox,
                                       bounded_build=args.bounded_build)
            return
        backend_pin, ui_pin = BACKEND, UI
        if args.article_search:
            backend_pin, ui_pin = ARTICLE_SEARCH_BACKEND, ARTICLE_SEARCH_UI
        elif args.saved_offers:
            backend_pin, ui_pin = SAVED_OFFERS_BACKEND, SAVED_OFFERS_UI
        elif args.configured_units:
            backend_pin, ui_pin = CONFIGURED_UNITS_BACKEND, CONFIGURED_UNITS_UI
        elif args.supplier_quote:
            backend_pin, ui_pin = QUOTE_BACKEND, QUOTE_UI
        backend = checkout(work, "erp4us", backend_pin)
        ui = None
        if not args.identity_transition_only:
            ui = checkout(work, "erp4us-ui", ui_pin)
            prepare_spec(ui, backend, args.supplier_quote, args.configured_units, args.saved_offers,
                         seed_profile, args.article_search)
        rehearse(work, backend, ui, args.check_config, args.qualified_identity, args.supplier_quote,
                 args.identity_transition_only, args.configured_units, args.saved_offers, seed_profile,
                 args.article_search)


if __name__ == "__main__":
    main()
