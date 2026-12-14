import { readFileSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { expect, test, type Page } from '@playwright/test';
import { historyId } from './platform-company-history';
import { fixture, login, origin, type Owner, type Scope } from './platform-joined-owner';
import { kanbanActions, selectKanbanSnapshots } from './support/kanban';

const warehouses = '/v1/inventory/warehouses';
const kanban = '/v1/inventory/kanban';
const item = { sku: 'NM-2000', revision: 'A' };
const warehouseCode = 'KB-REPLENISH';
const warehouseName = 'Kanban replenishment';
const pointName = 'NovaMotion assembly line replenishment';
const containerQuantity = '4';
const foreignTenant = 'a260610d-ebcf-4bb7-b871-9d221ace30a8';

type Fixture = Scope & { warehouse: string };
type Warehouse = { id: string };
type Bin = { id: string; code: string };
type Position = { warehouse_id: string; location_id: string };
type Snapshot = { warehouse_revision: number; stock_revision: number };
type Stock = { total: ReturnType<typeof quantities> | null; count_snapshot?: Snapshot };
type Terms = {
  source: Position;
  destination: Position;
  sku: string;
  revision: string;
  unit: 'EA';
  container_quantity: string;
};
type Point = { point_id: string; active: boolean; revision: number; terms: Terms };
type Snapshots = { source_snapshot: Snapshot; destination_snapshot: Snapshot };
type Request = {
  request_id: string;
  point_id: string;
  point_revision: number;
  terms: Terms;
  status: 'outstanding' | 'completed';
  completion: (Snapshots & { movement_id: string; fulfilled_by: string }) | null;
};
type Movement = { references: { business_reference?: string; movement_id?: string } };
type Seed = Awaited<ReturnType<typeof seed>>;
type Evidence = Awaited<ReturnType<typeof evidence>>;

const quantities = (physical: number, held: number) => ({
  physical: String(physical), reserved: String(held), available: String(physical - held),
});

function stock(read: Owner, bin: Position) {
  return read<Stock>(`${warehouses}/${bin.warehouse_id}/stock?location_id=${bin.location_id}` +
    `&sku=${item.sku}&revision=${item.revision}`, 200);
}

async function seedBins(request: Owner, warehouse: string) {
  const path = `${warehouses}/${warehouse}`;
  const { rows } = await request<{ rows: Warehouse[] }>(`${warehouses}?prefix=${warehouseCode}`, 200);
  const saved = rows.find((row) => row.id === warehouse);
  const site = saved ?? await request<Warehouse>(warehouses, 201, 'POST', {
    code: warehouseCode, name: warehouseName, adopt_warehouse_id: warehouse,
  });
  expect(site).toMatchObject({ id: warehouse, code: warehouseCode, name: warehouseName, active: true });

  const locations = await request<{ rows: Bin[]; warehouse_revision: number }>(`${path}/locations`, 200);
  const general = locations.rows.find((row) => row.code === 'GENERAL');
  if (!general) throw new Error('Kanban warehouse must adopt the owner seed with a GENERAL root');
  let layout = locations.warehouse_revision;
  const bins: Position[] = [];
  for (const [code, name] of [['BULK', 'Central stock'], ['LINE', 'Assembly line']]) {
    let bin = locations.rows.find((row) => row.code === code);
    if (!bin) {
      const created = await request<Bin & { warehouse_revision: number }>(`${path}/locations`, 201, 'POST', {
        code, name, parent_id: general.id, expected_revision: layout,
      });
      layout = created.warehouse_revision;
      bin = created;
    }
    expect(bin).toMatchObject({ code, name, active: true, parent_id: general.id });
    bins.push({ warehouse_id: warehouse, location_id: bin.id });
  }
  const [source, destination] = bins;
  return { source, destination, layout };
}

async function seed(request: Owner, scope: Fixture) {
  const { source, destination, layout } = await seedBins(request, scope.warehouse);
  const id = (kind: string) => historyId(scope.organization, `managed-kanban-${kind}`, 1);
  const path = `${warehouses}/${scope.warehouse}`;
  const point_id = id('assembly-line');
  const pointPath = `${kanban}/replenishment-points/${point_id}`;
  const request_id = id('empty-container');
  const requestPath = `${kanban}/requests/${request_id}`;
  const terms: Terms = { source, destination, ...item, unit: 'EA', container_quantity: containerQuantity };
  const expectedPoint = { point_id, active: true, revision: 1, terms };

  const opening = {
    movement_id: id('opening'), location_id: source.location_id, expected_revision: layout,
    ...item, direction: 'put_away', quantity: '6',
  };
  const hold = {
    reservation_id: id('other-work'), location_id: source.location_id, expected_revision: layout,
    ...item, quantity: '2', business_reference: 'NovaMotion assembly work hold',
  };
  expect(await request(`${path}/stock-placements`, [200, 201], 'POST', opening))
    .toEqual({ movement_id: opening.movement_id });
  expect(await request(`${path}/stock-reservations`, [200, 201], 'POST', hold))
    .toMatchObject({ allocated: hold.quantity, requested: hold.quantity });

  const savedPoint = await request<Point | null>(pointPath, [200, 404]);
  const point = savedPoint ?? await request<Point>(pointPath, 201, 'PUT', {
    expected_revision: 0, active: true, terms,
  });
  expect(point).toMatchObject(expectedPoint);
  expect(await request(pointPath, 200)).toEqual(point);

  const signal = { request_id, point_id, expected_point_revision: 1 };
  const before = await Promise.all([stock(request, source), stock(request, destination)]);
  const saved = await request<Request>(`${kanban}/requests`, [200, 201], 'POST', signal);
  expect(saved).toMatchObject({ request_id, point_id, point_revision: 1, terms });
  expect(await request(`${kanban}/requests`, 200, 'POST', signal)).toEqual(saved);
  expect(await request(requestPath, 200)).toEqual(saved);
  expect(await Promise.all([stock(request, source), stock(request, destination)])).toEqual(before);
  const query = new URLSearchParams({ tenant: scope.tenant, organization: scope.organization });
  const bookmark = `/warehouses/kanban/requests/${request_id}?${query}`;
  return { point, signal, saved, bookmark, layout, opening, hold };
}

async function readState(request: Owner, point: Point, requestId: string, holdId: string) {
  const { source, destination } = point.terms;
  const path = `${warehouses}/${source.warehouse_id}`;
  const reference = `kanban:${requestId}`;
  const journal = await request<{ rows: Movement[]; next_after: string | null }>(`${path}/stock-movements`, 200);
  expect(journal.next_after, 'Dedicated warehouse journal fits one page').toBeNull();
  return {
    point: await request<Point>(`${kanban}/replenishment-points/${point.point_id}`, 200),
    request: await request<Request>(`${kanban}/requests/${requestId}`, 200),
    source: await stock(request, source),
    destination: await stock(request, destination),
    hold: await request(`${path}/stock-reservations/${holdId}`, 200),
    journal: journal.rows.filter((row) => row.references.business_reference === reference),
  };
}

function evidence(scope: Fixture, seeded: Seed, state: Awaited<ReturnType<typeof readState>>) {
  return {
    name: pointName, scope: { tenant: scope.tenant, organization: scope.organization },
    warehouse: { id: scope.warehouse, code: warehouseCode, name: warehouseName },
    bookmark: seeded.bookmark, opening_movement: seeded.opening.movement_id, hold_id: seeded.hold.reservation_id,
    ...state,
  };
}

function checkState(state: Awaited<ReturnType<typeof readState>>) {
  const { source, destination } = state.point.terms;
  expect(state.hold).toMatchObject({
    allocation: { location_id: source.location_id, requested: '2', allocated: '2', shortage: '0' },
    settlement: null,
  });
  if (state.request.status === 'outstanding') {
    expect(state.request.completion).toBeNull();
    expect(state.source.total).toEqual(quantities(6, 2));
    expect(state.destination.total).toBeNull();
    expect(state.journal).toEqual([]);
    return;
  }
  const completion = state.request.completion;
  if (!completion) throw new Error('Completed Kanban request has no owner posting');
  expect(state.source.total).toEqual(quantities(2, 2));
  expect(state.destination.total).toEqual(quantities(4, 0));
  expect(state.journal).toEqual([expect.objectContaining({
    kind: 'location-transfer', actor: completion.fulfilled_by, item, unit: 'EA',
    quantity: containerQuantity, warehouse_delta: '0',
    source: { location_id: source.location_id }, destination: { location_id: destination.location_id },
    references: { movement_id: completion.movement_id, business_reference: `kanban:${state.request.request_id}` },
  })]);
}

function snapshots(state: Awaited<ReturnType<typeof readState>>, layout: number): Snapshots {
  const source = state.source.count_snapshot;
  if (!source) throw new Error('The stocked Kanban source lacks a versioned snapshot');
  return {
    source_snapshot: source,
    destination_snapshot: state.destination.count_snapshot ?? { warehouse_revision: layout, stock_revision: 0 },
  };
}

async function replayFulfillment(request: Owner, saved: Request) {
  if (!saved.completion) throw new Error('Replaying fulfillment requires a completed owner request');
  const { source_snapshot, destination_snapshot } = saved.completion;
  const path = `${kanban}/requests/${saved.request_id}/fulfillment`;
  expect(await request(path, 200, 'PUT', { source_snapshot, destination_snapshot })).toEqual(saved);
  await request(path, 409, 'PUT', {
    source_snapshot: { ...source_snapshot, stock_revision: source_snapshot.stock_revision + 1 },
    destination_snapshot,
  });
}

async function openRequest(page: Page, requestId: string) {
  const { main } = kanbanActions(page);
  await page.getByRole('link', { name: 'Warehouses', exact: true }).click();
  await main.getByRole('link', { name: 'Kanban replenishment', exact: true }).click();
  const link = main.getByRole('link', { name: /NM-2000 · A ·/ });
  await expect(link).toHaveAttribute('href', new RegExp(`/requests/${requestId}\\?`));
  await link.click();
  const detail = main.getByRole('region', { name: 'Replenishment request · NM-2000' });
  for (const name of ['Central stock · BULK', 'Assembly line · LINE']) {
    await expect(detail.getByText(`${warehouseName} · ${warehouseCode} / ${name}`, { exact: true })).toBeVisible();
  }
}

test('joined source Workspace seeds and rehearses managed Kanban', async ({ page, browser }) => {
  const scope = JSON.parse(readFileSync(fixture('KANBAN_SCOPE'), 'utf8')) as Fixture;
  const artifacts = fixture('KANBAN_ARTIFACTS');
  const filename = join(artifacts, 'kanban-evidence.json');
  const phase = fixture('KANBAN_PHASE');
  expect(['seed', 'refill', 'readback'], 'Kanban rehearsal phase').toContain(phase);
  const { request, permissions } = await login(page, scope, 'production');
  expect(permissions.filter((permission) => permission.startsWith('inventory.kanban.')).sort()).toEqual([
    'inventory.kanban.fulfill', 'inventory.kanban.read', 'inventory.kanban.setup', 'inventory.kanban.signal',
  ]);
  if (phase === 'readback') {
    const saved = JSON.parse(readFileSync(filename, 'utf8')) as Evidence;
    const read = () => readState(request, saved.point, saved.request.request_id, saved.hold_id);
    const expected = {
      point: saved.point, request: saved.request, source: saved.source, destination: saved.destination,
      hold: saved.hold, journal: saved.journal,
    };
    expect(await read()).toEqual(expected);
    await replayFulfillment(request, saved.request);
    expect(await read()).toEqual(expected);
    writeFileSync(filename, JSON.stringify({ ...saved, inventory_restart_readback: true }, null, 2) + '\n');
    return;
  }

  const seeded = await seed(request, scope);
  const { point, signal, saved, hold } = seeded;
  const read = () => readState(request, point, signal.request_id, hold.reservation_id);
  const initial = await read();
  checkState(initial);
  expect(initial.point).toEqual(point);
  expect(initial.request).toEqual(saved);
  expect(await request(`${kanban}/requests?point_id=${point.point_id}&status=${saved.status}`, 200))
    .toEqual({ rows: [saved], next_after: null });
  expect(await seed(request, scope)).toEqual(seeded);
  expect(await read()).toEqual(initial);

  const path = `${kanban}/requests/${signal.request_id}`;
  const command = snapshots(initial, seeded.layout);
  await request(path, 403, 'GET', undefined, scope.otherOrganization);
  await request(path, 403, 'GET', undefined, scope.organization, foreignTenant);
  const auditor = await browser.newPage();
  try {
    const reader = await login(auditor, scope, 'auditor');
    expect(reader.permissions.filter((permission) => permission.startsWith('inventory.kanban.')))
      .toEqual(['inventory.kanban.read']);
    expect(await reader.request(path, 200)).toEqual(saved);
    await reader.request(`${path}/fulfillment`, 403, 'PUT', command);
  } finally {
    await auditor.close();
  }
  expect(await read()).toEqual(initial);

  let final = initial;
  if (saved.status === 'outstanding') {
    await openRequest(page, signal.request_id);
    const { main, action } = kanbanActions(page);
    await expect(main.getByText('Outstanding', { exact: true })).toBeVisible();
    await page.screenshot({ path: join(artifacts, 'kanban-outstanding.png') });
    if (phase === 'refill') {
      await request(`${path}/fulfillment`, 409, 'PUT', {
        ...command,
        source_snapshot: { ...command.source_snapshot, stock_revision: command.source_snapshot.stock_revision + 1 },
      });
      await action('Review current bin snapshots').click();
      await expect(main.getByText('No balance is recorded', { exact: false })).toBeVisible();
      await selectKanbanSnapshots(main);
      expect(await read()).toEqual(initial);
      const [posting] = await Promise.all([
        page.waitForResponse((response) =>
          response.url() === `${origin}${path}/fulfillment` && response.request().method() === 'PUT'),
        action('Post reviewed refill').click(),
      ]);
      expect(posting.status()).toBe(201);
      expect(posting.request().postDataJSON()).toEqual(command);
      await expect(main.getByRole('region', { name: 'Recorded movement' })
        .getByText('4 EA', { exact: true })).toBeVisible();
      await page.screenshot({ path: join(artifacts, 'kanban-completed.png') });
      final = await read();
    }
  }
  if (phase === 'refill') {
    expect(final.request.status).toBe('completed');
    checkState(final);
    expect(final.point).toEqual(initial.point);
    expect(final.hold).toEqual(initial.hold);
    await replayFulfillment(request, final.request);
    expect(await read()).toEqual(final);
    expect(await request(`${kanban}/requests?point_id=${point.point_id}&status=outstanding`, 200))
      .toEqual({ rows: [], next_after: null });
    expect(await request(`${kanban}/requests?point_id=${point.point_id}&status=completed`, 200))
      .toEqual({ rows: [final.request], next_after: null });
  }
  writeFileSync(filename, JSON.stringify(evidence(scope, seeded, final), null, 2) + '\n');
  console.log(`${pointName}: ${final.request.status}, ${containerQuantity} EA. Open ${origin}${seeded.bookmark}`);
});
