import { execFile } from 'node:child_process';
import { randomUUID } from 'node:crypto';
import { promisify } from 'node:util';
import { expect, test, type Page, type Response } from '@playwright/test';
import fixture from './fixtures/supplier-quote-draft-v1.json';
import reviewedFixture from './fixtures/supplier-quote-reviewed-save.json';
import { novaMotion } from './support/preview-browser';
import {
  fillSupplierQuote,
  fixtureTerms,
  halfUpPreviewButton,
  halfUpReviewRegion,
  halfUpSaveButton,
  policyDraft,
  policyDraftPreview,
  policyReadButton,
  policySavedRegion,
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
type Terms = typeof fixtureTerms;
const origin = 'http://127.0.0.1:4200';
const run = promisify(execFile);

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

function observe(page: Page, method: 'GET' | 'POST', path: string | RegExp) {
  return page.waitForResponse(
    (response) =>
      response.request().method() === method &&
      new URL(response.url()).origin === origin &&
      (typeof path === 'string'
        ? new URL(response.url()).pathname === path
        : path.test(new URL(response.url()).pathname)),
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

async function prepareQuote(
  page: Page,
  stewardPage: Page,
  login: Login,
  input: Terms,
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
    ...input,
    article_id: articleId,
    supplier_id: supplier.id,
  };
  await page
    .getByLabel('Company and organization')
    .selectOption({ label: 'NovaMotion' });
  await page.getByRole('link', { name: quoteTitle }).click();
  return {
    api,
    buyer,
    terms,
    supplier: { id: supplier.id, code: supplier.code, name: supplier.name },
    rule,
    denied: [
      steward,
      { ...buyer, 'x-erp4us-tenant': 'a260610d-ebcf-4bb7-b871-9d221ace30a8' },
      {
        ...buyer,
        'x-erp4us-organization': '2886c61e-85d8-4688-813a-b59c6641f9f8',
      },
    ],
    async revisePack() {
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
    },
  };
}

function observeDraftPosts(page: Page) {
  const posts: string[] = [];
  page.on('request', (request) => {
    const path = new URL(request.url()).pathname;
    if (request.method() === 'POST' && path.startsWith(quoteDrafts)) {
      posts.push(path);
    }
  });
  return posts;
}

export async function verifySupplierQuote(
  page: Page,
  stewardPage: Page,
  login: Login,
) {
  const { api, buyer, terms, supplier, rule, denied, revisePack } =
    await prepareQuote(page, stewardPage, login, fixtureTerms);
  const historical = fixture.saved_draft.calculation;
  const calculation = {
    ...historical,
    terms,
    supplier,
    pack_rule: {
      ...historical.pack_rule,
      article_id: terms.article_id,
      rule_id: rule.rule_id,
    },
  };
  expect(rule).toEqual(calculation.pack_rule);

  await fillSupplierQuote(page, terms);
  const browserWrites = observeDraftPosts(page);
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

      const saved = observe(
        page,
        'POST',
        /^\/v1\/procurement\/supplier-quote-drafts\/[^/]+$/,
      );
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
    for (const headers of denied) {
      expect((await api.get(draft.path, { headers })).status()).toBe(403);
      expect(
        (await api.post(otherDraft, { headers, data: command })).status(),
      ).toBe(403);
    }
    expect((await api.get(otherDraft, { headers: buyer })).status()).toBe(404);
  });

  await test.step('Read the original saved evidence after the steward revises the pack rule', async () => {
    await revisePack();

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

export async function verifyReviewedSupplierQuote(
  page: Page,
  stewardPage: Page,
  login: Login,
) {
  const compose = process.env.ERP4US_PREVIEW_QUOTE_COMPOSE;
  const backend = process.env.ERP4US_PREVIEW_QUOTE_BACKEND;
  if (!compose || !backend || !process.env.COMPOSE_PROJECT_NAME) {
    throw new Error(
      'Reviewed quote proof requires the isolated Compose project',
    );
  }
  const composeArgs: string[] = JSON.parse(compose);
  const expected = reviewedFixture.review_response.calculation;
  const { api, buyer, terms, supplier, rule, denied, revisePack } =
    await prepareQuote(page, stewardPage, login, expected.terms);
  const calculation = {
    ...expected,
    terms,
    supplier,
    pack_rule: {
      ...expected.pack_rule,
      article_id: terms.article_id,
      rule_id: rule.rule_id,
    },
  };
  expect(rule).toEqual(calculation.pack_rule);
  const legacyId = randomUUID();
  const legacyPath = `${quoteDrafts}${legacyId}`;
  const legacy = await api.post(legacyPath, {
    headers: buyer,
    data: { terms, rule_id: rule.rule_id, rule_revision: rule.revision },
  });
  expect(legacy.status()).toBe(201);
  const legacySnapshot = {
    draft_id: legacyId,
    status: 'draft',
    calculation: {
      ...calculation,
      rounded_net: { currency: 'EUR', amount: '1.00' },
      rounding: fixture.saved_draft.calculation.rounding,
    },
  };
  expect(await legacy.json()).toEqual(legacySnapshot);

  const posts = observeDraftPosts(page);
  const { path, command, snapshot } =
    await test.step('Review EUR 1.005 → EUR 1.01 before explicitly saving revision 2', async () => {
      await fillSupplierQuote(page, terms);
      const reviewed = observe(
        page,
        'POST',
        /^\/v1\/procurement\/supplier-quote-drafts\/[0-9a-f-]{36}\/policy-versioned\/preview$/,
      );
      await page
        .getByRole('button', { name: halfUpPreviewButton })
        .press('Enter');
      const preview = await reviewed;
      expect(preview.status()).toBe(200);
      await expectBuyerRequest(preview, buyer.authorization);
      expect(preview.request().postDataJSON()).toEqual(terms);
      const previewPath = new URL(preview.url()).pathname;
      const path = previewPath.slice(0, -'/preview'.length);
      const id = path.slice(quoteDrafts.length, -'/policy-versioned'.length);
      const { calculation: evidence, review_token: token } =
        await preview.json();
      expect(evidence).toEqual(calculation);
      expect(typeof token === 'string' && token.length > 0).toBe(true);
      const review = page.getByRole('region', { name: halfUpReviewRegion });
      await expect(review).toContainText(id);
      await expect(review).toContainText('EUR 1.005');
      await expect(review).toContainText('EUR 1.01');
      expect(posts).toEqual([previewPath]);
      expect((await api.get(path, { headers: buyer })).status()).toBe(404);

      const saved = observe(page, 'POST', path);
      await page.getByRole('button', { name: halfUpSaveButton }).press('Enter');
      const response = await saved;
      expect(response.status()).toBe(201);
      await expectBuyerRequest(response, buyer.authorization);
      const sent = response.request().postDataJSON();
      expect(sent.terms).toEqual(terms);
      // Avoid exposing the opaque token in failed assertions.
      expect(sent.review_token === token).toBe(true);
      const command = response.request().postData();
      if (command === null) throw new Error('Missing reviewed save body');
      expect(posts).toEqual([previewPath, path]);
      const snapshot = { draft_id: id, status: 'draft', calculation };
      expect(await response.json()).toEqual(snapshot);
      await expect(
        page.getByText('Procurement confirmed the non-binding draft.'),
      ).toBeVisible();
      return { path, command, snapshot };
    });

  await test.step('Deny reads and replays by the wrong role or scope', async () => {
    const newPath = policyDraft(randomUUID());
    for (const headers of denied) {
      expect((await api.get(path, { headers })).status()).toBe(403);
      for (const target of [path, newPath]) {
        expect(
          (
            await api.post(target, {
              headers: { ...headers, 'Content-Type': 'application/json' },
              data: command,
            })
          ).status(),
        ).toBe(403);
      }
    }
    expect((await api.get(newPath, { headers: buyer })).status()).toBe(404);
  });

  await test.step('Reopen both recorded policies and replay frozen evidence after pack revision and during outage', async () => {
    await revisePack();
    for (const stored of [snapshot, legacySnapshot]) {
      const read = observe(page, 'GET', policyDraft(stored.draft_id));
      await page.getByLabel('Saved draft ID').fill(stored.draft_id);
      await page.getByRole('button', { name: policyReadButton }).press('Enter');
      const response = await read;
      expect(response.status()).toBe(200);
      await expectBuyerRequest(response, buyer.authorization);
      expect(await response.json()).toEqual(stored);
      const saved = page.getByRole('region', { name: policySavedRegion });
      await expect(saved).toContainText(stored.draft_id);
      await expect(saved).toContainText(
        `EUR ${stored.calculation.rounded_net.amount}`,
      );
      await expect(saved).toContainText('1 CASE = 12 EA');
      await expect(saved).toContainText(
        `Revision ${stored.calculation.rounding.revision}`,
      );
    }
    const replay = async () => {
      const response = await api.post(path, {
        headers: { ...buyer, 'Content-Type': 'application/json' },
        data: command,
      });
      expect(response.status()).toBe(200);
      expect(await response.json()).toEqual(snapshot);
    };
    await replay();
    const manageMasterData = (action: 'stop' | 'start') =>
      run('docker', [...composeArgs, action, 'master-data'], {
        cwd: backend,
        timeout: 30_000,
      });
    try {
      await manageMasterData('stop');
      const preview = await api.post(policyDraftPreview(randomUUID()), {
        headers: buyer,
        data: terms,
      });
      expect(preview.status()).toBe(503);
      await replay();
    } finally {
      await manageMasterData('start');
    }
  });
}
