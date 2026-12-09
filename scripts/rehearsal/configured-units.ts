import { randomUUID } from 'node:crypto';
import { expect, test, type Page } from '@playwright/test';
import articleFixture from './fixtures/article-unit-roles-v1.json';
import quoteFixture from './fixtures/supplier-quote-configured-units.json';
import {
  fillSupplierQuote,
  quoteDrafts,
  quoteTitle,
  retryButton,
} from './support/supplier-quote';
import {
  assistSend,
  expectBuyerRequest,
  explicitQuote,
  observe,
  observeDraftPosts,
  prepareQuote,
  signIn,
  type Login,
} from './platform-supplier-quote';

type Terms = typeof quoteFixture.calculation.terms;
type Snapshot = typeof quoteFixture;
const configuredPath = (id: string) => `${quoteDrafts}${id}/configured-units`;
const previewRoute = new RegExp(`^${configuredPath('[0-9a-f-]{36}')}/preview$`);

function configuredQuote(page: Page, authorization: string) {
  const review = page.getByRole('region', {
    name: 'Procurement review with configured Article units',
  });
  const save = page.getByRole('button', {
    name: 'Save non-binding draft with configured units',
  });
  const saved = page.getByRole('region', {
    name: 'Saved draft with configured Article units',
  });
  const posts = observeDraftPosts(page);
  return {
    review,
    save,
    saved,
    posts,
    async preview(terms: Terms, status = 200) {
      const observed = observe(page, 'POST', previewRoute);
      await page
        .getByRole('button', { name: 'Review with configured Article units' })
        .press('Enter');
      const response = await observed;
      expect(response.status()).toBe(status);
      await expectBuyerRequest(response, authorization);
      expect(response.request().postDataJSON()).toEqual(terms);
      const path = new URL(response.url()).pathname.slice(
        0,
        -'/preview'.length,
      );
      return {
        path,
        id: path.slice(quoteDrafts.length).split('/')[0],
        evidence: status === 200 ? await response.json() : undefined,
      };
    },
    async confirm(path: string, terms: Terms, token: string, status = 201) {
      const observed = observe(page, 'POST', path);
      await save.press('Enter');
      const response = await observed;
      expect(response.status()).toBe(status);
      await expectBuyerRequest(response, authorization);
      const command = response.request().postDataJSON();
      expect(command.terms).toEqual(terms);
      expect(command.review_token === token).toBe(true);
      return status === 201 ? response.json() : undefined;
    },
    async reopen(snapshot: Snapshot, values: string[]) {
      await page.getByRole('link', { name: 'erp4us', exact: true }).click();
      await page.getByRole('link', { name: quoteTitle }).click();
      await page.getByLabel('Saved draft ID').fill(snapshot.draft_id);
      const observed = observe(page, 'GET', configuredPath(snapshot.draft_id));
      await page
        .getByRole('button', { name: 'Read draft with configured units' })
        .press('Enter');
      const response = await observed;
      expect(response.status()).toBe(200);
      await expectBuyerRequest(response, authorization);
      expect(await response.json()).toEqual(snapshot);
      await expect(
        page.getByText('Procurement returned the original saved evidence.'),
      ).toBeVisible();
      for (const value of [snapshot.draft_id, ...values]) {
        await expect(
          saved.getByText(value, { exact: true }).first(),
        ).toBeVisible();
      }
    },
  };
}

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
  const quote = configuredQuote(page, buyer.authorization);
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
  await test.step('Steward pins CASE in Article; buyer reads the pin but cannot configure it', async () => {
    expect(
      (
        await api.post(`${configuredPath(randomUUID())}/preview`, {
          headers: buyer,
          data: terms,
        })
      ).status(),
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
    await stewardPage
      .getByRole('link', { name: 'erp4us', exact: true })
      .click();
    await expect(stewardPage).toHaveURL(/\/$/);
    await expect(
      stewardPage.getByRole('link', { name: quoteTitle }),
    ).toHaveCount(0);
  });

  await test.step('Buyer reviews and saves CASE; a changed Article pin forces fresh browser review', async () => {
    await page.getByRole('link', { name: 'erp4us', exact: true }).click();
    await expect(page.getByRole('button', { name: assistSend })).toHaveCount(0);
    await page.getByRole('link', { name: quoteTitle }).click();
    await fillSupplierQuote(page, terms);
    const { path, id, evidence } = await quote.preview(terms);
    const { calculation, review_token } = evidence;
    const command = { terms, review_token };
    const preview = `${path}/preview`;
    const { sales: _sales, ...unitRoles } = pinnedRoles;
    expect(calculation).toEqual({
      ...quoteFixture.calculation,
      terms,
      supplier,
      unit_roles: unitRoles,
    });
    for (const value of [
      '24 EA',
      '1 CASE = 12 EA',
      'EUR 0.45 per 100 EA',
      'EUR 0.108',
      'EUR 0.11',
    ]) {
      await expect(
        quote.review.getByText(value, { exact: true }).first(),
      ).toBeVisible();
    }
    expect(quote.posts).toEqual([preview]);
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
    const snapshot = { draft_id: id, status: 'draft', calculation };
    expect(await quote.confirm(path, terms, review_token)).toEqual(snapshot);
    await expect(quote.saved).toContainText(id);
    for (const headers of [
      steward,
      ...foreign.map((scope) => ({ ...buyer, ...scope })),
    ]) {
      expect((await api.get(path, { headers })).status()).toBe(403);
    }

    const { path: pending, evidence: old } = await quote.preview(terms);
    expect(old.calculation).toEqual(calculation);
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
    const unchanged = await api.post(`${pending}/preview`, {
      headers: buyer,
      data: terms,
    });
    expect(unchanged.status()).toBe(200);
    expect((await unchanged.json()).calculation).toEqual(calculation);

    const repin = await api.post(rolesPath, {
      headers: steward,
      data: {
        ...packed.command,
        expected_revision: 1,
        purchase: { pack_rule_revision: 2, increment: '1' },
      },
    });
    expect(repin.status()).toBe(201);
    await quote.confirm(pending, terms, old.review_token, 409);
    await expect(page.getByText(/review is stale/)).toBeVisible();
    await expect(quote.save).toHaveCount(0);
    expect((await api.get(pending, { headers: buyer })).status()).toBe(404);
    const {
      path: freshPath,
      id: freshId,
      evidence: fresh,
    } = await quote.preview(terms);
    expect(freshPath).not.toBe(pending);
    expect(fresh.calculation.unit_roles).toMatchObject({
      revision: 2,
      purchase_pack_rule: { rule_id, revision: 2 },
    });
    expect(fresh.calculation.stock_quantity).toEqual({
      value: '20',
      unit: 'EA',
    });
    await expect(
      quote.review.getByText('1 CASE = 10 EA', { exact: true }),
    ).toBeVisible();
    expect(await quote.confirm(freshPath, terms, fresh.review_token)).toEqual({
      draft_id: freshId,
      status: 'draft',
      calculation: fresh.calculation,
    });
    await expect(quote.saved).toContainText(freshId);
    await quote.reopen(snapshot, [
      '24 EA',
      '1 CASE = 12 EA',
      `${rule_id} · Revision 1`,
    ]);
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
    const offIncrement = {
      ...kgTerms,
      quantity: { value: '0.127', unit: 'KG' },
    };
    await fillSupplierQuote(page, offIncrement);
    await quote.preview(offIncrement, 422);
    await expect(
      page.getByText(/exact increments and numeric limits/),
    ).toBeVisible();
    await expect(quote.save).toHaveCount(0);

    await fillSupplierQuote(page, kgTerms);
    const { path, id, evidence } = await quote.preview(kgTerms);
    const { calculation, review_token } = evidence;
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
    const values = [
      '0.125 KG',
      '1 KG = 1 KG',
      'Inherited from the stock unit (no pack rule)',
      'EUR 100.00',
    ];
    for (const value of values) {
      await expect(
        quote.review.getByText(value, { exact: true }).first(),
      ).toBeVisible();
    }
    expect((await api.get(path, { headers: buyer })).status()).toBe(404);
    const snapshot = { draft_id: id, status: 'draft', calculation };

    // Let Procurement commit the real request; lose only its response to Workspace.
    const dropped = page.waitForEvent('requestfailed', {
      predicate: (request) =>
        new URL(request.url()).pathname === path && request.method() === 'POST',
    });
    await page.route(
      `**${path}`,
      async (route) => {
        try {
          const request = route.request();
          expect(request.method()).toBe('POST');
          const command = request.postDataJSON();
          expect(command.terms).toEqual(kgTerms);
          expect(command.review_token === review_token).toBe(true);
          const response = await route.fetch({ maxRedirects: 0 });
          expect(response.status()).toBe(201);
          expect(await response.json()).toEqual(snapshot);
        } finally {
          await route.abort();
        }
      },
      { times: 1 },
    );
    await quote.save.press('Enter');
    await dropped;
    await expect(page.getByText(/save could not be confirmed/)).toBeVisible();
    await expect(quote.saved).toHaveCount(0);

    const retried = observe(page, 'POST', path);
    await page.getByRole('button', { name: retryButton }).press('Enter');
    const replay = await retried;
    expect(replay.status()).toBe(200);
    await expectBuyerRequest(replay, buyer.authorization);
    expect(replay.request().postDataJSON().terms).toEqual(kgTerms);
    expect(replay.request().postDataJSON().review_token === review_token).toBe(
      true,
    );
    expect(await replay.json()).toEqual(snapshot);
    await expect(quote.saved).toContainText(id);
    await quote.reopen(snapshot, values);
  });
}

export async function verifyConfiguredModelHandoff(
  page: Page,
  stewardPage: Page,
  login: Login,
) {
  const { api, buyer, steward, terms, rule, revisePack } = await prepareQuote(
    page,
    stewardPage,
    login,
    {
      ...quoteFixture.calculation.terms,
      quote_reference: 'Q-MODEL-REHEARSAL',
    },
  );
  await revisePack();
  const roles = await api.post(`/v1/articles/${terms.article_id}/unit-roles`, {
    headers: steward,
    data: {
      ...articleFixture.case_to_each.command,
      purchase: { pack_rule_revision: 2, increment: '1' },
    },
  });
  expect(roles.status()).toBe(201);
  const quote = configuredQuote(page, buyer.authorization);

  await page.getByLabel('What do you want to do?').fill(explicitQuote);
  const answered = observe(page, 'POST', '/v1/workspace/goals');
  await page.getByRole('button', { name: assistSend }).press('Enter');
  const response = await answered;
  expect(response.status()).toBe(200);
  await expectBuyerRequest(response, buyer.authorization);
  expect(await response.json()).toMatchObject({
    kind: 'supplier_quote_review',
    source: 'model',
    reported_pack_size: '12',
    preview: null,
  });
  await page
    .getByRole('button', { name: 'Use suggested terms in buyer review' })
    .press('Enter');
  for (const [label, value] of [
    ['Quantity', '2'],
    ['Quantity unit', 'CASE'],
    ['Price amount', '0.45'],
    ['Price basis (per)', '100'],
    ['Price unit', 'EA'],
  ]) {
    await expect(page.getByLabel(label, { exact: true })).toHaveValue(value);
  }
  for (const [label, value] of [
    ['Article ID', terms.article_id],
    ['Supplier ID', terms.supplier_id],
    ['Supplier quote reference', terms.quote_reference],
  ]) {
    const input = page.getByLabel(label, { exact: true });
    await expect(input).toHaveValue('');
    await input.fill(value);
  }
  expect(quote.posts).toEqual([]);
  const mismatch = await quote.preview(terms);
  await expect(
    page.getByText(/suggested pack size or unit differs/),
  ).toBeVisible();
  await expect(
    page.getByText('Configured purchase-to-stock ratio: 1 CASE = 10 EA'),
  ).toBeVisible();
  await expect(quote.save).toHaveCount(0);
  expect((await api.get(mismatch.path, { headers: buyer })).status()).toBe(404);

  await page
    .getByLabel('Pack size verified against the original quote')
    .fill('10');
  await expect(quote.save).toHaveCount(0);
  const { path, id, evidence } = await quote.preview(terms);
  expect(path).not.toBe(mismatch.path);
  expect(evidence.calculation).toMatchObject({
    unit_roles: {
      purchase_pack_rule: { rule_id: rule.rule_id, revision: 2 },
    },
    stock_quantity: { value: '20', unit: 'EA' },
    rounded_net: { amount: '0.09', currency: 'EUR' },
  });
  const values = ['20 EA', '1 CASE = 10 EA', 'EUR 0.09'];
  for (const value of values) {
    await expect(
      quote.review.getByText(value, { exact: true }).first(),
    ).toBeVisible();
  }
  expect(quote.posts).toEqual([`${mismatch.path}/preview`, `${path}/preview`]);
  expect((await api.get(path, { headers: buyer })).status()).toBe(404);
  const snapshot = {
    draft_id: id,
    status: 'draft',
    calculation: evidence.calculation,
  };
  expect(await quote.confirm(path, terms, evidence.review_token)).toEqual(
    snapshot,
  );
  expect(quote.posts).toEqual([
    `${mismatch.path}/preview`,
    `${path}/preview`,
    path,
  ]);
  await expect(quote.saved).toContainText(id);
  await quote.reopen(snapshot, values);
}
