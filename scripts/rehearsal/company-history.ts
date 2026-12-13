import { createHash } from 'node:crypto';
import { expect, test } from '@playwright/test';
import { quotationReference, reconcileQuotationOrder } from './platform-quotation-history';

type Article = { id: string; sku: string; name: string };
type Partner = { id: string; code: string; name: string };
type Source = {
  prefix: string;
  organization: string;
  component: Article;
  outputs: Article[];
  customers: Partner[];
  supplier: Partner;
};
export type Order = {
  id: string;
  revision: number;
  line: { id: string; sku: string; product_revision: string; pieces: string };
  confirmation_event_id: string;
  source_quotation?: { id: string; quotation_number: string; accepted_revision: number };
};
export type OwnerRequestOptions = { wrongTenant?: boolean; method?: 'PUT' | 'POST' };
export type OwnerRequest = <T>(path: string, company: { organization: string }, statuses: number[],
  data?: object, options?: OwnerRequestOptions) => Promise<T>;
type Requirement = { sku: string; name: string; pieces: string; unit: string };
type ManualDraft = { draft_id: string; line: { quantity: string } };
type Reads = {
  boms: unknown[]; requirements: unknown[]; orders: Order[]; drafts: ManualDraft[]; numbers: string[];
  quotations: Awaited<ReturnType<typeof reconcileQuotationOrder>>['quote'][];
};
export type Phase = 'seed' | 'replay' | 'restart-read';

export async function readOrderNumber(
  request: OwnerRequest, sales: string, scope: { organization: string }, order: Order,
  neighbor?: { organization: string },
) {
  const directory = `${sales}/v1/sales/order-directory`;
  const page = await request<{ items: { order_number: string; order: Order }[] }>(
    `${directory}?order_id=${order.id}`, scope, [200],
  );
  const number = page.items[0]?.order_number;
  expect(number).toMatch(/^SO-[0-9]{8,19}$/);
  expect(page).toEqual({ items: [{ order_number: number, order }], next_after: null });
  if (neighbor) {
    expect(await request(`${directory}?order_number=${number}`, scope, [200])).toEqual(page);
    expect(await request(`${directory}?order_id=${order.id}`, neighbor, [200])).toEqual({
      items: [], next_after: null,
    });
    await request(`${directory}?order_number=${number}`, scope, [403], undefined, { wrongTenant: true });
  }
  return number;
}

export function historyId(organization: string, kind: string, ordinal: number) {
  // RFC 9562 UUIDv5, using the company UUID and a versioned fixture business key.
  const hash = createHash('sha1')
    .update(Buffer.from(organization.replaceAll('-', ''), 'hex'))
    .update(`novamotion-history-v1:${kind}:${ordinal}`)
    .digest();
  hash[6] = (hash[6] & 0x0f) | 0x50;
  hash[8] = (hash[8] & 0x3f) | 0x80;
  const hex = hash.subarray(0, 16).toString('hex');
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
}

export async function runHistory({ orders, bomsPerCompany, sources, endpoints, request, restart,
                                     numbered, quotations }: {
  orders: number;
  bomsPerCompany: number;
  sources: Source[];
  endpoints: { manufacturing: string; sales: string; procurement: string };
  request: OwnerRequest;
  restart: () => Promise<void>;
  numbered: boolean;
  quotations: number;
}) {
  const [automation, neighbor] = sources;
  expect(sources).toHaveLength(5);
  expect(automation.prefix).toBe('NM2-AUT');
  expect(automation.customers.length).toBeGreaterThan(0);
  const output = automation.outputs[0];
  const bomPath = `${endpoints.manufacturing}/v1/manufacturing/bom-revisions`;
  const orderPath = `${endpoints.sales}/v1/sales/orders`;
  const draftPath = `${endpoints.procurement}/v1/procurement/manual-drafts`;
  const previewPath = `${endpoints.manufacturing}/v1/manufacturing/requirements:preview`;
  const revision = 'A';
  // Sales requires a future time for first issue. Replay uses the original
  // conversion identity and never reissues or changes the accepted offer.
  const validUntil = new Date(Date.now() + 24 * 60 * 60_000).toISOString();

  async function requirements(company: Source, sku: string, pieces: string) {
    const need = await request<{ materials: Requirement[] }>(previewPath, company, [200], {
      sku, revision, pieces,
    });
    expect(need).toMatchObject({ sku, revision, pieces });
    expect(need.materials).toEqual([{
      sku: company.component.sku, name: company.component.name, pieces: String(2 * Number(pieces)), unit: 'EA',
    }]);
    return need;
  }

  async function verifySalesList<T extends { id: string }>(path: string, expected: T[]) {
    const found: T[] = [];
    let after: string | null = null;
    for (let page = 0; page <= Math.ceil(expected.length / 50); page++) {
      const suffix: string = after ? `&after=${encodeURIComponent(after)}` : '';
      const result = await request<{ items: T[]; next_after: string | null }>(
        `${path}?limit=50${suffix}`, automation, [200],
      );
      found.push(...result.items);
      if (result.next_after === null) {
        expect(found).toHaveLength(expected.length);
        const byId = new Map(expected.map(order => [order.id, order]));
        expect(new Set(found.map(order => order.id))).toEqual(new Set(byId.keys()));
        for (const order of found) expect(order).toEqual(byId.get(order.id));
        return;
      }
      expect(result.items).toHaveLength(50);
      expect(result.next_after).toBe(result.items.at(-1)?.id);
      if (after !== null) expect(result.next_after > after).toBe(true);
      after = result.next_after;
    }
    throw new Error(`Sales history listing did not terminate: ${path}`);
  }

  async function phase(mode: Phase) {
    const started = performance.now();
    const observed: Reads = { boms: [], requirements: [], orders: [], drafts: [], numbers: [], quotations: [] };
    for (const company of sources) {
      expect(company.outputs).toHaveLength(bomsPerCompany);
      expect(company.supplier.code).toBe(`${company.prefix}-SUPPLIER`);
      for (const product of company.outputs) {
        const pin = { sku: company.component.sku, revision: null, pieces: 2 };
        const command = { sku: product.sku, revision, components: [pin] };
        const detail = `${bomPath}/${product.sku}/${revision}`;
        const reference = product.id === output.id;
        if (mode !== 'restart-read') {
          await request(bomPath, company, [mode === 'seed' && !reference ? 201 : 409], command);
        }
        const bom = await request(detail, company, [200]);
        expect(bom).toEqual({
          ...command, article_id: product.id, name: product.name,
          components: [{ ...pin, article_id: company.component.id, name: company.component.name }],
        });
        observed.boms.push(bom);
        // Check the actual recipe, including companies without a priced Sales product.
        observed.requirements.push(await requirements(company, product.sku, '1'));
      }
    }

    let requested = 0;
    let drafted = 0;
    let ordered = 0;
    const { id, code, name } = automation.supplier;
    const supplier = { id, code, name };
    for (let ordinal = 1; ordinal <= orders; ordinal++) {
      const key = (kind: string) => historyId(automation.organization, kind, ordinal);
      const customer = automation.customers[(ordinal - 1) % automation.customers.length];
      const quantity = 3 + (ordinal - 1) % 5;
      const command = {
        id: key('order'), customer_id: customer.id, sku: output.sku,
        product_revision: revision, pieces: String(quantity),
      };
      const confirmation = { command_id: key('confirmation'), expected_revision: 1 };
      const orderDetail = `${orderPath}/${command.id}`;
      const draftDetail = `${draftPath}/${key('purchase-draft')}`;
      const { id: orderId, ...offer } = command;
      const quoted = ordinal > 1 && ordinal <= quotations + 1
        ? await reconcileQuotationOrder(request, endpoints.sales, automation, neighbor, orderId, offer,
            key, ordinal === 2, mode, validUntil)
        : undefined;
      if (mode !== 'restart-read') {
        const saved = quoted?.converted ?? await request<Order>(
          orderPath, automation, [mode === 'seed' && ordinal > 1 ? 201 : 200], command,
        );
        expect(saved).toMatchObject({ id: command.id, revision: 1, status: 'draft' });
        const confirmed = await request(`${orderDetail}/confirmation`, automation, [200], confirmation);
        expect(confirmed).toEqual({
          ...saved, revision: 2, status: 'confirmed',
          confirmed_at: expect.any(String), confirmation_event_id: expect.any(String),
        });
      }
      const order = await request<Order>(orderDetail, automation, [200]);
      expect(order).toMatchObject({
        id: command.id, status: 'confirmed', revision: 2, currency: 'EUR', total: `${1290 * quantity}.00`,
        customer: { id: customer.id, code: customer.code, name: customer.name, profile: { currency: 'EUR' } },
        line: { sku: command.sku, product_revision: revision, pieces: command.pieces, unit: 'EA', unit_price: '1290.00' },
      });
      const quote = quoted?.quote;
      if (quote) {
        expect(order).toMatchObject({
          ...quote.offer, line: { ...quote.offer.line, id: order.line.id },
          source_quotation: quotationReference(quote),
        });
        expect(order.line.id).not.toBe(quote.offer.line.id);
        observed.quotations.push(quote);
      }
      observed.orders.push(order);
      const number = numbered
        ? await readOrderNumber(request, endpoints.sales, automation, order, ordinal === 1 ? neighbor : undefined)
        : undefined;
      if (number) observed.numbers.push(number);
      ordered += Number(order.line.pieces);
      const need = await requirements(automation, order.line.sku, order.line.pieces);
      observed.requirements.push(need);
      const material = need.materials[0];
      requested += Number(material.pieces);
      // Manual drafts have no foreign key to Sales or Manufacturing. Preserve the
      // actual references in the description and leave quote terms unresolved.
      const line = {
        description: `${material.sku} for Sales ${number ?? order.id} line ${order.line.id} (${order.line.sku}/${revision})`
          + (quote ? ` from ${quote.quotation_number}` : ''),
        quantity: material.pieces, unit: material.unit, supplier_id: supplier.id,
        source: null, price: null,
      };
      const purchase = { command_id: key('request-material'), expected_revision: 0, line };
      let written: ManualDraft | undefined;
      if (mode !== 'restart-read') {
        written = await request<ManualDraft>(draftDetail, automation, [mode === 'seed' ? 201 : 200], purchase);
        if (ordinal === 1 && mode === 'replay') {
          await request(draftDetail, automation, [409], { ...purchase, line: { ...line, quantity: '99' } });
        }
      }
      const draft = await request<ManualDraft>(draftDetail, automation, [200]);
      if (written) expect(draft).toEqual(written);
      expect(draft).toEqual({
        draft_id: key('purchase-draft'), revision: 1, status: 'draft', cost_attribution: 'unsupported',
        missing_details: ['price'],
        line: { description: line.description, quantity: line.quantity, unit: line.unit,
                supplier, source: null, price: null },
      });
      observed.drafts.push(draft);
      drafted += Number(draft.line.quantity);
      if (ordinal === 1) {
        await request(orderDetail, neighbor, [404]);
        await request(draftDetail, neighbor, [404]);
        await request(`${bomPath}/${output.sku}/${revision}`, neighbor, [404]);
        if (mode === 'replay') await request(draftDetail, neighbor, [403], purchase);
        await request(orderDetail, automation, [403], undefined, { wrongTenant: true });
      }
    }

    await verifySalesList(orderPath, observed.orders);
    expect(new Set(observed.orders.map(order => order.line.id)).size).toBe(orders);
    expect(new Set(observed.orders.map(order => order.confirmation_event_id)).size).toBe(orders);
    expect(new Set(observed.drafts.map(draft => draft.draft_id)).size).toBe(orders);
    expect(new Set(observed.numbers).size).toBe(numbered ? orders : 0);
    expect(observed.quotations).toHaveLength(quotations);
    expect(new Set(observed.quotations.map(quote => quote.quotation_number)).size).toBe(quotations);
    expect(requested).toBe(2 * ordered);
    expect(drafted).toBe(requested);
    if (quotations) {
      await verifySalesList(`${endpoints.sales}/v1/sales/quotations`, observed.quotations);
      const directory = `${endpoints.procurement}/v1/procurement/purchase-orders`;
      expect(await request(directory, automation, [200])).toEqual({ items: [], next_cursor: null });
      await request(directory, automation, [403], undefined, { wrongTenant: true });
    }
    console.log(`NovaMotion linked history ${mode}: ${JSON.stringify({
      companies: sources.map(company => ({ company: company.prefix, boms: company.outputs.length })),
      boms: observed.boms.length, confirmedOrders: observed.orders.length, salesLines: observed.orders.length,
      numberedOrders: observed.numbers.length,
      convertedQuotations: observed.quotations.length,
      manualPurchaseDrafts: observed.drafts.length, orderedFinishedEA: ordered,
      requestedComponentEA: requested, draftedComponentEA: drafted,
      issuedPurchases: 0, productionOrders: 0, stockMovements: 0,
      elapsedSeconds: (performance.now() - started) / 1000,
    })}`);
    return observed;
  }

  const seeded = await test.step('Seed and reconcile linked business records', () => phase('seed'));
  await test.step('Replay the exact owner commands and compare receipts', async () => {
    expect(await phase('replay')).toEqual(seeded);
  });
  await test.step('Restart the owners and read the same business records', async () => {
    const started = performance.now();
    await restart();
    console.log(`NovaMotion linked history owner restart: ${(performance.now() - started) / 1000}s`);
    expect(await phase('restart-read')).toEqual(seeded);
  });
  if (quotations) {
    const sample = seeded.quotations[0];
    console.log(`NovaMotion quotation sample in ${automation.prefix}: `
      + `${sample.quotation_number} → ${seeded.numbers[1]} → manual draft ${seeded.drafts[1].draft_id}`);
  }
  return {
    orders: seeded.orders,
    // Ordinal 1 remains the existing directly confirmed reference order.
    quotationOrder: quotations ? { order: seeded.orders[1], number: seeded.numbers[1] } : null,
  };
}
