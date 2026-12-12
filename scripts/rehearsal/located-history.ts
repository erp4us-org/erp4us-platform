import { expect, test } from '@playwright/test';
import { historyId, type Order, type OwnerRequest } from './platform-company-history';

type Scope = { organization: string };
export type LocatedConfig = {
  inventory: string;
  legacyOrganization: string;
  legacyWarehouse: string;
  automationWarehouse: string;
};
type Warehouse = { id: string; revision: number; code: string };
type Location = { id: string; code: string; active: boolean; parent_id: string | null };
type Quantities = { physical: string; reserved: string; available: string };
type Stock = { total: Quantities; buckets: (Quantities & { location_id: string | null })[] };
type Movement = {
  kind: string; item: { sku: string; revision: string | null };
  references: { movement_id?: string }; source: { location_id: string | null } | null;
  destination: { location_id: string | null } | null; quantity: string; warehouse_delta: string;
};

const amounts = (physical: number, reserved: number): Quantities => ({
  physical: String(physical), reserved: String(reserved), available: String(physical - reserved),
});

export async function runLocatedHistory(config: LocatedConfig, {
  automation, neighbor, sales, automationOrders, request, restart,
}: {
  automation: Scope; neighbor: Scope; sales: string; automationOrders: Order[];
  request: OwnerRequest; restart: () => Promise<void>;
}) {
  const started = performance.now();
  const legacy = { organization: config.legacyOrganization };
  const legacySku = 'NM-2000';
  const revision = 'A';
  const orderPath = `${sales}/v1/sales/orders`;
  const inventory = `${config.inventory}/v1/inventory`;
  const warehouses = `${inventory}/warehouses`;
  const [first, second] = automationOrders;
  expect(new Set([first.id, second.id]).size).toBe(2);

  const partners = await request<{ items: { id: string; code: string }[] }>(
    '/v1/partners?role=customer&limit=1', legacy, [200],
  );
  const [customer] = partners.items;
  expect(customer.code).toBe('CUS-ATLAS');
  const legacyOrders: Order[] = [];
  for (const ordinal of [1, 2]) {
    const id = historyId(legacy.organization, 'located-order', ordinal);
    const draft = { id, customer_id: customer.id, sku: legacySku, product_revision: revision, pieces: '4' };
    const saved = await request<Order>(orderPath, legacy, [201], draft);
    const confirm = { command_id: historyId(legacy.organization, 'located-confirm', ordinal), expected_revision: 1 };
    const confirmed = await request<Order>(`${orderPath}/${id}/confirmation`, legacy, [200], confirm);
    expect(confirmed).toEqual({ ...saved, revision: 2, status: 'confirmed',
      confirmation_event_id: expect.any(String), confirmed_at: expect.any(String) });
    expect(confirmed.line).toMatchObject({ sku: legacySku, product_revision: revision, pieces: '4', unit: 'EA' });
    expect(await request(orderPath, legacy, [200], draft)).toEqual(saved);
    expect(await request(`${orderPath}/${id}/confirmation`, legacy, [200], confirm)).toEqual(confirmed);
    legacyOrders.push(confirmed);
  }

  async function adopt(scope: Scope, id: string, code: string) {
    const path = `${warehouses}/${id}`;
    const command = { code, name: code, adopt_warehouse_id: id };
    const created = await request<Warehouse>(warehouses, scope, [201], command);
    expect(created).toEqual({ id, code, name: code, active: true, revision: 1, linked_existing: true });
    await request(warehouses, scope, [409], command);
    const locations = `${path}/locations`;
    const opening = await request<{ rows: Location[]; next_after: null }>(locations, scope, [200]);
    expect(opening).toMatchObject({ warehouse_revision: 1, next_after: null,
      rows: [{ id: expect.any(String), code: 'GENERAL', active: true, parent_id: null }] });
    return { path, locations, root: opening.rows[0] };
  }

  const auto = await adopt(automation, config.automationWarehouse, 'NM2-AUT-LOCATED');
  const stocked = await adopt(legacy, config.legacyWarehouse, 'NM-LEGACY-LOCATED');
  const placement = `${stocked.path}/stock-placements`;
  const legacyStock = `${stocked.path}/stock?sku=${legacySku}&revision=${revision}`;
  const autoStock = `${auto.path}/stock?sku=${first.line.sku}&revision=${revision}`;
  expect(await request<Stock>(legacyStock, legacy, [200])).toMatchObject({
    unit: 'EA', warehouse_id: config.legacyWarehouse, total: amounts(6, 0),
    buckets: [{ location_id: null, ...amounts(6, 0) }],
  });
  const bins: Location[] = [];
  for (const [index, code] of ['B', 'A'].entries()) {
    const bin = await request<Location & { warehouse_revision: number }>(stocked.locations, legacy, [201], {
      code, name: `Picking bin ${code}`, parent_id: stocked.root.id, expected_revision: index + 1,
    });
    expect(bin).toMatchObject({ code, active: true, parent_id: stocked.root.id, warehouse_revision: index + 2 });
    bins.unshift(bin);
  }
  const [a, b] = bins;
  const layout = await request<Warehouse>(stocked.path, legacy, [200]);
  expect(layout.revision).toBe(3);
  const placements = bins.map((bin, index) => ({
    movement_id: historyId(legacy.organization, 'located-put-away', index + 1),
    expected_revision: layout.revision, location_id: bin.id, sku: legacySku, revision,
    quantity: String(index + 2), direction: 'put_away',
  }));
  for (const command of placements) {
    expect(await request(placement, legacy, [201], command)).toEqual({ movement_id: command.movement_id });
  }

  const checks = [
    { order: first, scope: automation, warehouse: config.automationWarehouse, warehouseRevision: 1, holds: [] },
    { order: second, scope: automation, warehouse: config.automationWarehouse, warehouseRevision: 1, holds: [] },
    { order: legacyOrders[0], scope: legacy, warehouse: layout.id, warehouseRevision: layout.revision,
      holds: [{ location_id: a.id, quantity: '2' }, { location_id: b.id, quantity: '2' }] },
    { order: legacyOrders[1], scope: legacy, warehouse: layout.id, warehouseRevision: layout.revision,
      holds: [{ location_id: b.id, quantity: '1' }] },
  ].map(({ order, scope, warehouse, warehouseRevision, holds }) => {
    const key = `${order.id}/${order.line.id}`;
    const requested = Number(order.line.pieces);
    const held = holds.reduce((sum, hold) => sum + Number(hold.quantity), 0);
    const command = { warehouse_id: warehouse, expected_warehouse_revision: warehouseRevision,
      expected_order_revision: order.revision };
    return {
      order, scope, key, path: `${inventory}/order-admissions/${key}`, command, requested, held,
      expected: { order_id: order.id, line_id: order.line.id, order_revision: order.revision,
        confirmation_event_id: order.confirmation_event_id, warehouse_id: warehouse, warehouse_revision: warehouseRevision,
        sku: order.line.sku, product_revision: order.line.product_revision, unit: 'EA',
        requested: String(requested), allocated: String(held), shortage: String(requested - held), commitments: holds },
    };
  });
  const target = checks[0];
  const put = { method: 'PUT' } as const;
  await request(target.path, automation, [409], { ...target.command, expected_order_revision: 1 }, put);
  await request(target.path, neighbor, [403], target.command, put);
  await request(target.path, automation, [403], target.command, { ...put, wrongTenant: true });
  await request(stocked.path, automation, [404]);
  for (const check of checks) {
    await request(check.path, check.scope, [404]);
    expect(await request(check.path, check.scope, [201], check.command, put)).toEqual(check.expected);
  }
  await request(target.path, legacy, [404]);
  await request(target.path, neighbor, [404]);
  await request(target.path, automation, [409], {
    ...target.command, expected_warehouse_revision: 2,
  }, put);
  // Located admissions are deliberately absent from the legacy plan contract.
  await request(`${inventory}/reservations/${target.key}/material-plan`, automation, [404]);

  async function readback() {
    for (const check of checks) {
      expect(await request(check.path, check.scope, [200])).toEqual(check.expected);
      expect(await request(`${orderPath}/${check.order.id}`, check.scope, [200])).toEqual(check.order);
    }
    const stock = await request<Stock>(legacyStock, legacy, [200]);
    expect(stock).toMatchObject({ warehouse_id: layout.id, sku: legacySku, revision, unit: 'EA', total: amounts(6, 5) });
    expect(Object.fromEntries(stock.buckets.map(({ location_id, ...balance }) => [location_id ?? 'pool', balance])))
      .toEqual({ pool: amounts(1, 0), [a.id]: amounts(2, 2), [b.id]: amounts(3, 3) });
    const automationStock = await request<Stock>(autoStock, automation, [200]);
    expect(automationStock).toMatchObject({ warehouse_id: config.automationWarehouse,
      sku: first.line.sku, revision, unit: 'EA', total: amounts(0, 0), buckets: [{ location_id: null, ...amounts(0, 0) }] });
    const paths = [[stocked.path, legacy], [auto.path, automation]] as const;
    const layouts = await Promise.all(paths.map(async ([path, scope]) => ({
      warehouse: await request(path, scope, [200]), locations: await request(`${path}/locations`, scope, [200]),
      journal: await request<{ rows: Movement[]; next_after: null }>(`${path}/stock-movements?limit=50`, scope, [200]),
    })));
    expect(layouts.every(result => result.journal.next_after === null)).toBe(true);
    return { stock, automationStock, layouts };
  }

  async function replay() {
    for (const command of placements) {
      expect(await request(placement, legacy, [200], command)).toEqual({ movement_id: command.movement_id });
    }
    for (const check of checks) {
      expect(await request(check.path, check.scope, [200], check.command, put)).toEqual(check.expected);
    }
  }

  const seeded = await readback();
  const legacyRows = seeded.layouts[0].journal.rows;
  const autoRows = seeded.layouts[1].journal.rows;
  expect(legacyRows.filter(row => row.kind !== 'preview-opening')).toEqual(expect.arrayContaining(
    placements.map(command => expect.objectContaining({
      kind: 'location-placement', item: { sku: command.sku, revision: command.revision },
      references: { movement_id: command.movement_id }, quantity: command.quantity, warehouse_delta: '0',
      source: { location_id: null }, destination: { location_id: command.location_id },
    })),
  ));
  expect(legacyRows.filter(row => row.kind !== 'preview-opening')).toHaveLength(2);
  expect(legacyRows.filter(row => row.kind === 'preview-opening' && row.item.sku === legacySku))
    .toMatchObject([{ item: { sku: legacySku, revision }, quantity: '6', warehouse_delta: '6' }]);
  expect(autoRows).toMatchObject([{ kind: 'preview-opening', item: { sku: 'NM2-AUT-00001', revision: null },
    quantity: '2', warehouse_delta: '2' }]);
  expect(autoRows).toHaveLength(1);
  const seedSeconds = (performance.now() - started) / 1000;
  const replayStarted = performance.now();
  await replay();
  expect(await readback()).toEqual(seeded);
  const replaySeconds = (performance.now() - replayStarted) / 1000;
  const restartStarted = performance.now();
  await test.step('Restart Inventory and Sales and verify original located admissions and stock', async () => {
    await restart();
    expect(await readback()).toEqual(seeded);
    await replay();
    expect(await readback()).toEqual(seeded);
  });
  const requestedEA = checks.reduce((sum, check) => sum + check.requested, 0);
  const heldEA = checks.reduce((sum, check) => sum + check.held, 0);
  console.log(`NovaMotion located history: ${JSON.stringify({
    companies: 2, warehouses: seeded.layouts.length, admissions: checks.length, requestedEA, heldEA,
    shortageEA: requestedEA - heldEA, stockedFinishedEA: Number(seeded.stock.total.physical),
    freeFinishedEA: Number(seeded.stock.total.available), journalRows: legacyRows.length + autoRows.length,
    locationPlacements: placements.length, seedSeconds, replaySeconds,
    restartReadReplaySeconds: (performance.now() - restartStarted) / 1000,
  })}`);
}
