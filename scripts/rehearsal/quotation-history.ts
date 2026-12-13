import { expect } from '@playwright/test';
import type { Order, OwnerRequest, Phase } from './platform-company-history';

type Scope = { organization: string };
type OfferInput = { customer_id: string; sku: string; product_revision: string; pieces: string };
type Offer = { line: Order['line']; customer: object; currency: string; total: string };
type Quotation = {
  id: string;
  offer: Offer;
  quotation_number: string;
  conversion: { order_id: string };
};

export async function reconcileQuotationOrder(
  request: OwnerRequest, sales: string, company: Scope, neighbor: Scope,
  orderId: string, offer: OfferInput, key: (kind: string) => string, sample: boolean,
  phase: Phase, validUntil: string,
) {
  const collection = `${sales}/v1/sales/quotations`;
  const id = key('quotation');
  const detail = `${collection}/${id}`;
  const draft = { id, offer };
  const convert = { command_id: key('quotation-conversion'), expected_revision: 3, order_id: orderId };
  let converted: Order | undefined;
  if (phase !== 'restart-read') {
    const saved = await request<Quotation>(collection, company, [phase === 'seed' ? 201 : 200], draft);
    expect(saved).toMatchObject({
      id, status: 'draft', revision: 1,
      offer: { customer: { id: offer.customer_id }, line: {
        sku: offer.sku, product_revision: offer.product_revision, pieces: offer.pieces, unit: 'EA',
      } },
    });
    if (phase === 'seed') {
      const issued = await request<Quotation & { valid_until: string }>(`${detail}/issue`, company, [200], {
        expected_revision: 1, valid_until: validUntil,
      });
      expect(issued).toMatchObject({
        status: 'issued', revision: 2, issued_revision: 2,
        offer: saved.offer,
      });
      expect(Date.parse(issued.valid_until)).toBe(Date.parse(validUntil));
      await request(`${detail}/conversion`, company, [409], convert);
      const accepted = await request(`${detail}/accept`, company, [200], { expected_revision: 2 });
      expect(accepted).toMatchObject({
        status: 'accepted', revision: 3, offer: saved.offer, quotation_number: issued.quotation_number,
        decision: { outcome: 'accepted' },
      });
    }
    if (phase === 'replay' && sample) {
      await request(`${detail}/accept`, company, [409], { expected_revision: 2 });
      await request(`${detail}/conversion`, company, [409], { ...convert, order_id: key('conflicting-order') });
    }
    converted = await request<Order>(`${detail}/conversion`, company, [phase === 'seed' ? 201 : 200], convert);
  }
  const quote = await request<Quotation>(detail, company, [200]);
  expect(quote).toMatchObject({
    id, status: 'accepted', revision: 4, issued_revision: 2,
    decision: { outcome: 'accepted' }, conversion: { order_id: orderId },
  });
  expect(quote.quotation_number).toMatch(/^SQ-[0-9]{8,19}$/);
  if (converted) {
    expect(converted).toMatchObject({
      id: orderId, status: 'draft', revision: 1, customer: quote.offer.customer,
      line: { ...quote.offer.line, id: expect.any(String) },
      total: quote.offer.total, currency: quote.offer.currency,
      source_quotation: quotationReference(quote),
    });
    expect(converted.line.id).not.toBe(quote.offer.line.id);
  }
  if (sample) {
    await request(detail, neighbor, [404]);
    await request(detail, company, [403], undefined, { wrongTenant: true });
    if (phase === 'replay') await request(`${detail}/conversion`, neighbor, [403], convert);
  }
  return { quote, converted };
}

export function quotationReference(quote: Quotation) {
  return { id: quote.id, quotation_number: quote.quotation_number, accepted_revision: 3 };
}
