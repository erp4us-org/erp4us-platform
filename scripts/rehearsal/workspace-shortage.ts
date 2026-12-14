import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { expect, test, type Page } from '@playwright/test';
import { fillKeycloakLogin } from './support/preview-browser';

const origin = 'https://workspace.novamotion.localhost:14201';
const login = 'https://login.novamotion.localhost:9443';
const issuer = `${login}/realms/erp4us-preview`;
const inbox = '/v1/workspace/notifications';
const permissions = ['inventory.material-plan.read', 'manufacturing.plan.read'];
type User = 'production' | 'auditor' | 'platform-monitor';

function requiredEnv(name: string) {
  const value = process.env[name];
  if (!value) throw new Error(`Missing ${name}`);
  return value;
}

const scope = JSON.parse(
  readFileSync(requiredEnv('SHORTAGE_SCOPE'), 'utf8'),
) as {
  tenant: string;
  tenantName: string;
  companies: { id: string; name: string }[];
  foreignTenant: string;
  joined: boolean;
  actors: Record<User, string>;
  order: string;
  line: string;
  plan: string;
  notification: string;
};
const [automation, timber] = scope.companies;
const evidence = `/v1/inventory/reservations/${scope.order}/${scope.line}/material-plan/${scope.plan}/shortages`;
const evidenceLink = `/material-shortages/${scope.order}/${scope.line}/${scope.plan}?tenant=${scope.tenant}&organization=${automation.id}`;
const statePath = `${inbox}/${scope.notification}/state`;

const badge = (page: Page) => page.locator('#workspace-notification-count');
const toggle = (page: Page) =>
  page.getByRole('contentinfo').getByRole('button', { name: 'Notifications' });
const drawer = (page: Page) =>
  page.getByRole('dialog', { name: 'Notifications' });

async function signIn(page: Page, user: User) {
  const passwords = JSON.parse(
    readFileSync(
      join(requiredEnv('ERP4US_IDENTITY_DIR'), 'credentials.json'),
      'utf8',
    ),
  ) as Record<User, string>;
  await page
    .context()
    .route('**/*', (route) =>
      [origin, login].includes(new URL(route.request().url()).origin)
        ? route.continue()
        : route.abort(),
    );
  await page.goto('/local-access');
  const auth = page.waitForRequest((request) =>
    request.url().startsWith(`${issuer}/protocol/openid-connect/auth?`),
  );
  let session;
  try {
    [session] = await Promise.all([
      page.waitForResponse(`${origin}/v1/session`, { timeout: 30_000 }),
      fillKeycloakLogin(page, issuer, user, passwords[user]),
    ]);
  } catch {
    throw new Error(`Disposable Keycloak sign-in failed for ${user}`);
  }
  const params = new URL((await auth).url()).searchParams;
  expect(params.get('redirect_uri')).toBe(`${origin}/auth/callback`);
  expect(params.get('code_challenge_method')).toBe('S256');
  expect(session.status()).toBe(200);
  expect(session.headers()['cache-control']).toBe('no-store');
  const verified = await session.json();
  expect(verified.actor_id).toBe(scope.actors[user]);
  function grant(company: typeof automation, allowed: string[]) {
    return {
      tenant_id: scope.tenant,
      organization_id: company.id,
      tenant_name: scope.tenantName,
      organization_name: company.name,
      permissions: ['master-data.article.read', ...allowed].sort(),
    };
  }
  const selector = page.getByLabel('Company and organization');
  const label = (company: typeof automation) =>
    `${scope.tenantName} / ${company.name}`;
  const automationGrant = verified.grants.find(
    (item: { organization_id: string }) =>
      item.organization_id === automation.id,
  );
  if (scope.joined) {
    expect(automationGrant).toMatchObject({
      tenant_id: scope.tenant,
      tenant_name: scope.tenantName,
      organization_name: automation.name,
    });
    expect([...automationGrant.permissions].sort()).toEqual(
      user === 'auditor'
        ? [...permissions].sort()
        : expect.arrayContaining(permissions),
    );
    if (user === 'production') {
      expect(verified.grants).toEqual(
        expect.arrayContaining([
          expect.objectContaining({
            tenant_id: scope.tenant,
            organization_id: timber.id,
            tenant_name: scope.tenantName,
            organization_name: timber.name,
          }),
        ]),
      );
      await expect(
        selector.getByRole('option', { name: label(timber), exact: true }),
      ).toHaveCount(1);
    }
  } else {
    expect(
      verified.grants.map((item: { permissions: string[] }) => ({
        ...item,
        permissions: [...item.permissions].sort(),
      })),
    ).toEqual([
      grant(
        automation,
        user === 'platform-monitor' ? permissions.slice(0, 1) : permissions,
      ),
      grant(timber, user === 'production' ? permissions : []),
    ]);
    await expect(selector.getByRole('option')).toHaveText(
      scope.companies.map(label),
    );
  }
  async function selectCompany(company: typeof automation) {
    await selector.selectOption({ label: label(company) });
    await expect(selector).toHaveAttribute('title', label(company));
  }
  await selectCompany(automation);
  const authorization = (await session.request().allHeaders()).authorization;
  if (!authorization?.startsWith('Bearer '))
    throw new Error('Missing fixture bearer');
  return { authorization, selectCompany };
}

async function owner(
  page: Page,
  path: string,
  authorization: string,
  selection = { tenant: scope.tenant, organization: automation.id },
  state?: 'read' | 'acknowledged',
) {
  return page.evaluate(
    async ({ path, authorization, selection, state }) => {
      const response = await fetch(path, {
        headers: {
          authorization,
          'X-Erp4us-Tenant': selection.tenant,
          'X-Erp4us-Organization': selection.organization,
          ...(state && { 'Content-Type': 'application/json' }),
        },
        redirect: 'error',
        ...(state && { method: 'PUT', body: JSON.stringify({ state }) }),
      });
      return {
        status: response.status,
        cache: response.headers.get('cache-control'),
        body: response.headers.get('content-type')?.includes('application/json')
          ? await response.json()
          : null,
      };
    },
    { path, authorization, selection, state },
  );
}

async function inboxState(
  page: Page,
  authorization: string,
  state: 'unread' | 'read' | 'acknowledged',
) {
  const unread = state === 'unread' ? 1 : 0;
  await expect
    .poll(
      async () => (await owner(page, `${inbox}/count`, authorization)).status,
    )
    .toBe(200);
  expect(await owner(page, `${inbox}/count`, authorization)).toEqual({
    status: 200,
    cache: 'no-store',
    body: { total: 1, unread, truncated: false },
  });
  const list = await owner(page, `${inbox}?limit=1`, authorization);
  expect(list).toMatchObject({
    status: 200,
    cache: 'no-store',
    body: {
      nextCursor: null,
      items: [
        {
          id: scope.notification,
          code: 'inventory.material-shortage',
          state,
          parameters: { uncoveredMaterials: 1 },
          evidence: {
            kind: 'frozen-material-shortages',
            orderId: scope.order,
            lineId: scope.line,
            planId: scope.plan,
            path: evidence,
          },
        },
      ],
    },
  });
  expect(list.body.items).toHaveLength(1);
}

async function verifyDenied(
  page: Page,
  authorization: string,
  tenant: string,
  organization: string,
) {
  for (const path of [inbox, `${inbox}/count`, statePath]) {
    const reply = await owner(
      page,
      path,
      authorization,
      { tenant, organization },
      path === statePath ? 'acknowledged' : undefined,
    );
    expect(reply).toMatchObject({ status: 403, cache: 'no-store' });
  }
}

test('named companies, exact frozen Inventory evidence and personal state @joined', async ({
  page,
  browser,
  baseURL,
}) => {
  const { authorization, selectCompany } = await signIn(page, 'production');
  await inboxState(page, authorization, 'unread');
  await toggle(page).press('Enter');
  await expect(badge(page)).toHaveText('1 unread');
  await expect(
    drawer(page).getByText('1 uncovered material in the saved plan.'),
  ).toBeVisible();
  const link = drawer(page).getByRole('link', {
    name: 'Open frozen shortage evidence',
  });
  await expect(link).toHaveAttribute('href', evidenceLink);
  const response = page.waitForResponse(origin + evidence);
  await link.press('Enter');
  const frozen = await response;
  expect(frozen.status()).toBe(200);
  expect(frozen.headers()['cache-control']).toBe('no-store');
  await expect(page).toHaveURL(evidenceLink);
  await expect(drawer(page)).toBeHidden();
  expect(await frozen.json()).toMatchObject({
    order_id: scope.order,
    line_id: scope.line,
    plan_id: scope.plan,
    shortages: [{ sku: 'NM-ENDPLATE', uncovered: '12' }],
  });
  await expect(
    page
      .getByRole('region')
      .filter({ has: page.locator('#historical-heading') })
      .getByRole('heading', { name: 'NM-ENDPLATE', exact: true }),
  ).toBeVisible();
  await inboxState(page, authorization, 'unread');
  const wrongPlan = evidence.replace(
    scope.plan,
    '00000000-0000-4000-8000-000000000001',
  );
  expect((await owner(page, wrongPlan, authorization)).status).toBe(409);

  await toggle(page).press('Enter');
  await drawer(page)
    .getByRole('button', { name: 'Mark as read' })
    .press('Enter');
  await expect(drawer(page).getByText('Read', { exact: true })).toBeVisible();
  await inboxState(page, authorization, 'read');
  await expect(badge(page)).toHaveText('0 unread');
  await drawer(page)
    .getByRole('button', { name: 'Acknowledge', exact: true })
    .press('Enter');
  await expect(
    drawer(page).getByText('Acknowledged', { exact: true }),
  ).toBeVisible();
  await inboxState(page, authorization, 'acknowledged');

  await drawer(page)
    .getByRole('button', { name: 'Close', exact: true })
    .press('Enter');
  await selectCompany(timber);
  await expect(badge(page)).toHaveText('Inbox access denied');
  await expect(
    page.getByRole('heading', { name: 'NM-ENDPLATE', exact: true }),
  ).toHaveCount(0);
  await verifyDenied(page, authorization, scope.tenant, timber.id);
  await verifyDenied(page, authorization, scope.foreignTenant, automation.id);
  const foreignEvidence = await owner(page, evidence, authorization, {
    tenant: scope.tenant,
    organization: timber.id,
  });
  expect(foreignEvidence.status).toBe(scope.joined ? 403 : 404);
  expect(
    (await owner(page, `${inbox}/count?unexpected=1`, authorization)).status,
  ).toBe(404);
  await selectCompany(automation);
  await expect(badge(page)).toHaveText('0 unread');

  for (const user of ['auditor', 'platform-monitor'] as const) {
    if (scope.joined && user === 'platform-monitor') continue;
    const context = await browser.newContext({ baseURL, locale: 'en-US' });
    try {
      const other = await context.newPage();
      const account = await signIn(other, user);
      if (user === 'auditor') {
        await inboxState(other, account.authorization, 'unread');
        await toggle(other).press('Enter');
        await expect(badge(other)).toHaveText('1 unread');
        await expect(
          drawer(other).getByText('Unread', { exact: true }),
        ).toBeVisible();
      } else {
        await expect(badge(other)).toHaveText('Inbox access denied');
        await verifyDenied(
          other,
          account.authorization,
          scope.tenant,
          automation.id,
        );
        expect(
          (await owner(other, evidence, account.authorization)).status,
        ).toBe(403);
      }
    } finally {
      await context.close();
    }
  }
});

for (const [user, state] of [
  ['production', 'acknowledged'],
  ['auditor', 'unread'],
] as const) {
  test(`${user} reads one retained alert after replay and Registry recreation @readback`, async ({
    page,
  }) => {
    const { authorization } = await signIn(page, user);
    await inboxState(page, authorization, state);
    // Refresh the badge after the durable has caught up; the sign-in probe
    // may have run while Registry was still warming up.
    await toggle(page).press('Enter');
    await expect(badge(page)).toHaveText(
      state === 'unread' ? '1 unread' : '0 unread',
    );
    await expect(
      drawer(page).getByText(state === 'unread' ? 'Unread' : 'Acknowledged', {
        exact: true,
      }),
    ).toBeVisible();
    await expect(
      drawer(page).getByRole('link', { name: 'Open frozen shortage evidence' }),
    ).toHaveAttribute('href', evidenceLink);
  });
}

test('omitting the public opt-in disables the Workspace inbox @disabled', async ({
  page,
}) => {
  const calls: string[] = [];
  page.on('request', (request) => {
    if (new URL(request.url()).pathname.startsWith(inbox))
      calls.push(request.method());
  });
  await signIn(page, 'production');
  await expect(badge(page)).toHaveText('Inbox disabled');
  await toggle(page).press('Enter');
  await expect(
    drawer(page).getByText('Inbox disabled', { exact: true }),
  ).toBeVisible();
  expect(calls).toEqual([]);
});
