import { randomUUID } from 'node:crypto';
import { expect, test, type Page } from '@playwright/test';
import articleFixture from './fixtures/article-unit-roles-v1.json';
import quoteFixture from './fixtures/supplier-quote-configured-units.json';
import { signIn, type Login } from './platform-supplier-quote';

async function openArticle(page: Page, id: string, name: string) {
  await page.getByRole('link', { name: 'erp4us', exact: true }).click();
  await page.getByRole('link', { name: 'Open products', exact: true }).click();
  await page.getByLabel('Article ID', { exact: true }).fill(id);
  await page.getByRole('button', { name: 'Retrieve article' }).press('Enter');
  await expect(page.getByRole('heading', { name })).toBeVisible();
  return page.getByRole('region', { name: 'Article units' });
}

async function configureStock(
  page: Page,
  unitId: string,
  unit: string,
  increment: string,
) {
  await page.getByRole('button', { name: 'Edit Article units' }).press('Enter');
  await page.getByLabel('Unit record ID').fill(unitId);
  await page
    .getByRole('button', { name: 'Find registered unit' })
    .press('Enter');
  await expect(
    page.getByText(`Unit verified and available to select: ${unit}`),
  ).toBeVisible();
  await page.getByLabel('Stock unit', { exact: true }).selectOption(unit);
  await page.getByLabel('Stock increment').fill(increment);
}

async function saveConfiguration(page: Page) {
  await page
    .getByRole('button', { name: 'Save unit configuration' })
    .press('Enter');
  await expect(
    page.getByText('Master Data saved the new unit configuration revision.'),
  ).toBeVisible();
}

export async function verifyConfiguredUnits(
  page: Page,
  stewardPage: Page,
  login: Login,
) {
  const [buyer, steward] = await Promise.all([
    signIn(page, 'production', login),
    signIn(stewardPage, 'catalog-steward', login),
  ]);
  for (const actor of [page, stewardPage]) {
    await actor
      .getByLabel('Company and organization')
      .selectOption({ label: 'NovaMotion' });
  }
  const api = page.request;
  const procurementPort = process.env.ERP4US_PROCUREMENT_PORT;
  if (!procurementPort)
    throw new Error(
      'Configured quote proof requires the isolated Procurement port',
    );
  // The pinned Workspace proxy does not expose this contract. Send the
  // actual buyer's browser-derived OIDC session straight to the owner.
  const draftPath = () =>
    `http://127.0.0.1:${procurementPort}/v1/procurement/supplier-quote-drafts/${randomUUID()}/configured-units`;
  const foreign = [
    { 'x-erp4us-tenant': 'a260610d-ebcf-4bb7-b871-9d221ace30a8' },
    { 'x-erp4us-organization': '2886c61e-85d8-4688-813a-b59c6641f9f8' },
  ];

  async function registerArticle(name: string) {
    const response = await api.post('/v1/articles:register', {
      headers: buyer,
      data: { sku: `UNITS-${randomUUID().slice(0, 8).toUpperCase()}`, name },
    });
    expect(response.status()).toBe(201);
    return (await response.json()).id as string;
  }
  async function registerUnit(code: string) {
    const response = await api.post('/v1/units:register', {
      headers: steward,
      data: { code },
    });
    expect(response.status()).toBe(201);
    return (await response.json()).id as string;
  }
  const packed = articleFixture.case_to_each;
  const articleId = await registerArticle('Configured case fixture');
  const articlePath = `/v1/articles/${articleId}`;
  const rolesPath = `${articlePath}/unit-roles`;
  const packPath = `${articlePath}/purchase-pack-rule`;
  const eaId = await registerUnit('EA');
  await registerUnit('CASE');
  const pack = await api.post(packPath, {
    headers: steward,
    data: packed.pack_command,
  });
  expect(pack.status()).toBe(201);
  const { rule_id } = await pack.json();
  const pinnedRoles = {
    ...packed.roles,
    article_id: articleId,
    purchase_pack_rule: { rule_id, revision: 1 },
  };
  const partners = await api.get('/v1/partners?role=supplier', {
    headers: buyer,
  });
  expect(partners.status()).toBe(200);
  const { items } = await partners.json();
  const partner = items.find(
    (item: { code: string }) => item.code === 'SUP-VECTORDRIVE',
  );
  expect(partner).toBeDefined();
  const supplier = { id: partner.id, code: partner.code, name: partner.name };
  const terms = {
    ...quoteFixture.calculation.terms,
    article_id: articleId,
    supplier_id: supplier.id,
  };
  const path = draftPath();
  const preview = `${path}/preview`;

  await test.step('Steward pins CASE in Article; buyer reads the pin but cannot configure it', async () => {
    expect(
      (await api.post(preview, { headers: buyer, data: terms })).status(),
    ).toBe(404);
    const units = await openArticle(
      stewardPage,
      articleId,
      'Configured case fixture',
    );
    await expect(
      units.getByText('No unit configuration is recorded for this Article.'),
    ).toBeVisible();
    await configureStock(stewardPage, eaId, 'EA', '1');
    await expect(units.getByText(/1 CASE = 12 EA/)).toBeVisible();
    await units.getByLabel('Purchasing default').selectOption('current');
    await units.getByLabel('Quantity increment', { exact: true }).fill('1');
    await saveConfiguration(stewardPage);

    const readback = await openArticle(
      page,
      articleId,
      'Configured case fixture',
    );
    await expect(
      readback.getByText('Pinned purchase pack revision'),
    ).toBeVisible();
    await expect(
      readback.getByRole('definition').filter({ hasText: /1 CASE = 12 EA/ }),
    ).toBeVisible();
    await expect(
      readback.getByRole('button', { name: 'Edit Article units' }),
    ).toHaveCount(0);
    const attemptedEdit = { ...packed.command, expected_revision: 1 };
    expect(
      (
        await api.post(rolesPath, { headers: buyer, data: attemptedEdit })
      ).status(),
    ).toBe(403);
    for (const scope of foreign) {
      const headers = { ...steward, ...scope };
      expect((await api.get(rolesPath, { headers })).status()).toBe(403);
      expect(
        (await api.post(rolesPath, { headers, data: attemptedEdit })).status(),
      ).toBe(403);
    }
    const current = await api.get(rolesPath, { headers: buyer });
    expect(current.status()).toBe(200);
    expect(await current.json()).toEqual(pinnedRoles);
  });

  async function review(target: string, quoteTerms: typeof terms) {
    const response = await api.post(`${target}/preview`, {
      headers: buyer,
      data: quoteTerms,
    });
    expect(response.status()).toBe(200);
    const { review_token, calculation } = await response.json();
    expect(typeof review_token === 'string' && review_token.length > 0).toBe(
      true,
    );
    return { command: { terms: quoteTerms, review_token }, calculation };
  }

  await test.step('Procurement binds exact CASE evidence, denies mismatches and replays the frozen draft', async () => {
    const { command, calculation } = await review(path, terms);
    const { sales: _sales, ...unitRoles } = pinnedRoles;
    expect(calculation).toEqual({
      ...quoteFixture.calculation,
      terms,
      supplier,
      unit_roles: unitRoles,
    });
    const mismatched = { ...terms, quantity: { value: '3', unit: 'CASE' } };
    expect(
      (
        await api.post(path, {
          headers: buyer,
          data: { ...command, terms: mismatched },
        })
      ).status(),
    ).toBe(409);
    for (const headers of [
      steward,
      ...foreign.map((scope) => ({ ...buyer, ...scope })),
    ]) {
      expect((await api.post(preview, { headers, data: terms })).status()).toBe(
        403,
      );
      expect((await api.post(path, { headers, data: command })).status()).toBe(
        403,
      );
    }
    expect((await api.get(path, { headers: buyer })).status()).toBe(404);
    const saved = await api.post(path, { headers: buyer, data: command });
    expect(saved.status()).toBe(201);
    const snapshot = {
      draft_id: new URL(path).pathname.split('/').at(-2),
      status: 'draft',
      calculation,
    };
    expect(await saved.json()).toEqual(snapshot);
    for (const headers of [
      steward,
      ...foreign.map((scope) => ({ ...buyer, ...scope })),
    ]) {
      expect((await api.get(path, { headers })).status()).toBe(403);
    }

    const pending = draftPath();
    const old = await review(pending, terms);
    const newerPack = await api.post(packPath, {
      headers: steward,
      data: {
        ...packed.pack_command,
        expected_revision: 1,
        stock_per_purchase: { value: '10', unit: 'EA' },
      },
    });
    expect(newerPack.status()).toBe(201);
    expect((await newerPack.json()).revision).toBe(2);
    expect((await review(pending, terms)).calculation).toEqual(calculation);

    const repin = await api.post(rolesPath, {
      headers: steward,
      data: {
        ...packed.command,
        expected_revision: 1,
        purchase: { pack_rule_revision: 2, increment: '1' },
      },
    });
    expect(repin.status()).toBe(201);
    expect(
      (await api.post(pending, { headers: buyer, data: old.command })).status(),
    ).toBe(409);
    expect((await api.get(pending, { headers: buyer })).status()).toBe(404);
    const fresh = await review(pending, terms);
    expect(fresh.calculation.unit_roles).toMatchObject({
      revision: 2,
      purchase_pack_rule: { rule_id, revision: 2 },
    });
    expect(fresh.calculation.stock_quantity).toEqual({
      value: '20',
      unit: 'EA',
    });
    expect(
      (
        await api.post(pending, { headers: buyer, data: fresh.command })
      ).status(),
    ).toBe(201);
    const read = await api.get(path, { headers: buyer });
    expect(read.status()).toBe(200);
    expect(await read.json()).toEqual(snapshot);
    const retry = await api.post(path, { headers: buyer, data: command });
    expect(retry.status()).toBe(200);
    expect(await retry.json()).toEqual(snapshot);
  });

  await test.step('Inherited KG roles retain the exact fractional quantity and reject off-increment terms', async () => {
    const kgArticle = await registerArticle('Configured mass fixture');
    const kgId = await registerUnit('KG');
    const units = await openArticle(
      stewardPage,
      kgArticle,
      'Configured mass fixture',
    );
    const stock = { unit: 'KG', increment: '0.005' };
    await configureStock(stewardPage, kgId, stock.unit, stock.increment);
    await saveConfiguration(stewardPage);
    await expect(
      units
        .getByRole('definition')
        .filter({ hasText: 'Uses stock unit and increment' }),
    ).toHaveCount(2);
    const inherited = { ...stock, stock_per_unit: '1' };
    const read = await api.get(`/v1/articles/${kgArticle}/unit-roles`, {
      headers: buyer,
    });
    expect(read.status()).toBe(200);
    expect(await read.json()).toEqual({
      article_id: kgArticle,
      tenant_id: pinnedRoles.tenant_id,
      organization_id: pinnedRoles.organization_id,
      revision: 1,
      stock,
      purchase: inherited,
      sales: inherited,
    });

    const kgPath = draftPath();
    const kgTerms = {
      ...terms,
      article_id: kgArticle,
      quantity: { value: '0.125', unit: 'KG' },
      unit_price: {
        amount: '4',
        currency: 'EUR',
        per: { value: '0.005', unit: 'KG' },
      },
    };
    const invalid = await api.post(`${kgPath}/preview`, {
      headers: buyer,
      data: {
        ...kgTerms,
        quantity: { value: '0.127', unit: 'KG' },
      },
    });
    expect(invalid.status()).toBe(422);
    const { command, calculation } = await review(kgPath, kgTerms);
    expect(calculation.unit_roles).toMatchObject({
      stock,
      purchase: inherited,
    });
    expect(calculation.unit_roles).not.toHaveProperty('purchase_pack_rule');
    expect(calculation.stock_quantity).toEqual(kgTerms.quantity);
    expect(calculation.rounded_net).toEqual({
      amount: '100.00',
      currency: 'EUR',
    });
    const saved = await api.post(kgPath, { headers: buyer, data: command });
    expect(saved.status()).toBe(201);
    const reopened = await api.get(kgPath, { headers: buyer });
    expect(reopened.status()).toBe(200);
    expect(await reopened.json()).toEqual(await saved.json());
  });
}
