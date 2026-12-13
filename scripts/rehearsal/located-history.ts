import { expect, test } from '@playwright/test';
import { historyId, readOrderNumber, type Order, type OwnerRequest } from './platform-company-history';

type Scope = { organization: string };
export type LocatedConfig = {
  inventory: string;
  legacyOrganization: string;
  legacyWarehouse: string;
  automationWarehouse: string;
};
type Warehouse = { id: string; revision: number; code: string };
type AdmissionCommand = {
  warehouse_id: string; expected_warehouse_revision: number; expected_order_revision: number;
};
type Commitment = { location_id: string; quantity: string };
export type SettlementIntent = AdmissionCommand & {
  action: 'consume' | 'release'; reason: string; confirmation_event_id: string; commitments: Commitment[];
};
export type Settlement = {
  intent: SettlementIntent; actor: string; recorded_at: string; quantity: string; physical_delta: string;
  effects: { location_id: string; physical_delta: string; held_delta: string; free_delta: string }[];
};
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
  automation, neighbor, sales, automationOrders, request, restart, allocateInWorkspace, settleInWorkspace,
}: {
  automation: Scope; neighbor: Scope; sales: string; automationOrders: Order[];
  request: OwnerRequest; restart: () => Promise<void>;
  allocateInWorkspace: (order: Order, number: string, warehouse: Warehouse,
    command: AdmissionCommand) => Promise<unknown>;
  settleInWorkspace: (order: Order, number: string, intent: SettlementIntent) => Promise<Settlement>;
}) {
  const started = performance.now();
  const legacy = { organization: config.legacyOrganization };
  const legacySku = 'NM-2000';
  const revision = 'A';
  const orderPath = `${sales}/v1/sales/orders`;
  const inventory = `${config.inventory}/v1/inventory`;
  const warehouses = `${inventory}/warehouses`;
  const [first] = automationOrders;

  const partners = await request<{ items: { id: string; code: string }[] }>(
    '/v1/partners?role=customer&limit=1', legacy, [200],
  );
  const [customer] = partners.items;
  expect(customer.code).toBe('CUS-ATLAS');
  const legacyOrders: Order[] = [];
  const legacyNumbers: string[] = [];
  for (const [index, pieces] of ['4', '4', '1'].entries()) {
    const ordinal = index + 1;
    const id = historyId(legacy.organization, 'located-order', ordinal);
    const draft = { id, customer_id: customer.id, sku: legacySku, product_revision: revision, pieces };
    const saved = await request<Order>(orderPath, legacy, [201], draft);
    const confirm = { command_id: historyId(legacy.organization, 'located-confirm', ordinal), expected_revision: 1 };
    const confirmed = await request<Order>(`${orderPath}/${id}/confirmation`, legacy, [200], confirm);
    expect(confirmed).toEqual({ ...saved, revision: 2, status: 'confirmed',
      confirmation_event_id: expect.any(String), confirmed_at: expect.any(String) });
    expect(confirmed.line).toMatchObject({ sku: legacySku, product_revision: revision, pieces, unit: 'EA' });
    expect(await request(orderPath, legacy, [200], draft)).toEqual(saved);
    expect(await request(`${orderPath}/${id}/confirmation`, legacy, [200], confirm)).toEqual(confirmed);
    legacyOrders.push(confirmed);
    legacyNumbers.push(await readOrderNumber(request, sales, legacy, confirmed, neighbor));
  }
  expect(new Set(legacyNumbers).size).toBe(legacyOrders.length);
  console.log(`Located Sales orders: ${legacyNumbers.join(', ')} in ${legacy.organization}`);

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

  // Use all three quick lines or the first 100 rich lines. Serial owner calls
  // bound the load and keep deterministic claim order for the legacy bins.
  const automationSample = automationOrders.slice(0, 100);
  expect(new Set(automationSample.map(order => order.id)).size).toBe(automationSample.length);
  expect(automationSample.every(order => order.line.sku === first.line.sku &&
    order.line.product_revision === revision)).toBe(true);
  const checks = [
    { order: legacyOrders[0], scope: legacy, warehouse: layout.id, warehouseRevision: layout.revision,
      holds: [{ location_id: a.id, quantity: '2' }, { location_id: b.id, quantity: '2' }] },
    { order: legacyOrders[1], scope: legacy, warehouse: layout.id, warehouseRevision: layout.revision,
      holds: [{ location_id: b.id, quantity: '1' }] },
    ...automationSample.map(order => ({
      order, scope: automation, warehouse: config.automationWarehouse, warehouseRevision: 1, holds: [],
    })),
    // Admit the follow-up order only after the second legacy order releases its one held EA.
    { order: legacyOrders[2], scope: legacy, warehouse: layout.id, warehouseRevision: layout.revision,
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
  const [consumeLine, releaseLine, target] = checks;
  const followUp = checks.at(-1)!;
  const initialChecks = checks.slice(0, -1);
  const put = { method: 'PUT' } as const;
  await request(target.path, automation, [409], { ...target.command, expected_order_revision: 1 }, put);
  await request(target.path, neighbor, [403], target.command, put);
  await request(target.path, automation, [403], target.command, { ...put, wrongTenant: true });
  await request(stocked.path, automation, [404]);
  for (const check of initialChecks) {
    await request(check.path, check.scope, [404]);
    const admission = check === consumeLine
      ? await allocateInWorkspace(check.order, legacyNumbers[0], layout, check.command)
      : await request(check.path, check.scope, [201], check.command, put);
    expect(admission).toEqual(check.expected);
  }
  await request(target.path, legacy, [404]);
  await request(target.path, neighbor, [404]);
  await request(target.path, automation, [409], {
    ...target.command, expected_warehouse_revision: 2,
  }, put);
  // Located admissions are deliberately absent from the legacy plan contract.
  await request(`${inventory}/reservations/${target.key}/material-plan`, automation, [404]);
  const converted = initialChecks.filter(check => check.order.source_quotation);
  expect(converted.length).toBeGreaterThan(0);
  const quotedPlan = `${inventory}/reservations/${converted[0].key}/material-plan`;
  // The actual create operation needs a legacy reservation. A confirmed
  // converted line and valid located admission still cannot supply it.
  await request(quotedPlan, automation, [404], undefined, { method: 'POST' });
  console.log(`Located quotation handoff: POST ${new URL(quotedPlan).pathname} → HTTP 404; `
    + `retained ${converted.length} scoped admissions with quotation references`);

  async function legacyBalance(physical: number, held: number, binA: Quantities, binB: Quantities) {
    const stock = await request<Stock>(legacyStock, legacy, [200]);
    expect(stock).toMatchObject({
      warehouse_id: layout.id, sku: legacySku, revision, unit: 'EA', total: amounts(physical, held),
    });
    expect(Object.fromEntries(stock.buckets.map(({ location_id, ...balance }) => [location_id ?? 'pool', balance])))
      .toEqual({ pool: amounts(1, 0), [a.id]: binA, [b.id]: binB });
    return stock;
  }

  const settlements = new Map<string, Settlement>();
  const settlementPath = (check: typeof target) => `${check.path}/settlement`;

  async function readback(final = true) {
    for (const [index, order] of legacyOrders.entries()) {
      expect(await readOrderNumber(request, sales, legacy, order)).toBe(legacyNumbers[index]);
    }
    for (const check of final ? checks : initialChecks) {
      expect(await request(check.path, check.scope, [200])).toEqual(check.expected);
      expect(await request(`${orderPath}/${check.order.id}`, check.scope, [200])).toEqual(check.order);
      expect(await request(settlementPath(check), check.scope, [200])).toEqual({
        admission: check.expected, current_warehouse_revision: check.command.expected_warehouse_revision,
        settlement: settlements.get(check.key) ?? null,
      });
    }
    const stock = final
      ? await legacyBalance(1, 0, amounts(0, 0), amounts(0, 0))
      : await legacyBalance(6, 5, amounts(2, 2), amounts(3, 3));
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
      const saved = settlements.get(check.key)!;
      expect(await request(settlementPath(check), check.scope, [200], saved.intent, put)).toEqual(saved);
    }
  }

  const admitted = await readback(false);
  const legacyRows = admitted.layouts[0].journal.rows;
  const autoRows = admitted.layouts[1].journal.rows;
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
  const admissionSeconds = (performance.now() - started) / 1000;
  const settlementStarted = performance.now();
  for (const check of checks) {
    const consuming = check === consumeLine || check === followUp;
    const path = settlementPath(check);
    const intent: SettlementIntent = {
      ...check.command, action: consuming ? 'consume' : 'release',
      reason: consuming ? 'Reviewed NovaMotion picking commitment' : 'Close reviewed NovaMotion hold',
      confirmation_event_id: check.expected.confirmation_event_id, commitments: check.expected.commitments,
    };
    if (check === consumeLine) {
      await request(path, legacy, [403], intent, { ...put, wrongTenant: true });
      await request(path, legacy, [409], { ...intent, commitments: intent.commitments.slice(1) }, put);
    } else if (check === target) {
      await request(path, automation, [409], { ...intent, action: 'consume' }, put);
      await request(path, neighbor, [403], intent, put);
      await request(path, neighbor, [404]);
    } else if (check === followUp) {
      await request(check.path, legacy, [404]);
      expect(await request(check.path, legacy, [201], check.command, put)).toEqual(check.expected);
      await legacyBalance(2, 1, amounts(0, 0), amounts(1, 1));
    }
    const saved = check === consumeLine
      ? await settleInWorkspace(check.order, legacyNumbers[0], intent)
      : await request<Settlement>(path, check.scope, [201], intent, put);
    expect(saved).toEqual({
      intent, actor: expect.any(String), recorded_at: expect.any(String), quantity: String(check.held),
      physical_delta: consuming ? String(-check.held) : '0',
      effects: intent.commitments.map(({ location_id, quantity }) => ({
        location_id, physical_delta: consuming ? `-${quantity}` : '0', held_delta: `-${quantity}`,
        free_delta: consuming ? '0' : quantity,
      })),
    });
    settlements.set(check.key, saved);
    if (check === consumeLine) {
      await request(path, legacy, [409], { ...intent, action: 'release' }, put);
      await legacyBalance(2, 1, amounts(0, 0), amounts(1, 1));
    }
    if (check === releaseLine) await legacyBalance(2, 0, amounts(0, 0), amounts(1, 0));
  }
  const settled = await readback();
  // Terminal facts have their own scoped read; v1's movement list excludes them.
  expect(settled.layouts).toEqual(admitted.layouts);
  const settlementSeconds = (performance.now() - settlementStarted) / 1000;
  const replayStarted = performance.now();
  await replay();
  expect(await readback()).toEqual(settled);
  const replaySeconds = (performance.now() - replayStarted) / 1000;
  const restartStarted = performance.now();
  await test.step('Restart Inventory and Sales and verify original commitments and terminal facts', async () => {
    await restart();
    expect(await readback()).toEqual(settled);
    await replay();
    expect(await readback()).toEqual(settled);
  });
  const requestedEA = checks.reduce((sum, check) => sum + check.requested, 0);
  const heldEA = checks.reduce((sum, check) => sum + check.held, 0);
  const facts = [...settlements.values()];
  console.log(`NovaMotion located history: ${JSON.stringify({
    companies: [legacy, automation].map(scope => {
      const scoped = checks.filter(check => check.scope === scope);
      const requested = scoped.reduce((sum, check) => sum + check.requested, 0);
      const held = scoped.reduce((sum, check) => sum + check.held, 0);
      const stock = scope === legacy ? settled.stock : settled.automationStock;
      return {
        organization: scope.organization, warehouse: scoped[0].command.warehouse_id,
        admissions: scoped.length, requestedEA: requested, originallyHeldEA: held, shortageEA: requested - held,
        settlementFacts: scoped.filter(check => settlements.has(check.key)).length, finalStockEA: stock.total,
      };
    }),
    warehouses: settled.layouts.length, admissions: checks.length, requestedEA, originallyHeldEA: heldEA,
    quotationAdmissions: converted.length,
    shortageEA: requestedEA - heldEA, stockedFinishedEA: Number(settled.stock.total.physical),
    heldFinishedEA: Number(settled.stock.total.reserved), freeFinishedEA: Number(settled.stock.total.available),
    warehouseMovementRows: legacyRows.length + autoRows.length, locationPlacements: placements.length,
    settlementFacts: facts.length, physicalConsumptionFacts: facts.filter(fact => Number(fact.physical_delta) < 0).length,
    consumedEA: facts.reduce((sum, fact) => sum - Number(fact.physical_delta), 0),
    releasedEA: facts.reduce((sum, fact) => sum + (fact.intent.action === 'release' ? Number(fact.quantity) : 0), 0),
    zeroQuantityClosures: facts.filter(fact => fact.quantity === '0').length,
    admissionSeconds, settlementSeconds, replaySeconds,
    restartReadReplaySeconds: (performance.now() - restartStarted) / 1000,
  })}`);
}
