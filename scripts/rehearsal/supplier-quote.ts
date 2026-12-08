import { randomUUID } from 'node:crypto';
import { expect, test, type Page, type Response } from '@playwright/test';
import fixture from './fixtures/supplier-quote-draft-v1.json';
import { novaMotion } from './support/preview-browser';
import {
  fillSupplierQuote,
  fixtureTerms,
  previewButton,
  quoteDrafts,
  quotePreview,
  quoteTitle,
  reviewRegion,
  saveButton,
  savedRegion,
} from './support/supplier-quote';

type Role = 'production' | 'catalog-steward';
type Login = (page: Page, role: Role) => Promise<void>;
const origin = 'http://127.0.0.1:4200';

async function signIn(page: Page, role: Role, login: Login) {
  const [session] = await Promise.all([
    page.waitForRequest(`${origin}/v1/session`),
    login(page, role),
  ]);
  const authorization = await session.headerValue('authorization');
  if (!authorization?.startsWith('Bearer ')) {
    throw new Error(`Missing verified browser session for ${role}`);
  }
  return { ...novaMotion, authorization };
}

function observe(page: Page, method: 'GET' | 'POST', path: string) {
  return page.waitForResponse(
    (response) =>
      response.request().method() === method &&
      new URL(response.url()).origin === origin &&
      (path === quoteDrafts
        ? new URL(response.url()).pathname.startsWith(path)
        : new URL(response.url()).pathname === path),
  );
}

async function expectBuyerRequest(response: Response, authorization: string) {
  const request = response.request();
  for (const [name, value] of Object.entries(novaMotion)) {
    expect(await request.headerValue(name)).toBe(value);
  }
  // Keep the bearer out of assertion diagnostics.
  expect((await request.headerValue('authorization')) === authorization).toBe(
    true,
  );
}

export async function verifySupplierQuote(
  page: Page,
  stewardPage: Page,
  login: Login,
) {
  const [buyer, steward] = await Promise.all([
    signIn(page, 'production', login),
    signIn(stewardPage, 'catalog-steward', login),
  ]);
  const api = page.request;
  const article = await api.post('/v1/articles:register', {
    headers: buyer,
    data: {
      sku: `QUOTE-${randomUUID().slice(0, 8).toUpperCase()}`,
      name: 'Quote pack fixture',
    },
  });
  expect(article.status()).toBe(201);
  const { id: articleId } = await article.json();
  const rulePath = `/v1/articles/${articleId}/purchase-pack-rule`;
  const ruleInput = fixture.revise_pack_rule;
  for (const code of [
    ruleInput.purchase_unit,
    ruleInput.stock_per_purchase.unit,
  ]) {
    const unit = await api.post('/v1/units:register', {
      headers: steward,
      data: { code },
    });
    expect([201, 409]).toContain(unit.status());
  }
  const createdRule = await api.post(rulePath, {
    headers: steward,
    data: ruleInput,
  });
  expect(createdRule.status()).toBe(201);
  const rule = await createdRule.json();
  const partners = await api.get('/v1/partners?role=supplier', {
    headers: buyer,
  });
  expect(partners.status()).toBe(200);
  const { items } = await partners.json();
  const supplier = items.find(
    (partner: { code: string }) => partner.code === 'SUP-VECTORDRIVE',
  );
  expect(supplier).toBeDefined();
  const terms = {
    ...fixtureTerms,
    article_id: articleId,
    supplier_id: supplier.id,
  };
  const historical = fixture.saved_draft.calculation;
  const calculation = {
    ...historical,
    terms,
    supplier: { id: supplier.id, code: supplier.code, name: supplier.name },
    pack_rule: {
      ...historical.pack_rule,
      article_id: articleId,
      rule_id: rule.rule_id,
    },
  };
  expect(rule).toEqual(calculation.pack_rule);

  await page
    .getByLabel('Company and organization')
    .selectOption({ label: 'NovaMotion' });
  await page.getByRole('link', { name: quoteTitle }).click();
  await fillSupplierQuote(page, terms);
  const browserWrites: string[] = [];
  page.on('request', (request) => {
    const path = new URL(request.url()).pathname;
    if (request.method() === 'POST' && path.startsWith(quoteDrafts)) {
      browserWrites.push(path);
    }
  });
  const command = {
    terms,
    rule_id: rule.rule_id,
    rule_revision: historical.pack_rule.revision,
  };
  const draft =
    await test.step('Review live evidence and explicitly save a non-binding draft', async () => {
      const previewed = observe(page, 'POST', quotePreview);
      await page.getByRole('button', { name: previewButton }).click();
      const preview = await previewed;
      expect(preview.status()).toBe(200);
      await expectBuyerRequest(preview, buyer.authorization);
      expect(preview.request().postDataJSON()).toEqual(terms);
      expect(await preview.json()).toEqual(calculation);
      const review = page.getByRole('region', { name: reviewRegion });
      await expect(review).toContainText(
        `${terms.unit_price.currency} ${historical.unrounded_net.decimal}`,
      );
      await expect(review).toContainText(
        `${historical.rounded_net.currency} ${historical.rounded_net.amount}`,
      );
      expect(browserWrites).toEqual([]);
      await expect(page.getByRole('region', { name: savedRegion })).toHaveCount(
        0,
      );

      const saved = observe(page, 'POST', quoteDrafts);
      await page.getByRole('button', { name: saveButton }).press('Enter');
      const response = await saved;
      expect(response.status()).toBe(201);
      await expectBuyerRequest(response, buyer.authorization);
      expect(response.request().postDataJSON()).toEqual(command);
      const path = new URL(response.url()).pathname;
      const id = path.slice(quoteDrafts.length);
      const snapshot = { ...fixture.saved_draft, draft_id: id, calculation };
      expect(browserWrites).toEqual([path]);
      expect(await response.json()).toEqual(snapshot);
      await expect(
        page.getByText('Procurement confirmed the non-binding draft.'),
      ).toBeVisible();
      return { path, id, snapshot };
    });

  await test.step('Deny reads and new writes outside the quote grant and scope', async () => {
    const otherDraft = quoteDrafts + randomUUID();
    for (const headers of [
      steward,
      { ...buyer, 'x-erp4us-tenant': 'a260610d-ebcf-4bb7-b871-9d221ace30a8' },
      {
        ...buyer,
        'x-erp4us-organization': '2886c61e-85d8-4688-813a-b59c6641f9f8',
      },
    ]) {
      expect((await api.get(draft.path, { headers })).status()).toBe(403);
      expect(
        (await api.post(otherDraft, { headers, data: command })).status(),
      ).toBe(403);
    }
    expect((await api.get(otherDraft, { headers: buyer })).status()).toBe(404);
  });

  await test.step('Read the original saved evidence after the steward revises the pack rule', async () => {
    const stockPerPurchase = {
      value: '10',
      unit: ruleInput.stock_per_purchase.unit,
    };
    const revised = await api.post(rulePath, {
      headers: steward,
      data: {
        ...ruleInput,
        expected_revision: rule.revision,
        stock_per_purchase: stockPerPurchase,
      },
    });
    expect(revised.status()).toBe(201);
    expect(await revised.json()).toEqual({
      ...rule,
      revision: rule.revision + 1,
      stock_per_purchase: stockPerPurchase,
    });

    const read = observe(page, 'GET', draft.path);
    await page.getByLabel('Saved draft ID').fill(draft.id);
    await page.getByRole('button', { name: 'Read saved draft' }).press('Enter');
    const response = await read;
    expect(response.status()).toBe(200);
    await expectBuyerRequest(response, buyer.authorization);
    expect(await response.json()).toEqual(draft.snapshot);
    await expect(
      page.getByText('Procurement returned the original saved evidence.'),
    ).toBeVisible();
    const saved = page.getByRole('region', { name: savedRegion });
    const pack = historical.pack_rule;
    await expect(saved).toContainText(draft.id);
    await expect(saved).toContainText(
      `1 ${pack.purchase_unit} = ${pack.stock_per_purchase.value} ${pack.stock_per_purchase.unit} · ${rule.rule_id} · Revision ${pack.revision}`,
    );
    await expect(saved).toContainText(
      `${historical.rounding.policy} · Revision ${historical.rounding.revision}`,
    );
  });
}
