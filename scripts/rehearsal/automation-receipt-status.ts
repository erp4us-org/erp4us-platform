import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { expect, test, type Page } from '@playwright/test';
import { fillKeycloakLogin } from './support/preview-browser';
import { openWorkspaceAccess } from './support/workspace-preferences';

const origin = 'http://127.0.0.1:4200';
const issuer = 'https://127.0.0.1:9443/realms/erp4us-preview';
const buyer = 'synthetic-automation-proposal-reader';
const receiver = 'synthetic-automation-receiver';
const action = 'Check receipt status: NM2-AUT-00001';

type Checkpoint = {
  selection: {
    tenant: string;
    organization: string;
    plan: string;
    batch: string;
    order: string;
    line: string;
    foreignTenant: string;
    foreignOrganization: string;
    directory?: { purchase_order_number: string };
  };
  observation: { through_receipt_sequence: number; projected_at: string };
};

test.use({ ignoreHTTPSErrors: true, actionTimeout: 10_000 }); // Disposable Keycloak certificate.

async function openBookmark(page: Page, bookmark: string, actor: string) {
  const identity = process.env.ERP4US_IDENTITY_DIR;
  if (!identity)
    throw new Error('Missing disposable Keycloak identity directory');
  const passwords: Record<string, string> = JSON.parse(
    readFileSync(join(identity, 'credentials.json'), 'utf8'),
  );
  await page.goto(bookmark);
  await expect(page.getByRole('main')).toContainText(
    'Sign in to open this issued purchase review.',
  );
  try {
    await openWorkspaceAccess(page, { keyboard: true });
    const [session] = await Promise.all([
      page.waitForResponse(`${origin}/v1/session`, { timeout: 20_000 }),
      fillKeycloakLogin(page, issuer, actor, passwords[actor]),
    ]);
    const bearer = await session.request().headerValue('authorization');
    if (session.status() === 200 && bearer?.startsWith('Bearer ')) {
      await expect(page).toHaveURL(`${origin}${bookmark}`);
      return bearer;
    }
  } catch {
    // Omit fixture credentials, access tokens and callback URLs from errors.
    throw new Error(`Disposable Keycloak bookmark login failed for ${actor}`);
  }
  throw new Error(`Missing verified browser session for ${actor}`);
}

async function assertDenied(
  page: Page,
  path: string,
  bearer: string,
  tenant: string,
  organization: string,
  reason: string,
) {
  const response = await page.request
    .get(`${origin}${path}`, {
      headers: {
        authorization: bearer,
        'x-erp4us-tenant': tenant,
        'x-erp4us-organization': organization,
      },
      maxRedirects: 0,
      timeout: 10_000,
    })
    .catch(() => {
      throw new Error(`Receipt status denial request failed: ${reason}`);
    });
  expect(response.status(), reason).toBe(403);
  await response.dispose();
}

test('real OIDC: buyer reads the scoped Automation receipt checkpoint', async ({
  page,
  browser,
}) => {
  test.setTimeout(90_000);
  const raw = process.env.ERP4US_AUTOMATION_RECEIPT_CHECKPOINT;
  if (!raw) throw new Error('Missing live Automation receipt checkpoint');
  const { selection, observation }: Checkpoint = JSON.parse(raw);
  const { tenant, organization, plan, batch, order, line } = selection;
  const sequence = observation.through_receipt_sequence;
  expect([1, 2]).toContain(sequence);
  const [received, open] = sequence === 1 ? ['1', '3'] : ['4', '0'];
  const bookmark = `/issued-purchases/${plan}/${batch}?${new URLSearchParams({ tenant, organization })}`;
  const batchPath = `/v1/procurement/proposals/by-plan/${plan}/purchase-orders`;
  const receiptPath = `${batchPath}/${order}/lines/${line}/receipt-status`;
  const requestMethods: string[] = [];
  page.on('request', (request) => {
    if (new URL(request.url()).pathname === receiptPath) {
      requestMethods.push(request.method());
    }
  });

  const [issued, bearer] = await Promise.all([
    page.waitForResponse(`${origin}${batchPath}`, { timeout: 60_000 }),
    openBookmark(page, bookmark, buyer),
  ]);
  expect(issued.status()).toBe(200);
  const issuedBatch = await issued.json();
  expect(issuedBatch).toMatchObject({
    batch_id: batch,
    plan_id: plan,
    purchase_orders: [
      {
        purchase_order_id: order,
        lines: [{ purchase_line_id: line, sku: 'NM2-AUT-00001' }],
      },
    ],
  });
  const panel = page.locator('erp-purchase-receipt-status');
  const check = panel.getByRole('button', { name: action, exact: true });
  await expect(check).toBeVisible();
  expect(requestMethods).toEqual([]);
  const [receipt] = await Promise.all([
    page.waitForResponse(`${origin}${receiptPath}`, { timeout: 10_000 }),
    check.press('Enter'),
  ]);
  expect(receipt.status()).toBe(200);
  const request = receipt.request();
  expect(await request.headerValue('x-erp4us-tenant')).toBe(tenant);
  expect(await request.headerValue('x-erp4us-organization')).toBe(organization);
  expect((await request.headerValue('authorization')) === bearer).toBe(true);
  expect(await receipt.json()).toEqual({
    purchase_order_id: order,
    purchase_line_id: line,
    state: 'observed',
    unit: 'EA',
    ordered_pieces: '4',
    received_pieces: received,
    open_pieces: open,
    through_receipt_sequence: sequence,
    projected_at: observation.projected_at,
  });
  await expect(panel.locator('dd')).toHaveText([
    '4 EA',
    `${received} EA`,
    `${open} EA`,
  ]);
  await expect(panel).toContainText(`Through receipt sequence ${sequence}`);
  await expect(panel.locator('time')).toHaveAttribute(
    'datetime',
    observation.projected_at,
  );

  if (sequence === 1) {
    await assertDenied(
      page,
      receiptPath,
      bearer,
      selection.foreignTenant,
      organization,
      'wrong tenant',
    );
    await assertDenied(
      page,
      receiptPath,
      bearer,
      tenant,
      selection.foreignOrganization,
      'wrong organization',
    );
    const context = await browser.newContext({
      baseURL: origin,
      ignoreHTTPSErrors: true,
    });
    try {
      const denied = await context.newPage();
      const receiverBearer = await openBookmark(denied, bookmark, receiver);
      await expect(denied.getByRole('main')).toContainText(
        'where you have permission to open this record',
      );
      await expect(denied.getByRole('button', { name: action })).toHaveCount(0);
      await assertDenied(
        denied,
        receiptPath,
        receiverBearer,
        tenant,
        organization,
        'receiver without order read',
      );
    } finally {
      await context.close();
    }
  }
  expect(requestMethods).toEqual(['GET']);
  if (selection.directory) {
    const number = selection.directory.purchase_order_number;
    await page.getByRole('link', { name: 'Purchase orders', exact: true }).click();
    const reference = page.getByLabel('Order number or ID');
    await reference.fill(number);
    const [directory] = await Promise.all([
      page.waitForResponse(response => {
        const url = new URL(response.url());
        return url.origin === origin && url.pathname === '/v1/procurement/purchase-orders'
          && url.searchParams.get('purchase_order_number') === number
          && response.request().method() === 'GET';
      }),
      page.getByRole('button', { name: 'Find orders', exact: true }).click(),
    ]);
    expect(directory.status()).toBe(200);
    expect(await directory.request().headerValue('x-erp4us-tenant')).toBe(tenant);
    expect(await directory.request().headerValue('x-erp4us-organization')).toBe(organization);
    expect(await directory.request().headerValue('authorization') === bearer).toBe(true);
    expect(await directory.json()).toEqual({ items: [selection.directory], next_cursor: null });
    await page.getByRole('link', { name: number, exact: true }).click();
    await expect(page.getByRole('heading', { name: number, exact: true })).toBeVisible();
    await page.getByText('Order provenance', { exact: true }).click();
    const issuedBatchLink = page.getByRole('link', { name: 'Open issued batch', exact: true });
    await expect(issuedBatchLink).toHaveAttribute('href', bookmark);
    const [reopened] = await Promise.all([
      page.waitForResponse(`${origin}${batchPath}`, { timeout: 10_000 }),
      issuedBatchLink.click(),
    ]);
    await expect(page).toHaveURL(`${origin}${bookmark}`);
    expect(reopened.status()).toBe(200);
    expect(await reopened.json()).toEqual(issuedBatch);
  }
  console.log(
    `Workspace verified ordered/received/open 4/${received}/${open} EA at receipt sequence ${sequence}` +
      (sequence === 1
        ? '; receiver, wrong tenant and wrong organization denied'
        : ''),
  );
});
