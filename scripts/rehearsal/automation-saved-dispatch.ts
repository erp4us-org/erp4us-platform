import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { expect, test, type Page } from '@playwright/test';
import { fillKeycloakLogin } from './support/preview-browser';
import { openWorkspaceAccess } from './support/workspace-preferences';

const origin = 'http://127.0.0.1:14200';
const issuer = 'https://127.0.0.1:19443/realms/erp4us-execution';
const reader = 'synthetic-automation-confirmer';
const receiver = 'synthetic-automation-receiver';
const signInMessage = 'Sign in through Local demo access to review this saved dispatch.';
const deniedMessage = 'where you have permission to open this record';

type Evidence = {
  tenant: string;
  organization: string;
  foreignTenant: string;
  foreignOrganization: string;
  record: {
    order_id: string;
    line_id: string;
    dispatch_id: string;
    posting_id: string;
    posted_at: string;
  };
};

test.use({ ignoreHTTPSErrors: true, actionTimeout: 10_000 }); // Disposable Keycloak certificate.

async function signIn(page: Page, actor: string) {
  const identity = process.env.ERP4US_IDENTITY_DIR;
  if (!identity) throw new Error('Missing disposable Keycloak identity directory');
  const passwords: Record<string, string> = JSON.parse(
    readFileSync(join(identity, 'credentials.json'), 'utf8'),
  );
  try {
    const [session] = await Promise.all([
      page.waitForResponse(`${origin}/v1/session`, { timeout: 20_000 }),
      fillKeycloakLogin(page, issuer, actor, passwords[actor]),
    ]);
    const bearer = await session.request().headerValue('authorization');
    if (session.status() === 200 && bearer?.startsWith('Bearer ')) return bearer;
  } catch {
    // Keep credentials, tokens and callback URLs out of error output.
    throw new Error(`Disposable Keycloak login failed for ${actor}`);
  }
  throw new Error(`Missing verified browser session for ${actor}`);
}

async function assertOwnerDenial(
  page: Page, path: string, bearer: string, tenant: string, organization: string, reason: string,
) {
  const response = await page.request.get(`${origin}${path}`, {
    headers: {
      authorization: bearer,
      'x-erp4us-tenant': tenant,
      'x-erp4us-organization': organization,
    },
    maxRedirects: 0,
    timeout: 10_000,
  }).catch(() => {
    throw new Error(`Sales dispatch denial request failed: ${reason}`);
  });
  expect(response.status(), reason).toBe(403);
  await response.dispose();
}

test('real OIDC: Workspace finds and reopens the owner-posted Automation dispatch', async ({
  page,
  browser,
}) => {
  test.setTimeout(120_000);
  const path = process.env.ERP4US_AUTOMATION_SAVED_DISPATCH;
  if (!path) throw new Error('Missing owner-verified Automation dispatch evidence');
  const { tenant, organization, foreignTenant, foreignOrganization, record }: Evidence =
    JSON.parse(readFileSync(path, 'utf8'));
  const { order_id: order, line_id: line, dispatch_id: dispatch } = record;
  const scopeQuery = new URLSearchParams({ tenant, organization });
  const review = `/shipment-reviews/${order}/${line}/${dispatch}`;
  const bookmark = `${review}?${scopeQuery}`;
  const lookup = `/shipment-reviews/lookup/${order}/${line}?${scopeQuery}`;
  const ownerPath = `/v1/sales/orders/${order}/lines/${line}/dispatch`;
  const requests: string[] = [];

  function watchDispatchReads(target: Page) {
    target.on('request', (request) => {
      if (new URL(request.url()).pathname === ownerPath) requests.push(request.method());
    });
  }

  async function checkRead(target: Page, bearer: string, open: () => Promise<void>) {
    const [sales] = await Promise.all([
      target.waitForResponse(`${origin}${ownerPath}`, { timeout: 20_000 }),
      open(),
    ]);
    expect(sales.status()).toBe(200);
    expect(await sales.request().headerValue('x-erp4us-tenant')).toBe(tenant);
    expect(await sales.request().headerValue('x-erp4us-organization')).toBe(organization);
    expect((await sales.request().headerValue('authorization')) === bearer).toBe(true);
    expect(await sales.json()).toEqual(record);
    const posted = target.getByRole('region', { name: 'Dispatched — Inventory stock posted' });
    await expect(posted).toContainText('NM2-AUT-00002/A');
    await expect(posted.getByText(dispatch, { exact: true })).toBeVisible();
    await expect(posted.locator('dd').filter({ hasText: /^3 EA$/ })).toBeVisible();
    const posting = posted.locator('dd').filter({ hasText: record.posting_id });
    await expect(posting.locator('time')).toHaveAttribute('datetime', record.posted_at);
    await expect(posting.locator('time')).toHaveText(record.posted_at);
  }

  watchDispatchReads(page);
  await page.goto('/local-access');
  const bearer = await signIn(page, reader);
  const search = page.getByRole('textbox', { name: 'What do you want to do?' });
  await search.fill(`Show saved shipment ${order} ${line}`);
  await checkRead(page, bearer, () => search.press('Enter'));
  await expect(page).toHaveURL(`${origin}${lookup}`);
  const exact = page.getByRole('link', { name: 'Open saved shipment review' });
  await expect(exact).toHaveAttribute('href', bookmark);
  await checkRead(page, bearer, () => exact.press('Enter'));
  await expect(page).toHaveURL(`${origin}${bookmark}`);

  for (const [wrongTenant, wrongOrganization, reason] of [
    [foreignTenant, organization, 'wrong tenant'],
    [tenant, foreignOrganization, 'wrong organization'],
  ]) {
    const wrongScope = new URLSearchParams({ tenant: wrongTenant, organization: wrongOrganization });
    // Keep the current OIDC session while changing the bookmark's scope.
    await page.evaluate((href) => {
      history.pushState(null, '', href);
      dispatchEvent(new PopStateEvent('popstate'));
    }, `${review}?${wrongScope}`);
    await expect(page.getByRole('main')).toContainText(deniedMessage);
    await expect(page.getByText(record.posting_id)).toHaveCount(0);
    await assertOwnerDenial(page, ownerPath, bearer, wrongTenant, wrongOrganization, reason);
  }

  for (const actor of [reader, receiver]) {
    const context = await browser.newContext({ baseURL: origin, ignoreHTTPSErrors: true, locale: 'en-US' });
    try {
      const fresh = await context.newPage();
      watchDispatchReads(fresh);
      await fresh.goto(bookmark);
      await expect(fresh.getByRole('main')).toContainText(signInMessage);
      await openWorkspaceAccess(fresh, { keyboard: true });
      if (actor === reader) {
        const [sales, reopenedBearer] = await Promise.all([
          fresh.waitForResponse(`${origin}${ownerPath}`, { timeout: 25_000 }),
          signIn(fresh, actor),
        ]);
        expect(sales.status()).toBe(200);
        expect((await sales.request().headerValue('authorization')) === reopenedBearer).toBe(true);
        expect(await sales.json()).toEqual(record);
        await expect(fresh.getByRole('region', { name: 'Dispatched — Inventory stock posted' })).toContainText(record.posting_id);
      } else {
        const deniedBearer = await signIn(fresh, actor);
        await expect(fresh.getByRole('main')).toContainText(deniedMessage);
        await expect(fresh.getByText(record.posting_id)).toHaveCount(0);
        await assertOwnerDenial(fresh, ownerPath, deniedBearer, tenant, organization, 'receiver without Sales read');
      }
      await expect(fresh).toHaveURL(`${origin}${bookmark}`);
    } finally {
      await context.close();
    }
  }
  expect(requests).toEqual(['GET', 'GET', 'GET']);
  console.log('Workspace found the same Automation dispatch: 3 EA posted, exact posting ID/time, bookmark return and scope/role denials');
});
