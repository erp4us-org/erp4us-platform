#!/usr/bin/env python3
"""Rehearse the NovaMotion classified catalog, assignment and authoring in disposable Compose."""

import argparse
import json
from pathlib import Path
import shutil
import signal
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory

from material_allocation import (
    HERE, PREVIEW_ISSUER, clean_project, disposable_environment,
    install_browser, require_unused_project,
)
from material_allocation import start_quote_identity as start_preview_identity
from qualified_identity import write_qualified_identity_override
from source_checkout import checkout

sys.path.insert(0, str(HERE.parent))
from alpha3_candidate import SEED
from alpha3_demo_grants import render_principal


# Workspace #228's pinned Article lane uses this same Backend #492 owner.
BACKEND = "7269a058bfb1c5b594832034c6e101782b6b02d4"
UI = "dc737912ee055d4a371c11346b4478b9efd272bb"
NOVA_SCOPE = ("ddcae139-c1e8-47d2-8b48-349cb6f30ce5", "3e793fb5-75a7-45f6-8f66-45a58fcec674")
ARTICLE_READ = "master-data.article.read"
CLASSIFICATION_READ = "master-data.classification.read"
CLASSIFICATION_ASSIGN = "master-data.classification.assign"
CLASSIFICATION_DEFINE = "master-data.classification.define"


def grant_rehearsal_actors(identity):
    policy_path = identity / "identity-policy.json"
    policy = json.loads(policy_path.read_text(encoding="utf-8"))
    if policy["issuer"] != PREVIEW_ISSUER:
        raise RuntimeError("Classification rehearsal requires the isolated Preview issuer")
    for subject, permissions in (
        ("142a290f-4bbc-438e-aefe-e3697a8bcd16", [ARTICLE_READ, CLASSIFICATION_READ]),
        ("154474cf-c105-473e-9843-38dd023d8a39", [ARTICLE_READ]),
        ("bcd39949-bac3-4fdb-ae0c-18af79e2b9d1",
         [ARTICLE_READ, CLASSIFICATION_READ, CLASSIFICATION_ASSIGN, CLASSIFICATION_DEFINE]),
    ):
        policy["principals"][subject]["grants"] = [{
            "tenant_id": NOVA_SCOPE[0], "organization_id": NOVA_SCOPE[1],
            "permissions": permissions,
        }]
    policy_path.write_text(json.dumps(policy), encoding="utf-8")


def seed_and_replay(backend, execution, compose, env, demo):
    execution.run(["python3", "-B", "tests/integration/identity_fixture.py"], env, timeout=30)
    policy_path = Path(env["ERP4US_TEST_IDENTITY_DIR"]) / "identity-policy.json"
    policy = json.loads(policy_path.read_bytes())
    policy["principals"][demo["actor_id"]] = demo
    policy_path.write_text(json.dumps(policy), encoding="utf-8")
    execution.run([*compose, "up", "--build", "--wait", "--wait-timeout", "90", "master-data"],
                  env, timeout=1200)
    probe = """
import json
from article_classification import ATTRIBUTES, BOOLEAN_TYPES, CLASSES, CATALOG_READER, NUMERIC_RANGE
from identity_fixture import token
from novamotion_classification import seed, fixture_id
from smoke import request, wait_until_ready

if not __debug__:
    raise SystemExit('The owner seed must run with assertions enabled')
wait_until_ready()
status, _, original = request('/v1/articles:find-by-sku?sku=NM-SCREW')
assert status == 200, 'The base catalog must already contain NM-SCREW'
receipt = seed(request)
assert receipt['articles'][0]['id'] == original['id'], 'Classification must retain the original Article'
receipt['thread_id'] = fixture_id('thread')
receipt['material_id'] = fixture_id('material')

# Publish a newer schema without changing the seed's revision 1 assignments.
steward = token(subject='synthetic-classification-steward')
reader = token(subject=CATALOG_READER)
assigner = token(subject='synthetic-classification-assigner')
status, _, _ = request('/v1/units:register', b'{"code":"G"}', bearer=steward, method='POST')
assert status in (201, 409), 'Could not register the synthetic mass unit'

def publish(path, body, *, writer=steward, headers=None):
    status, _, _ = request(path, json.dumps(body).encode(), bearer=writer, method='PUT', extra_headers=headers)
    assert status in (201, 409), (path, status)
    status, _, saved = request(path, bearer=reader, extra_headers=headers)
    assert (status, saved) == (200, body), (path, 'Published definition differs from fixture')

mass, neighbor = '9007199254740993.000001', '9007199254740993.000002'
facet_slots = []
for key, name, constraint, headers in (
    ('count', 'Nominal count', {'type': 'integer', 'range': {'min': 0, 'max': 8}}, NUMERIC_RANGE),
    ('mass', 'Nominal mass', {'type': 'decimal', 'unit': 'G', 'range': {'min': mass, 'max': neighbor}}, NUMERIC_RANGE),
    ('inspected', 'Inspection passed', {'type': 'boolean'}, BOOLEAN_TYPES),
    ('spare_count', 'Nominal spare count', {'type': 'integer'}, None),
):
    attribute = fixture_id(key)
    receipt[key + '_id'] = attribute
    publish(f'{ATTRIBUTES}/{attribute}', {'name': name, 'constraint': constraint}, headers=headers)
    facet_slots.append({'attribute_id': attribute, 'required': False})
class_path = f'{CLASSES}/{receipt["class_id"]}/revisions'
status, _, published = request(f'{class_path}/{receipt["revision"]}', bearer=reader)
assert status == 200, 'Could not read the original screw schema'
receipt['next_class_name'] = 'NovaMotion machine screw (nominal proof)'
receipt['next_class_revision'] = receipt['revision'] + 1
publish(f'{class_path}/{receipt["next_class_revision"]}', {
    'name': receipt['next_class_name'], 'attributes': published['attributes'] + facet_slots,
}, headers=BOOLEAN_TYPES)

receipt['motor_class_id'] = fixture_id('motor-facets')
receipt['motors'] = []
publish(f'{CLASSES}/{receipt["motor_class_id"]}/revisions/1', {
    'name': 'NovaMotion motor inspection', 'attributes': facet_slots[:3],
}, headers=BOOLEAN_TYPES)
def seed_article(sku, name):
    path = f'/v1/articles:find-by-sku?sku={sku}'
    status, _, article = request(path, bearer=reader)
    if status == 404 and sku != 'NM-MOTOR':
        status, _, _ = request('/v1/articles:register', json.dumps({'sku': sku, 'name': name}).encode(),
                               method='POST')
        assert status == 201, (sku, status)
        status, _, article = request(path, bearer=reader)
    assert status == 200 and article['name'] == name and article['revision'] == 1, (sku, status)
    return article

for sku, name, amount, count, inspected in (
    ('NM-MOTOR', 'Servo motor', mass, 0, False),
    ('NM-CLASS-MOTOR-UPPER', 'Servo motor, upper boundary', neighbor, 8, True),
    ('NM-CLASS-MOTOR-UNKNOWN', 'Servo motor, inspection unrecorded', mass, None, None),
):
    article = seed_article(sku, name)
    values = [{'attribute_id': receipt['mass_id'], 'nominal': {'type': 'decimal', 'value': amount, 'unit': 'G'}}]
    if count is not None:
        values.append({'attribute_id': receipt['count_id'], 'nominal': {'type': 'integer', 'value': count}})
    if inspected is not None:
        values.append({'attribute_id': receipt['inspected_id'], 'nominal': {'type': 'boolean', 'value': inspected}})
    publish(f'/v1/articles/{article["id"]}/classification/revisions/1', {
        'class_id': receipt['motor_class_id'], 'class_revision': 1, 'values': values,
    }, writer=assigner, headers=BOOLEAN_TYPES)
    receipt['motors'].append({
        **{key: article[key] for key in ('id', 'sku', 'name', 'revision')}, 'assignment_revision': 1,
    })
article = seed_article('NM-CLASS-AUTHORING', 'Motor for class authoring')
receipt['authoring_article_id'] = article['id']
status, _, _ = request(f'/v1/articles/{article["id"]}/classification', bearer=reader)
assert status == 404, 'The composition proof must start with an unassigned Article'
print(json.dumps(receipt))
"""
    receipts = []
    for _ in range(2):
        execution.run([*compose, "run", "--rm", "-T", "master-data-catalog-seed"], env, timeout=120)
        receipts.append(json.loads(subprocess.check_output(
            ["python3", "-B", "-c", probe], cwd=backend, env=env | {"PYTHONPATH": "tests/integration"},
            text=True, timeout=120,
        )))
    if receipts[0] != receipts[1]:
        raise RuntimeError("The classified catalog identities or pinned revisions changed on seed replay")
    print("NovaMotion seed and replay preserved Article, class, definition and assignment identities", flush=True)
    return receipts[0]


def verify_multi_company_demo(execution, compose, env):
    execution.run([*compose, "run", "--rm", "-T", "--no-deps",
                   "-e", "ERP4US_NOVAMOTION_PROFILE=v2",
                   *[argument for name, count in SEED["counts"].items()
                     for argument in ("-e", f"ERP4US_NOVAMOTION_{name.upper()}={count}")],
                   "master-data-catalog-seed"], env, timeout=120)
    execution.run([*compose, "up", "-d", "--wait", "--wait-timeout", "45", "nats"], env, timeout=60)
    execution.run([*compose, "up", "-d", "--build", "diagnostics"], env, timeout=900)
    probe = """
import json
import os
from diagnostics import ORIGIN, wait
from identity_fixture import (ORGANIZATION, OTHER_ORGANIZATION, OTHER_TENANT,
                              company_catalog, scoped_demo_principal, token)
from novamotion_companies import company_count, get, snapshot
from smoke import request

if not __debug__:
    raise SystemExit('The Demo scope proof requires assertions')
subject = scoped_demo_principal()['actor_id']
bearer = token(subject=subject)
status, _, session = request('/v1/session', bearer=bearer, scope=None)
assert status == 200 and session['actor_id'] == subject
profile = company_catalog()
tenant = profile['tenant']
companies = profile['companies']
details = []
for index, company in enumerate(companies):
    scope = tenant, company['organization']
    counts = [company_count(total, companies, index) for total in json.loads(os.environ['DEMO_COUNTS'])]
    _, paths, _, _ = snapshot(profile, company, bearer, scope, *counts)
    details.append(paths)
    get('/v1/articles', None, scope, expected=401)
    get('/v1/articles', bearer, (OTHER_TENANT, scope[1]), expected=403)
for index, company in enumerate(companies):
    for path in details[(index + 1) % len(companies)]:
        get(path, bearer, (tenant, company['organization']), expected=404)
for excluded in (ORGANIZATION, OTHER_ORGANIZATION):
    get('/v1/articles', bearer, (tenant, excluded), expected=403)

wait(bearer, {'master-data': 'ready'})
for path, credential, expected in (
    ('application-health', None, 401), ('runtime', None, 401),
    ('runtime', bearer, 200), ('diagnostic-logs', bearer, 403),
):
    status, _, _ = request('/v1/admin/' + path, bearer=credential, scope=None, origin=ORIGIN)
    assert status == expected, (path, expected, status)
target = {'deployment_id': '19300000-0000-4000-8000-000000000001', 'service_id': 'manufacturing'}
for operation, body in (
    ('preview', target),
    ('execute', {'target': target, 'preview_id': target['deployment_id'], 'confirm_restart': True}),
):
    status, _, _ = request('/v1/admin/service-restarts:' + operation, json.dumps(body).encode(),
                           bearer=bearer, scope=None, origin=ORIGIN, method='POST')
    assert status == 403, (operation, status)
print('Multi-company Demo: six seeded catalogs, scope denials and direct Diagnostics denials verified')
"""
    execution.run(["python3", "-B", "-c", probe],
                  env | {"PYTHONPATH": "tests/integration",
                         "DEMO_COUNTS": json.dumps([SEED["counts"][key]
                                                    for key in ("articles", "customers", "suppliers")])},
                  timeout=120)


def rehearse(work, check_config):
    backend = checkout(work, "erp4us", BACKEND)
    demo = render_principal(backend)
    # Run the pinned helper in its own checkout, as the existing source lanes do.
    sys.path.insert(0, str(backend / "tests/integration"))
    import execution_browser as execution

    identity = backend / ".erp4us-preview"
    seed_identity = backend / ".dev-auth"
    env = disposable_environment(work) | {
        "ERP4US_PORT": execution.PORTS["ERP4US_PORT"],
        "ERP4US_DIAGNOSTICS_PORT": execution.PORTS["ERP4US_DIAGNOSTICS_PORT"],
        "ERP4US_IDENTITY_DIR": str(identity),
        # At this Backend pin the Preview fixture exposes catalog-steward under this opt-in.
        "ERP4US_PREVIEW_SUPPLIER_QUOTE_PROOF": "1",
    }
    env["ERP4US_TEST_ENV_FILE"] = env["ERP4US_ENV_FILE"]
    seed_env = env | {
        "ERP4US_IDENTITY_DIR": str(seed_identity),
        "ERP4US_TEST_IDENTITY_DIR": str(seed_identity),
    }
    execution.run(["sh", "scripts/init-dev.sh"], env, timeout=30)
    execution.run(["python3", "scripts/preview-identity.py", "prepare"], env, timeout=30)
    grant_rehearsal_actors(identity)
    compose = ["docker", "compose", "--env-file", env["ERP4US_ENV_FILE"],
               "-f", "compose.yaml", "-f", "compose.delivery.yaml", "-f", "compose.manufacturing.yaml",
               "-f", "compose.diagnostics.yaml",
               "-f", "compose.preview-identity.yaml"]
    for config_env in (seed_env, env):
        execution.run([*compose, "config", "--quiet"], config_env, timeout=30)
    if check_config:
        return

    if env["COMPOSE_PROJECT_NAME"] in ("erp4us", "erp4us-preview"):
        raise RuntimeError("The classified catalog seed requires a disposable Compose project")
    require_unused_project(backend, env)
    for port in (4200, 9443, int(env["ERP4US_PORT"]), int(env["ERP4US_DIAGNOSTICS_PORT"])):
        with socket.socket() as probe:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            probe.bind(("127.0.0.1", port))
            probe.listen(1)

    override = work / "identity-image.yaml"
    write_qualified_identity_override(work, env, override)
    compose += ["-f", str(override)]
    execution.run([*compose, "config", "--quiet"], env, timeout=30)
    ui = checkout(work, "erp4us-ui", UI)
    spec = "tests/platform-classified-catalog.spec.ts"
    shutil.copyfile(HERE / "classified-catalog.ts", ui / spec)
    install_browser(ui, env)

    try:
        receipt = work / "seed-receipt.json"
        receipt.write_text(json.dumps(seed_and_replay(backend, execution, compose, seed_env, demo)),
                           encoding="utf-8")
        verify_multi_company_demo(execution, compose, seed_env)
        execution.run([*compose, "stop", "diagnostics"], seed_env, timeout=45)
        start_preview_identity(backend, execution, compose, env)
        # Replace the synthetic issuer on Master Data and retain only the data.
        execution.run([*compose, "up", "--no-build", "--no-deps", "--force-recreate",
                       "--wait", "--wait-timeout", "90", "master-data"], env, timeout=180)
        shutil.copyfile(backend / "ui/public/demo-oidc.json", ui / "public/demo-oidc.json")
        browser_env = env | {"ERP4US_CLASSIFIED_CATALOG_RECEIPT": str(receipt)}
        browser_test = ["npm", "run", "test:e2e", "--", "--workers=1", "--trace=off", spec]
        subprocess.run([*browser_test, "--grep-invert", "@owner-restart"], cwd=ui,
                       env=browser_env, check=True, timeout=300)
        execution.run([*compose, "restart", "master-data"], env, timeout=90)
        execution.run(["python3", "-B", "-c", "from smoke import wait_until_ready; wait_until_ready()"],
                      env | {"PYTHONPATH": "tests/integration"}, timeout=75)
        subprocess.run([*browser_test, "--grep", "@owner-restart"], cwd=ui,
                       env=browser_env, check=True, timeout=180)
    finally:
        clean_project(backend, execution, compose, env)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check-config", action="store_true", help="render the disposable Compose models only")
    args = parser.parse_args()
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    with TemporaryDirectory(prefix="erp4us-classified-catalog-") as directory:
        rehearse(Path(directory), args.check_config)


if __name__ == "__main__":
    main()
