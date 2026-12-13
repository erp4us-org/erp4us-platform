import { readFileSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { expect, test, type Page } from '@playwright/test';
import { fillKeycloakLogin } from './support/preview-browser';

const origin = 'https://workspace.novamotion.localhost:14201';
const issuer = 'https://login.novamotion.localhost:9443/realms/erp4us-preview';
const goals = '/v1/workspace/goals';
const models = '/v1/admin/workspace-models';
const probe = `${models}/assistant/connection-test`;
const article = 'NM-MOTOR — Servo motor';
const articlePath = '/products/93ab6547-59f9-4372-9abb-d43515ef0304';
const question = 'Which parts mention Servo motor?';
const admin = 'registry.workspace-model.admin';

function fixturePath(name: string) {
  const path = process.env[name];
  if (!path) throw new Error(`Missing ${name}`);
  return path;
}

function scope() {
  return JSON.parse(readFileSync(fixturePath('ASSISTANT_SCOPE'), 'utf8')) as {
    tenant: string;
    organization: string;
    otherOrganization: string;
    otherTenant: string;
  };
}

async function signIn(
  page: Page,
  user: 'production' | 'auditor' = 'production',
) {
  const passwords = JSON.parse(
    readFileSync(
      join(fixturePath('ERP4US_IDENTITY_DIR'), 'credentials.json'),
      'utf8',
    ),
  ) as Record<typeof user, string>;
  await page.context().route('**/*', (route) => {
    const target = new URL(route.request().url()).origin;
    return target === origin || target === new URL(issuer).origin
      ? route.continue()
      : route.abort();
  });
  let session;
  try {
    await page.goto('/local-access');
    const auth = page.waitForRequest((request) =>
      request.url().startsWith(`${issuer}/protocol/openid-connect/auth?`),
    );
    [session] = await Promise.all([
      page.waitForResponse(`${origin}/v1/session`, { timeout: 30_000 }),
      fillKeycloakLogin(page, issuer, user, passwords[user]),
    ]);
    const params = new URL((await auth).url()).searchParams;
    expect(params.get('redirect_uri')).toBe(`${origin}/auth/callback`);
    expect(params.get('code_challenge_method')).toBe('S256');
  } catch {
    throw new Error(`Disposable HTTPS Keycloak sign-in failed for ${user}`);
  }
  expect(session.status()).toBe(200);
  const company = page.getByLabel('Company and organization');
  await expect(company).toBeVisible();
  const { grants } = (await session.json()) as {
    grants: {
      tenant_id: string;
      organization_id: string;
      permissions: string[];
    }[];
  };
  const { tenant, organization, otherOrganization } = scope();
  expect(
    grants.map((grant) => `${grant.tenant_id}/${grant.organization_id}`).sort(),
  ).toEqual(
    [`${tenant}/${organization}`, `${tenant}/${otherOrganization}`].sort(),
  );
  for (const grant of grants) {
    expect(grant.permissions.includes(admin)).toBe(user === 'production');
  }
  const authorization = (await session.request().allHeaders()).authorization;
  if (!authorization?.startsWith('Bearer '))
    throw new Error('Missing fixture bearer');
  async function selectCompany(id: string) {
    const index = grants.findIndex((grant) => grant.organization_id === id);
    if (index < 0) throw new Error('Missing verified company grant');
    await company.selectOption(String(index));
  }
  await selectCompany(organization);
  return { authorization, selectCompany };
}

function goal(page: Page) {
  return page.getByLabel('What do you want to do?');
}

async function classicSearch(page: Page, sku = 'NM-MOTOR') {
  await goal(page).fill(`Find article ${sku}`);
  await goal(page).press('Enter');
}

async function askWorkspace(page: Page) {
  await goal(page).fill(question);
  const request = page.waitForResponse(
    (response) =>
      response.url() === origin + goals &&
      response.request().method() === 'POST',
  );
  await page.getByRole('button', { name: 'Ask Workspace' }).press('Enter');
  return request;
}

function panel(page: Page) {
  return page.locator('#workspace-goal-entry');
}

async function showModels(page: Page) {
  await page.getByRole('link', { name: 'Administration', exact: true }).click();
  const status = page.waitForResponse(origin + models);
  await page
    .getByRole('navigation', { name: 'Administration', exact: true })
    .getByRole('link', { name: 'AI & Models', exact: true })
    .press('Enter');
  const reply = await status;
  expect(reply.status()).toBe(200);
  expect(reply.headers()['cache-control']).toBe('no-store');
  return reply.json();
}

function capture(page: Page, name: string) {
  return page.screenshot({
    path: join(
      fixturePath('ASSISTANT_ARTIFACTS'),
      `workspace-assistant-${name}.png`,
    ),
  });
}

async function modelRoleDenials(
  page: Page,
  authorization: string,
  tenant = scope().tenant,
) {
  const { organization } = scope();
  const status = await page.evaluate(
    async ({ models, probe, authorization, tenant, organization }) => {
      const headers = {
        authorization,
        'x-erp4us-tenant': tenant,
        'x-erp4us-organization': organization,
      };
      const status = await fetch(models, { headers, redirect: 'error' });
      const probeReply = await fetch(probe, {
        method: 'POST',
        headers,
        redirect: 'error',
      });
      return [status.status, probeReply.status];
    },
    { models, probe, authorization, tenant, organization },
  );
  expect(status).toEqual([403, 403]);
}

test('classic search, grounded chat, operator status and company/role denial @enabled', async ({
  page,
  browser,
}) => {
  const { authorization, selectCompany } = await signIn(page);
  const { tenant, organization, otherOrganization, otherTenant } = scope();
  const goalMethods: string[] = [];
  page.on('request', (request) => {
    if (request.url() === origin + goals) goalMethods.push(request.method());
  });
  await classicSearch(page);
  const classic = page.getByRole('link', { name: article, exact: true });
  await expect(classic).toBeVisible();
  const classicRecord = new URL(
    (await classic.getAttribute('href')) ?? '',
    origin,
  );
  expect(classicRecord.pathname).toBe(articlePath);
  expect(goalMethods).toEqual([]);
  await capture(page, 'classic');

  await page
    .getByRole('button', { name: 'Workspace conversation' })
    .press('Enter');
  const marker = page.waitForResponse(
    (response) =>
      response.url() === origin + goals &&
      response.request().method() === 'HEAD',
  );
  const answer = await askWorkspace(page);
  const head = await marker;
  expect(head.status()).toBe(204);
  expect(head.headers()['x-erp4us-workspace-assistant-contract']).toBe(
    'assistant-v1',
  );
  expect(head.headers()['cache-control']).toBe('no-store');
  const headHeaders = await head.request().allHeaders();
  for (const key of [
    'authorization',
    'cookie',
    'referer',
    'x-erp4us-tenant',
    'x-erp4us-organization',
  ]) {
    expect(Object.hasOwn(headHeaders, key), `${key} present on HEAD`).toBe(
      false,
    );
  }
  expect(head.request().postData()).toBeNull();
  expect(answer.status()).toBe(200);
  expect(answer.headers()['cache-control']).toBe('no-store');
  expect(answer.request().headers()['x-erp4us-tenant']).toBe(tenant);
  expect(answer.request().headers()['x-erp4us-organization']).toBe(
    organization,
  );
  expect(await answer.json()).toMatchObject({
    kind: 'assistant_answer',
    grounding: 'verified',
  });
  await expect(panel(page).getByText('NM-MOTOR is Servo motor.')).toBeVisible();
  const link = panel(page).getByRole('link', { name: article, exact: true });
  const record = new URL((await link.getAttribute('href')) ?? '', origin);
  expect(record.pathname).toBe(articlePath);
  expect(Object.fromEntries(record.searchParams)).toEqual({
    tenant,
    organization,
  });
  await capture(page, 'grounded-chat');
  const ownerRead = page.waitForResponse(
    (response) =>
      new URL(response.url()).pathname ===
      articlePath.replace('/products/', '/v1/articles/'),
  );
  await link.press('Enter');
  expect((await ownerRead).status()).toBe(200);
  await expect(
    page.getByRole('heading', { name: 'Servo motor' }),
  ).toBeVisible();

  const before = await showModels(page);
  expect(before).toMatchObject({
    configuration_management: 'operator_file_restart',
    configuration_file: 'unchanged',
    effective: {
      endpoint_policy: 'loopback_no_upstream',
      profiles: expect.arrayContaining([
        expect.objectContaining({
          role: 'assistant',
          profile_id: 'mock',
          usable: true,
          connection_test_available: true,
          provider: expect.objectContaining({
            model: 'novamotion-mock',
            secret_reference: null,
          }),
        }),
      ]),
      budget: {
        currency: 'EUR',
        state: 'known',
        limit: '20.000000',
        demo_ceiling: '20.000000',
        month: expect.stringMatching(/^[0-9]{4}-[0-9]{2}$/),
        spent: '0.000000',
        reserved: '0.000000',
        available: '20.000000',
        warning: false,
      },
    },
  });
  const card = page.getByRole('article', { name: 'Workspace assistant' });
  await expect(card).toContainText('novamotion-mock');
  const testResult = page.waitForResponse(origin + probe);
  await card
    .getByRole('button', { name: 'Test mock connection' })
    .press('Enter');
  const probeReply = await testResult;
  expect(probeReply.status()).toBe(200);
  expect(probeReply.request().postData()).toBeNull();
  expect(await probeReply.json()).toEqual({ observation: 'responded' });
  await expect(card.getByRole('status')).toHaveText(
    'The loopback mock responded.',
  );
  await capture(page, 'ai-models');
  const refreshed = page.waitForResponse(origin + models);
  await page.getByRole('button', { name: 'Check model status' }).press('Enter');
  expect(await (await refreshed).json()).toEqual(before);
  writeFileSync(fixturePath('ASSISTANT_STATUS'), JSON.stringify(before));
  await modelRoleDenials(page, authorization, otherTenant);

  const denied = page.waitForResponse(origin + models);
  await selectCompany(otherOrganization);
  expect((await denied).status()).toBe(403);
  await expect(
    page.getByRole('main').getByText('Access denied to model status.'),
  ).toBeVisible();
  await expect(card).toHaveCount(0);
  await page
    .getByRole('button', { name: 'Workspace conversation' })
    .press('Enter');
  await expect(link).toHaveCount(0);
  await expect(goal(page)).toHaveValue('');
  const disabled = await askWorkspace(page);
  expect(disabled.request().headers()['x-erp4us-organization']).toBe(
    otherOrganization,
  );
  await expect(panel(page).getByRole('status')).toHaveText(
    'Model assistance is disabled in this scope.',
  );
  await expect(link).toHaveCount(0);
  await capture(page, 'other-company-disabled');
  await page.keyboard.press('Escape');
  await classicSearch(page, 'NM2-AUT-00003');
  await expect(
    page.getByRole('link', { name: /^NM2-AUT-00003 — / }),
  ).toBeVisible();
  await expect(classic).toHaveCount(0);
  expect(goalMethods).toEqual(['HEAD', 'POST', 'HEAD', 'POST']);
  const foreignGoal = await page.evaluate(
    async ({ goals, authorization, otherTenant, organization, body }) => {
      const reply = await fetch(goals, {
        method: 'POST',
        redirect: 'error',
        headers: {
          authorization,
          'content-type': 'application/json',
          'x-erp4us-tenant': otherTenant,
          'x-erp4us-organization': organization,
        },
        body,
      });
      return reply.status;
    },
    {
      goals,
      authorization,
      otherTenant,
      organization,
      body: answer.request().postData(),
    },
  );
  expect(foreignGoal).toBe(403);

  const readerContext = await browser.newContext();
  try {
    const reader = await readerContext.newPage();
    const session = await signIn(reader, 'auditor');
    await expect(
      reader.locator('.module-link').filter({ hasText: 'Administration' }),
    ).toHaveCount(0);
    await modelRoleDenials(reader, session.authorization);
    await classicSearch(reader);
    await expect(
      reader.getByRole('link', { name: article, exact: true }),
    ).toBeVisible();
  } finally {
    await readerContext.close();
  }
});

test('mock outage leaves classic search available @outage', async ({
  page,
}) => {
  await signIn(page);
  await page
    .getByRole('button', { name: 'Workspace conversation' })
    .press('Enter');
  const unavailable = await askWorkspace(page);
  expect(unavailable.status()).toBe(200);
  await expect(panel(page).getByRole('status')).toHaveText(
    'Model assistance is unavailable.',
  );
  await expect(panel(page).getByRole('link', { name: article })).toHaveCount(0);
  await capture(page, 'mock-unavailable');
  await page.keyboard.press('Escape');
  await classicSearch(page);
  await expect(
    page.getByRole('link', { name: article, exact: true }),
  ).toBeVisible();
});

test('operator reads the same persisted status after Registry recreation @restart', async ({
  page,
}) => {
  await signIn(page);
  const before = JSON.parse(
    readFileSync(fixturePath('ASSISTANT_STATUS'), 'utf8'),
  );
  expect(await showModels(page)).toEqual(before);
  await expect(
    page.getByRole('article', { name: 'Workspace assistant' }),
  ).toContainText('novamotion-mock');
  await capture(page, 'models-after-restart');
});

test('without the HTTPS assistant flag, classic search sends no Registry request @no-ai', async ({
  page,
}) => {
  const outgoing: string[] = [];
  page.on('request', (request) => {
    if (
      [goals, models, probe].some((path) => request.url() === origin + path)
    ) {
      outgoing.push(request.method());
    }
  });
  // Read the public metadata before the OIDC redirect discards the response.
  const metadata = await page.goto('/demo-oidc.json');
  expect(metadata?.status()).toBe(200);
  expect(await metadata?.json()).toEqual({
    workspaceOrigin: origin,
    issuer,
    clientId: 'erp4us-workspace',
  });
  await signIn(page);
  await page
    .getByRole('button', { name: 'Workspace conversation' })
    .press('Enter');
  await expect(page.getByRole('button', { name: 'Ask Workspace' })).toHaveCount(
    0,
  );
  await page.keyboard.press('Escape');
  await classicSearch(page);
  await expect(
    page.getByRole('link', { name: article, exact: true }),
  ).toBeVisible();
  expect(outgoing).toEqual([]);
  await capture(page, 'no-ai-classic');
});
