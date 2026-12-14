import { readFileSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { expect, test, type Page } from '@playwright/test';
import { fillKeycloakLogin } from './support/preview-browser';
import { openExtendedArticles, verifyClassicMotorBom } from './platform-source-workspace';

const origin = 'https://workspace.novamotion.localhost:14201';
const issuer = 'https://login.novamotion.localhost:9443/realms/erp4us-preview';
const models = '/v1/admin/workspace-models';
const policy = `${models}/policy`;
const routes = { assistant: 'local-assistant', reasoning: 'local-reasoning' };
const admin = 'registry.workspace-model.admin';
const editor = 'registry.workspace-model.policy.write';

function fixture(name: string) {
  const path = process.env[name];
  if (!path) throw new Error(`Missing ${name}`);
  return path;
}

function scope() {
  return JSON.parse(readFileSync(fixture('MODEL_ROUTING_SCOPE'), 'utf8')) as {
    tenant: string;
    organization: string;
    otherOrganization: string;
    actorNames?: Record<'production' | 'auditor', string>;
  };
}

async function login(page: Page, user: 'production' | 'auditor' = 'production') {
  const { tenant, organization, actorNames } = scope();
  await page.context().route('**/*', (route) => {
    const target = new URL(route.request().url()).origin;
    return target === origin || target === new URL(issuer).origin
      ? route.continue()
      : route.abort();
  });
  let session;
  try {
    const passwords = JSON.parse(readFileSync(join(fixture('ERP4US_IDENTITY_DIR'), 'credentials.json'), 'utf8'));
    await page.goto(`${origin}/local-access`);
    const [auth, exchange, verified] = await Promise.all([
      page.waitForRequest((request) => request.url().startsWith(`${issuer}/protocol/openid-connect/auth?`)),
      page.waitForResponse(`${issuer}/protocol/openid-connect/token`),
      page.waitForResponse(`${origin}/v1/session`),
      fillKeycloakLogin(page, issuer, user, passwords[user]),
    ]);
    const params = new URL(auth.url()).searchParams;
    expect(params.get('redirect_uri')).toBe(`${origin}/auth/callback`);
    expect(params.get('code_challenge_method')).toBe('S256');
    expect(exchange.status()).toBe(200);
    session = verified;
  } catch {
    throw new Error(`Disposable HTTPS Keycloak login failed for ${user}`);
  }
  expect(session.status()).toBe(200);
  const { grants, display_name } = await session.json() as {
    display_name?: string;
    grants: { tenant_id: string; organization_id: string; permissions: string[] }[];
  };
  const index = grants.findIndex((grant) => grant.tenant_id === tenant && grant.organization_id === organization);
  expect(index).toBeGreaterThanOrEqual(0);
  expect(grants.filter((grant) => grant.permissions.includes(admin))).toEqual([grants[index]]);
  expect(grants[index].permissions.includes(editor)).toBe(user === 'production');
  const authorization = await session.request().headerValue('authorization');
  if (!authorization?.startsWith('Bearer ')) throw new Error('Missing fixture bearer');
  if (actorNames) {
    expect(display_name).toBe(actorNames[user]);
    await expect(page.getByRole('banner').getByRole('button', { name: `Personal settings · ${actorNames[user]}` }))
      .toBeVisible();
  }
  await page.getByLabel('Company and organization').selectOption(String(index));
  return authorization;
}

function observed(page: Page, path: string, method = 'GET') {
  return page.waitForResponse((response) =>
    response.url() === origin + path && response.request().method() === method, { timeout: 15_000 });
}

async function openModels(page: Page) {
  const main = page.getByRole('main');
  await page.getByRole('link', { name: 'Administration', exact: true }).click();
  const [routing, status] = await Promise.all([
    observed(page, policy),
    observed(page, models),
    main.getByRole('link', { name: 'AI & Models', exact: true }).press('Enter'),
  ]);
  for (const response of [routing, status]) {
    expect(response.status()).toBe(200);
    expect(response.headers()['cache-control']).toBe('no-store');
    expect(await response.request().headerValue('x-erp4us-tenant')).toBe(scope().tenant);
    expect(await response.request().headerValue('x-erp4us-organization')).toBe(scope().organization);
  }
  const budget = main.locator('erp-section').filter({
    has: main.getByRole('heading', { name: 'Shared monthly budget', exact: true }),
  });
  await expect(budget.getByText('€20.000000', { exact: true })).toHaveCount(3);
  await expect(budget.getByText('€0.000000', { exact: true })).toHaveCount(2);
  const snapshot = await status.json();
  expect(snapshot.effective).toMatchObject({
    endpoint_policy: 'loopback_no_upstream',
    budget: {
      state: 'known', currency: 'EUR', limit: '20.000000', demo_ceiling: '20.000000',
      spent: '0.000000', reserved: '0.000000', available: '20.000000',
    },
  });
  return { main, snapshot, routing: await routing.json() };
}

async function request(page: Page, authorization: string, organization: string, data?: object) {
  return page.evaluate(async ({ path, authorization, tenant, organization, data }) => {
    const response = await fetch(path, {
      method: data ? 'PUT' : 'GET',
      headers: {
        authorization, 'x-erp4us-tenant': tenant, 'x-erp4us-organization': organization,
        'Content-Type': 'application/json',
      },
      body: data ? JSON.stringify(data) : undefined,
      redirect: 'error',
    });
    return { status: response.status, policy: response.ok ? await response.json() : null };
  }, { path: policy, authorization, tenant: scope().tenant, organization, data });
}

async function save(page: Page, expectedRevision: string, enabled: boolean, selection = routes) {
  const [response] = await Promise.all([
    observed(page, policy, 'PUT'),
    page.getByRole('main').getByRole('button', { name: 'Save routing' }).press('Enter'),
  ]);
  expect(response.request().postDataJSON()).toEqual({
    expected_revision: expectedRevision, enabled, routes: selection,
  });
  return response;
}

function capture(page: Page, name: string) {
  return page.screenshot({ path: join(fixture('MODEL_ROUTING_ARTIFACTS'), `model-routing-${name}.png`) });
}

async function activeProfiles(page: Page) {
  const summary = page.getByRole('table', { name: 'Saved and active assistant routes' });
  await expect(summary.getByRole('row', { name: 'Workspace assistant local-assistant local-assistant' })).toBeVisible();
  await expect(summary.getByRole('row', { name: 'Reasoning local-reasoning local-reasoning' })).toBeVisible();
}

async function probe(page: Page, role: 'assistant' | 'reasoning', label: string) {
  const profile = page.getByRole('main').getByRole('article', { name: label, exact: true });
  const [response] = await Promise.all([
    observed(page, `${models}/${role}/connection-test`, 'POST'),
    profile.getByRole('button', { name: 'Test mock connection' }).press('Enter'),
  ]);
  expect(response.status()).toBe(200);
  await expect(profile.getByRole('status')).toHaveText('The loopback mock responded.');
}

test('real HTTPS named auditor opens a seeded motor and reads disabled model status @handoff', async ({ page }) => {
  await login(page, 'auditor');
  await expect(page.getByLabel('Company and organization')
    .getByRole('option', { name: 'NovaMotion / NovaMotion Automation', exact: true })).toHaveCount(1);
  const articles = await openExtendedArticles(page, false);
  await articles.getByRole('link', { name: 'NM-MOTOR', exact: true }).click();
  await expect(page.getByRole('main').getByRole('heading', { name: 'Servo motor', exact: true })).toBeVisible();
  await capture(page, 'handoff-motor');

  const { main, routing } = await openModels(page);
  expect(routing).toMatchObject({ saved: null, active: {}, state: 'disabled' });
  await expect(main.getByText(/Read only: you can inspect routing/)).toBeVisible();
  await expect(main.getByRole('button', { name: 'Save routing' })).toHaveCount(0);
  await capture(page, 'handoff-read-only');
});

test('real HTTPS scoped edits, stale revision, read-only and foreign scope @edit', async ({ page, browser }) => {
  const authorization = await login(page);
  const { organization, otherOrganization } = scope();
  const { main, routing: initial, snapshot: initialStatus } = await openModels(page);
  expect(initial).toMatchObject({ saved: null, active: {}, state: 'disabled' });
  expect(initial.available_profiles).toEqual(Object.values(routes).map((profile_id) => ({
    profile_id, capability: 'text', eligible_roles: ['assistant', 'reasoning'],
  })));
  await expect(main.getByText('No routing has been saved.')).toBeVisible();
  const enabled = main.getByRole('checkbox', { name: 'Enable assistant routing' });
  const standard = main.getByRole('combobox', { name: 'Workspace assistant' });
  const deep = main.getByRole('combobox', { name: 'Reasoning' });
  await expect(enabled).not.toBeChecked();
  await capture(page, 'initial');
  await enabled.check();
  await standard.selectOption(routes.assistant);
  await deep.selectOption(routes.reasoning);

  const winner = await request(page, authorization, organization, {
    expected_revision: initial.revision, enabled: false, routes: { reasoning: routes.reasoning },
  });
  expect(winner.status).toBe(200);
  expect(winner.policy).toMatchObject({
    saved: { enabled: false, routes: { reasoning: routes.reasoning } }, active: {}, state: 'disabled',
  });
  const writes: string[] = [];
  page.on('request', (request) => {
    if (request.url() === origin + policy && request.method() === 'PUT')
      writes.push(request.postDataJSON().expected_revision);
  });
  expect((await save(page, initial.revision, true)).status()).toBe(409);
  await expect(main.getByText(/The revision is no longer current/)).toBeVisible();
  await expect(main.getByRole('button', { name: 'Save routing' })).toHaveCount(0);
  await capture(page, 'stale');
  await main.getByRole('button', { name: 'Read current routing' }).press('Enter');
  await expect(enabled).not.toBeChecked();
  await expect(deep).toHaveValue(routes.reasoning);
  await expect(standard).toHaveValue('');
  expect(writes).toEqual([initial.revision]);

  await enabled.check();
  await standard.selectOption(routes.assistant);
  const response = await save(page, winner.policy.revision, true);
  expect(response.status()).toBe(200);
  const committed = await response.json();
  expect(committed).toMatchObject({ saved: { enabled: true, routes }, active: routes, state: 'active' });
  expect(writes).toEqual([initial.revision, winner.policy.revision]);
  await expect(main.getByText('Assistant routing saved.')).toBeVisible();
  await activeProfiles(page);
  await page.getByRole('link', { name: 'Master data', exact: true }).click();
  const { routing: reopened, snapshot } = await openModels(page);
  expect(reopened).toEqual(committed);
  expect(snapshot.effective.budget).toEqual(initialStatus.effective.budget);
  expect(snapshot.effective.profiles).toEqual(expect.arrayContaining(
    Object.entries(routes).map(([role, profile_id]) => expect.objectContaining({
      role, profile_id, connection_test_available: true,
    })),
  ));
  await activeProfiles(page);
  await probe(page, 'assistant', 'Workspace assistant');
  await capture(page, 'reopened');

  const edit = { expected_revision: committed.revision, enabled: false, routes };
  expect((await request(page, authorization, otherOrganization)).status).toBe(403);
  expect((await request(page, authorization, otherOrganization, edit)).status).toBe(403);
  const readContext = await browser.newContext();
  try {
    const reader = await readContext.newPage();
    const readerAuthorization = await login(reader, 'auditor');
    const { main, routing } = await openModels(reader);
    expect(routing).toEqual(committed);
    await activeProfiles(reader);
    await expect(main.getByText(/Read only: you can inspect routing/)).toBeVisible();
    await expect(main.getByRole('button', { name: 'Save routing' })).toHaveCount(0);
    expect((await request(reader, readerAuthorization, organization, edit)).status).toBe(403);
    expect((await request(reader, readerAuthorization, organization)).policy).toEqual(committed);
    await capture(reader, 'reader');
  } finally {
    await readContext.close();
  }
  writeFileSync(fixture('MODEL_ROUTING_RECEIPT'), JSON.stringify({ routing: committed, status: snapshot }));
});

test('real HTTPS persistent routing and classic motor search/BOM after disabling @restart', async ({ page }) => {
  const { tenant, organization } = scope();
  const expected = JSON.parse(readFileSync(fixture('MODEL_ROUTING_RECEIPT'), 'utf8'));
  const authorization = await login(page);
  const { main, routing, snapshot } = await openModels(page);
  expect(routing).toEqual(expected.routing);
  expect(snapshot).toEqual(expected.status);
  await activeProfiles(page);
  await probe(page, 'reasoning', 'Reasoning');
  await capture(page, 'restarted');

  await main.getByRole('checkbox', { name: 'Enable assistant routing' }).uncheck();
  const response = await save(page, routing.revision, false);
  expect(response.status()).toBe(200);
  const disabled = await response.json();
  expect(disabled).toMatchObject({ saved: { enabled: false, routes }, active: {}, state: 'disabled' });
  const readback = await request(page, authorization, organization);
  expect(readback.status).toBe(200);
  expect(readback.policy).toEqual(disabled);
  await expect(main.getByRole('row', { name: 'Reasoning local-reasoning No route' })).toBeVisible();
  await expect(main.getByRole('button', { name: 'Test mock connection' })).toHaveCount(0);
  await capture(page, 'disabled');

  const goalCalls: string[] = [];
  page.on('request', (request) => {
    if (request.url() === `${origin}/v1/workspace/goals`) goalCalls.push(request.method());
  });
  await verifyClassicMotorBom(page, tenant, organization,
    join(fixture('MODEL_ROUTING_ARTIFACTS'), 'model-routing'), false);
  expect(goalCalls).toEqual([]);
});
