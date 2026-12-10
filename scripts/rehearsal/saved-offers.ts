import { randomUUID } from 'node:crypto';
import { readFileSync } from 'node:fs';
import {
  expect,
  test,
  type Browser,
  type Page,
  type Request,
  type Response,
} from '@playwright/test';
import { shortageKey, type Terms } from '../src/procurement-terms-api';
import type {
  ConfiguredQuoteCalculation,
  ConfiguredQuoteSummary,
  SupplierQuoteTerms,
} from '../src/supplier-quote-api';
import {
  expectBuyerRequest,
  observe,
  signIn,
  type Login,
} from './platform-supplier-quote';

type SavedOffer = {
  draft_id: string;
  status: 'draft';
  calculation: ConfiguredQuoteCalculation;
};
type Offers = { items: ConfiguredQuoteSummary[]; truncated: boolean };
type Supplier = { id: string; code: string };

export async function verifySavedOffers(
  browser: Browser,
  page: Page,
  login: Login,
  origin: string,
) {
  const file = process.env.ERP4US_SAVED_OFFERS_SELECTION;
  const port = process.env.ERP4US_QUOTE_REGISTRY_PORT;
  if (!file || !port) throw new Error('Missing isolated saved-offer fixture');
  const { order, line, plan } = JSON.parse(readFileSync(file, 'utf8')) as {
    order: string;
    line: string;
    plan: string;
  };
  const stewardContext = await browser.newContext({
    baseURL: origin,
    ignoreHTTPSErrors: true,
  });
  try {
    const [buyer, steward] = await Promise.all([
      signIn(page, 'production', login),
      signIn(await stewardContext.newPage(), 'catalog-steward', login),
    ]);
    await page
      .getByLabel('Company and organization')
      .selectOption({ label: 'NovaMotion' });
    const api = page.request;
    const base = `/v1/procurement/proposals/by-plan/${plan}`;
    const termsPath = `/v2/procurement/proposals/by-plan/${plan}/terms`;
    const discoveryPath = `${base}/configured-quote-drafts`;
    const selectionPath = `${base}/terms/configured-quote`;

    // Report status and operation only. Playwright transport errors can include request headers.
    async function call(path: string, headers = buyer, data?: unknown) {
      try {
        return await api.fetch(path, {
          method: data === undefined ? 'GET' : 'POST',
          headers,
          data,
          maxRedirects: 0,
          timeout: 10_000,
        });
      } catch {
        throw new Error(
          `Saved-offer request failed: ${new URL(path, origin).pathname}`,
        );
      }
    }

    async function readTerms(): Promise<Terms> {
      const response = await call(termsPath);
      expect(response.status()).toBe(200);
      return response.json();
    }

    const before = await readTerms();
    const chosen = before.lines.find(({ sku }) => sku === 'NM-ENDPLATE');
    if (!chosen) throw new Error('The saved plan has no end-plate line');
    const { sku, revision } = chosen;
    const context = { plan_id: plan, sku, revision };
    const alternate = 'SUP-ALUFORM';
    const empty = 'SUP-PRECISION';

    const { offers, suppliers } =
      await test.step('Save two offers for the real planned Article under Preview OIDC', async () => {
        const lookup = await call(`/v1/articles:find-by-sku?sku=${sku}`);
        expect([200, 404]).toContain(lookup.status());
        const article =
          lookup.status() === 200
            ? lookup
            : await call('/v1/articles:register', buyer, {
                sku,
                name: 'Planned end plate',
              });
        expect([200, 201]).toContain(article.status());
        const { id } = (await article.json()) as { id: string };

        // The preceding configured-units phase already registered EA in this store.
        const roles = await call(`/v1/articles/${id}/unit-roles`, steward, {
          expected_revision: 0,
          stock: { unit: 'EA', increment: '1' },
        });
        expect(roles.status()).toBe(201);
        const partners = await call('/v1/partners?role=supplier');
        expect(partners.status()).toBe(200);
        const { items }: { items: Supplier[] } = await partners.json();
        const suppliers = [chosen.supplier.code, alternate, empty].map(
          (code) => {
            const supplier = items.find((item) => item.code === code);
            if (!supplier) throw new Error(`Missing seeded supplier ${code}`);
            return supplier;
          },
        );

        const offers: SavedOffer[] = [];
        for (const [index, supplier] of suppliers.slice(0, 2).entries()) {
          const terms: SupplierQuoteTerms = {
            article_id: id,
            supplier_id: supplier.id,
            quote_reference: `REHEARSAL-OFFER-${index + 1}`,
            quantity: { value: chosen.pieces, unit: 'EA' },
            unit_price: {
              amount:
                index === 0 ? chosen.unit_price.replace(/\.?0+$/, '') : '32',
              currency: 'EUR',
              per: { value: '1', unit: 'EA' },
            },
          };
          const path = `/v1/procurement/supplier-quote-drafts/${randomUUID()}/configured-units`;
          const preview = await call(`${path}/preview`, buyer, terms);
          expect(preview.status()).toBe(200);
          const { review_token, calculation } = await preview.json();
          const saved = await call(path, buyer, { terms, review_token });
          expect(saved.status()).toBe(201);
          const draft: SavedOffer = await saved.json();
          expect(draft.calculation).toEqual(calculation);
          expect(draft.calculation.terms).toEqual(terms);
          offers.push(draft);
        }
        return { offers, suppliers };
      });

    const expected = offers
      .map(({ draft_id, calculation }) => ({
        draft_id,
        ...calculation.terms,
        stock_quantity: calculation.stock_quantity,
        rounded_net: calculation.rounded_net,
      }))
      .sort((a, b) => a.draft_id.localeCompare(b.draft_id));
    const filtered = expected.filter(
      (item) => item.supplier_id === suppliers[0].id,
    );
    const queryFor = (supplier?: Supplier) => ({
      sku,
      ...(revision === null ? {} : { revision }),
      ...(supplier ? { supplier_id: supplier.id } : {}),
    });
    const question =
      'Show saved supplier quotes for this planned purchase line';
    const goalPath = '/v1/workspace/goals';
    const goal = (
      selection?: typeof context & { supplier_id?: string },
      headers = buyer,
    ) =>
      call(`http://127.0.0.1:${port}${goalPath}`, headers, {
        text: question,
        allow_model: true,
        planned_purchase_line: selection,
      });

    async function expectRegistryAnswer(
      answer: Pick<Response, 'status' | 'json'>,
      direct: Offers,
      supplier?: Supplier,
    ) {
      expect(answer.status()).toBe(200);
      const { evidence, ...result } = await answer.json();
      expect(result).toEqual({
        kind: 'answer',
        source: 'deterministic',
        data: direct,
      });
      const url = new URL(evidence, origin);
      expect(url.pathname).toBe(discoveryPath);
      expect(Object.fromEntries(url.searchParams)).toEqual({
        ...queryFor(supplier),
        limit: '20',
      });
    }

    const prompt = page.getByLabel('What do you want to do?');
    const panel = page.getByRole('region', {
      name: 'Configured quote on the planned purchase line',
    });
    const linePicker = panel.getByLabel('Exact planned purchase line');
    const search = panel.getByRole('button', { name: 'Find saved offers' });
    const table = panel.getByRole('table', { name: /Saved supplier offers/ });
    async function expectOfferRows(items: readonly ConfiguredQuoteSummary[]) {
      await expect(table.getByRole('row')).toHaveCount(items.length + 1);
      for (const item of items) {
        const row = table.getByRole('row', {
          name: new RegExp(item.quote_reference),
        });
        await expect(row).toContainText(`${item.stock_quantity.value} EA`);
        await expect(row).toContainText(`EUR ${item.rounded_net.amount}`);
      }
    }

    const writes: string[] = [];
    const lookups: string[] = [];
    const record = (request: Request) => {
      const { pathname } = new URL(request.url());
      if (pathname === discoveryPath || pathname === goalPath)
        lookups.push(`${request.method()} ${pathname}`);
      if (
        /^\/v[12]\/procurement\//.test(pathname) &&
        request.method() !== 'GET'
      )
        writes.push(pathname);
    };
    page.on('request', record);
    try {
      const classic = await test.step('Classic comparison', async () => {
        await prompt.fill(
          `Explain material shortages ${order} ${line} ${plan}`,
        );
        await prompt.press('Enter');
        await page
          .getByRole('link', {
            name: 'Open the reservation to find saved supplier offers',
          })
          .click();
        await expect(search).toHaveCount(0);
        await linePicker.selectOption(shortageKey(chosen));

        async function compare(
          items: readonly ConfiguredQuoteSummary[],
          supplier?: Supplier,
        ) {
          const pending = observe(page, 'GET', discoveryPath);
          await search.press('Enter');
          const response = await pending;
          expect(response.status()).toBe(200);
          expect(response.headers()['cache-control']).toBe('no-store');
          await expectBuyerRequest(response, buyer.authorization);
          expect(
            Object.fromEntries(new URL(response.url()).searchParams),
          ).toEqual(queryFor(supplier));
          const direct: Offers = await response.json();
          expect(direct).toEqual({ items, truncated: false });

          await expectRegistryAnswer(
            await goal({
              ...context,
              ...(supplier ? { supplier_id: supplier.id } : {}),
            }),
            direct,
            supplier,
          );
          if (items.length) {
            await expectOfferRows(items);
          } else {
            await expect(
              panel.getByText(
                'No saved offers match this planned line and filter.',
              ),
            ).toBeVisible();
            await expect(table).toHaveCount(0);
          }
          return direct;
        }

        const unfiltered = await compare(expected);
        await panel
          .getByText('Filter by supplier (optional)', { exact: true })
          .click();
        const picker = panel.locator('erp-supplier-quote-reference');
        for (const [supplier, matches] of [
          [suppliers[0], filtered],
          [suppliers[2], []],
        ] as const) {
          await picker.getByLabel('Supplier code').fill(supplier.code);
          await picker
            .getByRole('button', { name: 'Search', exact: true })
            .click();
          await picker
            .getByLabel('Matching suppliers')
            .selectOption(supplier.id);
          await picker
            .getByRole('button', { name: 'Use selected record' })
            .click();
          await compare(matches, supplier);
        }
        await expect(
          page.getByRole('heading', { name: 'Issued purchase orders' }),
        ).toBeVisible();
        return unfiltered;
      });

      await test.step('Send the global saved-offer question to live Registry only after selecting the line and searching', async () => {
        lookups.length = 0;
        await page
          .getByRole('main')
          .getByRole('link', { name: 'Sales orders', exact: true })
          .click();
        await expect(page).toHaveURL(`${origin}/sales/orders`);
        await prompt.fill(question);
        await prompt.press('Enter');
        await expect(
          page.getByText(
            'To find saved supplier offers, open a confirmed order’s reservation',
            { exact: false },
          ),
        ).toBeVisible();
        const scope = new URLSearchParams({
          tenant: buyer['x-erp4us-tenant'],
          organization: buyer['x-erp4us-organization'],
        });
        const reservation = `/sales/orders/${order}/reservations/${line}?${scope}`;
        await page
          .getByRole('link', { name: 'Check reservation', exact: true })
          .and(page.locator(`[href="${reservation}"]`))
          .click();
        await expect(page).toHaveURL(`${origin}${reservation}`);
        await expect(linePicker).toBeFocused();
        await expect(linePicker).toHaveValue('');
        await expect(search).toHaveCount(0);
        await linePicker.selectOption(shortageKey(chosen));
        await expect(search).toBeEnabled();
        expect(lookups).toEqual([]);

        const pending = observe(page, 'POST', goalPath);
        await search.press('Enter');
        const answer = await pending;
        await expectBuyerRequest(answer, buyer.authorization);
        expect(answer.request().postDataJSON()).toEqual({
          text: question,
          allow_model: false,
          planned_purchase_line: { ...context, limit: 20 },
        });
        await expectRegistryAnswer(answer, classic);
        await expectOfferRows(classic.items);
        expect(lookups).toEqual([`HEAD ${goalPath}`, `POST ${goalPath}`]);
        await expect(
          panel.getByRole('button', { name: 'Confirm quote selection' }),
        ).toHaveCount(0);
        expect(writes).toEqual([]);
        expect(await readTerms()).toEqual(before);
      });
    } finally {
      page.off('request', record);
    }

    await test.step('Require explicit selection and keep denials at the scoped owners', async () => {
      const unselected = await goal();
      expect(unselected.status()).toBe(200);
      expect(await unselected.json()).toEqual({
        kind: 'clarification',
        reason: 'planned_purchase_line',
      });
      const missing = { ...context, sku: 'NOT-A-PLANNED-SKU' };
      expect((await goal(missing)).status()).toBe(404);
      const lookup = `${discoveryPath}?${new URLSearchParams(queryFor())}`;
      const command = {
        command_id: randomUUID(),
        expected_revision: before.revision,
        quote_draft_id: offers[0].draft_id,
        sku,
        revision,
      };
      for (const denied of [
        steward,
        { ...buyer, 'x-erp4us-tenant': 'a260610d-ebcf-4bb7-b871-9d221ace30a8' },
        {
          ...buyer,
          'x-erp4us-organization': '2886c61e-85d8-4688-813a-b59c6641f9f8',
        },
      ]) {
        expect((await call(lookup, denied)).status()).toBe(403);
        expect((await goal(context, denied)).status()).toBe(403);
        expect((await call(selectionPath, denied, command)).status()).toBe(403);
      }
      // This offer matches the issued line; the owner still forbids changing it after issuance.
      expect((await call(selectionPath, buyer, command)).status()).toBe(409);
      const selections = await call(
        `${selectionPath}?terms_revision=${before.revision}`,
      );
      expect(selections.status()).toBe(200);
      expect(await selections.json()).toEqual([]);
      expect(await readTerms()).toEqual(before);
    });
  } finally {
    await stewardContext.close();
  }
}
