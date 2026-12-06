import { randomUUID } from 'node:crypto';
import {
  expect,
  test,
  type Locator,
  type Page,
  type Request,
  type Response,
} from '@playwright/test';

const sku = 'NM-ENDPLATE';
const requested = '2027-03-12';
const proposed = '2027-03-17';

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

export async function saveRequestedDate(page: Page, saved: Response) {
  await test.step('Record the requested date through the terms owner before either approval', async () => {
    expect(saved.status()).toBe(201);
    const draft: {
      revision: number;
      lines: {
        sku: string;
        revision: string | null;
        supplier: { id: string };
        unit_price: string;
      }[];
    } = await saved.json();
    expect(draft.lines.filter((line) => line.sku === sku)).toHaveLength(1);
    // The pinned UI cannot edit requested dates before issuance. Use its
    // authenticated preparer session and the owner's complete terms command.
    const updated = await page.request.post(new URL(saved.url()).pathname, {
      headers: await ownerHeaders(saved.request()),
      data: {
        expected_revision: draft.revision,
        command_id: randomUUID(),
        lines: draft.lines.map(
          ({ sku: lineSku, revision, supplier, unit_price }) => ({
            sku: lineSku,
            revision,
            supplier_id: supplier.id,
            unit_price,
            ...(lineSku === sku ? { requested_delivery_date: requested } : {}),
          }),
        ),
      },
    });
    expect(updated.status()).toBe(201);
    expect(await updated.json()).toMatchObject({
      revision: draft.revision + 1,
    });
  });
}

export async function verifyDeliveryDateReview(
  page: Page,
  issued: Locator,
  response: Response,
) {
  const batch = await response.json();
  const [order] = batch.purchase_orders;
  const line = order.lines.find((item: { sku: string }) => item.sku === sku);
  expect(line).toBeDefined();
  const orders = new URL(response.url()).pathname;
  const applyPath = `${orders}/${order.purchase_order_id}/lines/${line.purchase_line_id}/supplier-confirmation`;
  const readPath = applyPath.replace('/v1/', '/v2/');
  const previewPath = `${orders.replace('/v1/', '/v2/')}/confirmation-preview`;
  const headers = await ownerHeaders(response.request());
  const readState = async () => {
    const state = await page.request.get(readPath, { headers });
    expect(state.status()).toBe(200);
    return state.json();
  };
  const before = await readState();
  expect(process.env.ERP4US_TEST_CONFIRMATION_BUYER).toBeTruthy();
  expect(before).toEqual({
    revision: 0,
    confirmed_delivery_date: null,
    requested_delivery: {
      date: requested,
      actor_id: process.env.ERP4US_TEST_CONFIRMATION_BUYER,
      terms_revision: batch.terms_revision,
    },
  });

  const calls: string[] = [];
  const record = (request: Request) => {
    const path = new URL(request.url()).pathname;
    if (/^\/v[12]\/procurement\//.test(path))
      calls.push(`${request.method()} ${path}`);
  };
  const waitFor = (method: string, path: string) =>
    page.waitForResponse(
      (result) =>
        result.request().method() === method &&
        new URL(result.url()).pathname === path,
    );
  const apply = page.getByRole('button', { name: 'Confirm and apply date' });
  page.on('request', record);
  try {
    await test.step('Navigate from the exact issued line without previewing or writing', async () => {
      await issued
        .getByRole('link', { name: `Review delivery dates: ${sku}` })
        .press('Enter');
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
      const preview = waitFor('POST', previewPath);
      const verified = waitFor('GET', readPath);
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
      const applied = waitFor('POST', applyPath);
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
