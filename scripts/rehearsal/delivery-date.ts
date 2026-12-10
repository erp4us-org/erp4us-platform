import {
  expect,
  test,
  type Locator,
  type Page,
  type Request,
  type Response,
} from '@playwright/test';
import type { Terms } from '../src/procurement-terms-api';
import type { PurchaseBatch } from '../src/purchase-batch-api';

const sku = 'NM-ENDPLATE';
const requested = '2027-03-12';
const proposed = '2027-03-17';

function waitFor(page: Page, method: string, path: string, search?: string) {
  return page.waitForResponse((response) => {
    const url = new URL(response.url());
    return (
      response.request().method() === method &&
      url.pathname === path &&
      (search === undefined || url.search === search)
    );
  });
}

async function ownerHeaders(request: Request) {
  const headers: Record<string, string> = {};
  for (const name of [
    'authorization',
    'x-erp4us-tenant',
    'x-erp4us-organization',
  ]) {
    const value = await request.headerValue(name);
    if (!value) throw new Error(`Missing scoped browser header: ${name}`);
    headers[name] = value;
  }
  return headers;
}

function savedRow(page: Page, material: string) {
  return page
    .getByRole('table', { name: 'Saved draft purchase terms' })
    .getByRole('row')
    .filter({
      has: page.getByRole('rowheader', { name: material, exact: true }),
    });
}

export async function saveRequestedDate(page: Page, initial: Response) {
  return test.step('Enter a buyer date without writing until explicit save', async () => {
    expect(initial.status()).toBe(200);
    const draft: Terms = await initial.json();
    const matches = draft.lines.filter((line) => line.sku === sku);
    expect(matches).toHaveLength(1);
    const [target] = matches;
    expect(target.requested_delivery).toBeNull();
    const material = target.revision ? `${sku} · ${target.revision}` : sku;
    const row = savedRow(page, material);
    await expect(row).toContainText('No requested date recorded');
    const path = new URL(initial.url()).pathname;
    const writePath = path.replace('/v2/', '/v1/');
    const headers = await ownerHeaders(initial.request());
    const writes: string[] = [];
    const record = (request: Request) => {
      const { pathname } = new URL(request.url());
      if (
        /^\/v[12]\/procurement\//.test(pathname) &&
        !['GET', 'HEAD', 'OPTIONS'].includes(request.method())
      )
        writes.push(`${request.method()} ${pathname}`);
    };
    const save = page.getByRole('button', {
      name: 'Save draft purchase terms',
    });
    page.on('request', record);
    try {
      await page
        .getByLabel(`New requested delivery date ${material}`, { exact: true })
        .fill(requested);
      await expect(save).toBeEnabled();
      await expect(row).toContainText('No requested date recorded');
      const unchanged = await page.request.get(path, { headers });
      expect(unchanged.status()).toBe(200);
      expect(await unchanged.json()).toEqual(draft);
      expect(writes).toEqual([]);

      const termsRevision = draft.revision + 1;
      const saved = waitFor(page, 'POST', writePath);
      const readback = waitFor(
        page,
        'GET',
        path,
        `?expected_revision=${termsRevision}`,
      );
      await save.click();
      expect((await saved).status()).toBe(201);
      const actor = process.env.ERP4US_TEST_CONFIRMATION_BUYER;
      expect(actor).toBeTruthy();
      const evidence = {
        date: requested,
        actor_id: actor,
        terms_revision: termsRevision,
      };
      const expected = {
        ...draft,
        revision: termsRevision,
        lines: draft.lines.map((line) =>
          line === target ? { ...line, requested_delivery: evidence } : line,
        ),
      };
      const verified = await readback;
      expect(verified.status()).toBe(200);
      expect(await verified.json()).toEqual(expected);
      await expect(row).toContainText('March 12, 2027');
      expect(writes).toEqual([`POST ${writePath}`]);
      return {
        path,
        expected,
        evidence,
        material,
        materialRevision: target.revision,
      };
    } finally {
      page.off('request', record);
    }
  });
}

export async function reopenRequestedDate(
  page: Page,
  saved: Awaited<ReturnType<typeof saveRequestedDate>>,
  reopen: () => Promise<void>,
) {
  await test.step('Reopen the draft and verify owner date provenance before approval', async () => {
    const readback = waitFor(page, 'GET', saved.path, '');
    await reopen();
    const verified = await readback;
    expect(verified.status()).toBe(200);
    expect(await verified.json()).toEqual(saved.expected);
    const row = savedRow(page, saved.material);
    await expect(row.locator('time')).toHaveAttribute('datetime', requested);
    await expect(row).toContainText(`Recorded by: ${saved.evidence.actor_id}`);
    await expect(row).toContainText(
      `Terms revision of the request: ${saved.evidence.terms_revision}`,
    );
  });
}

export async function readIssuedBatch(response: Response) {
  expect(response.status()).toBe(200);
  const batch: PurchaseBatch = await response.json();
  return {
    batch,
    orders: new URL(response.url()).pathname,
    headers: await ownerHeaders(response.request()),
  };
}

export async function reopenIssuedReservation(
  page: Page,
  { batch, orders }: Awaited<ReturnType<typeof readIssuedBatch>>,
  reopen: () => Promise<void>,
) {
  await test.step('Finish the reservation owner reads before reviewing delivery dates', async () => {
    const [issued, proposal] = await Promise.all([
      waitFor(page, 'GET', orders, ''),
      waitFor(page, 'GET', `/v1/procurement/proposals/by-plan/${batch.plan_id}`, ''),
      reopen(),
    ]);
    expect(issued.status()).toBe(200);
    expect(await issued.json()).toEqual(batch);
    expect(proposal.status()).toBe(200);
    expect(await proposal.json()).toMatchObject({
      plan_id: batch.plan_id,
      proposal_id: batch.proposal_id,
      order_id: batch.order_id,
      line_id: batch.line_id,
    });
  });
}

export async function verifyDeliveryDateReview(
  page: Page,
  issued: Locator,
  { batch, orders, headers }: Awaited<ReturnType<typeof readIssuedBatch>>,
  saved: Awaited<ReturnType<typeof saveRequestedDate>>,
) {
  expect(batch).toMatchObject({
    plan_id: saved.expected.plan_id,
    proposal_id: saved.expected.proposal_id,
    terms_revision: saved.evidence.terms_revision,
  });
  const [order] = batch.purchase_orders;
  const lines = order.lines.filter(
    (item) => item.sku === sku && item.revision === saved.materialRevision,
  );
  expect(lines).toHaveLength(1);
  const [line] = lines;
  const applyPath = `${orders}/${order.purchase_order_id}/lines/${line.purchase_line_id}/supplier-confirmation`;
  const readPath = applyPath.replace('/v1/', '/v2/');
  const previewPath = `${orders.replace('/v1/', '/v2/')}/confirmation-preview`;
  const readState = async () => {
    const state = await page.request.get(readPath, { headers });
    expect(state.status()).toBe(200);
    return state.json();
  };
  const before = await readState();
  expect(before).toEqual({
    revision: 0,
    confirmed_delivery_date: null,
    requested_delivery: saved.evidence,
  });

  const calls: string[] = [];
  const record = (request: Request) => {
    const path = new URL(request.url()).pathname;
    if (/^\/v[12]\/procurement\//.test(path))
      calls.push(`${request.method()} ${path}`);
  };
  const apply = page.getByRole('button', { name: 'Confirm and apply date' });
  page.on('request', record);
  try {
    await test.step('Navigate from the exact issued line without previewing or writing', async () => {
      const material = line.revision ? `${line.sku} · ${line.revision}` : line.sku;
      const reviewLink = issued.getByRole('link', {
        name: `Review delivery dates: ${material}`,
        exact: true,
      });
      await expect(reviewLink).toBeVisible();
      await reviewLink.press('Enter');
      await expect(page.getByLabel('Plan ID')).toHaveValue(batch.plan_id);
      await expect(page.getByLabel('Purchase order ID')).toHaveValue(
        order.purchase_order_id,
      );
      await expect(page.getByLabel('Purchase line ID')).toHaveValue(
        line.purchase_line_id,
      );
      await expect(
        page.getByLabel('How to enter the confirmation'),
      ).toHaveValue('direct');
      await expect(page.getByLabel('Supplier code')).toHaveValue('');
      await expect(page.getByLabel('Entered quantity')).toHaveValue('');
      await expect(page.getByLabel('Proposed confirmed date')).toHaveValue('');
      await expect(apply).toHaveCount(0);
      expect(await readState()).toEqual(before);
      expect(calls).toEqual([]);
    });

    await test.step('Compare 12 and 17 March in the browser with read-only v2 evidence', async () => {
      await page.getByLabel('Supplier code').fill(order.supplier.code);
      await page.getByLabel('Entered quantity').fill(line.pieces);
      await page.getByLabel('Proposed confirmed date').fill(proposed);
      const preview = waitFor(page, 'POST', previewPath);
      const verified = waitFor(page, 'GET', readPath);
      await page.getByRole('button', { name: 'Preview evidence' }).click();
      expect((await preview).status()).toBe(200);
      expect((await verified).status()).toBe(200);
      const review = page.getByRole('region', {
        name: 'Review the supplier confirmation',
      });
      for (const fact of [
        `Requested delivery date ${requested}`,
        'Current confirmed date None recorded',
        `Proposed confirmed date ${proposed}`,
        'Proposed versus requested 5 days later',
      ]) {
        await expect(review).toContainText(fact, { useInnerText: true });
      }
      await review
        .getByText('Issued line details and source excerpt', { exact: true })
        .click();
      await expect(review).toContainText(
        'Verified against approved purchase terms',
        { useInnerText: true },
      );
      await expect(review).toContainText(
        `Terms revision of the request ${batch.terms_revision}`,
        { useInnerText: true },
      );
      await expect(apply).toBeEnabled();
      expect(await readState()).toEqual(before);
      expect(calls).toEqual([`POST ${previewPath}`, `GET ${readPath}`]);
    });

    await test.step('Apply explicitly and re-read the recorded date and original request', async () => {
      const applied = waitFor(page, 'POST', applyPath);
      await apply.click();
      expect((await applied).status()).toBe(201);
      await expect(
        page.getByRole('region', { name: 'Recorded supplier confirmation' }),
      ).toContainText(`Recorded confirmed date ${proposed}`, {
        useInnerText: true,
      });
      expect(await readState()).toEqual({
        ...before,
        revision: 1,
        confirmed_delivery_date: proposed,
      });
      const unchanged = await page.request.get(orders, { headers });
      expect(unchanged.status()).toBe(200);
      expect(await unchanged.json()).toEqual(batch);
      expect(calls).toEqual([
        `POST ${previewPath}`,
        `GET ${readPath}`,
        `POST ${applyPath}`,
      ]);
    });
  } finally {
    page.off('request', record);
  }
}
