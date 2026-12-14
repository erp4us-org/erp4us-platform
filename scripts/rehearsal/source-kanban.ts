import { readFileSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { expect, test } from '@playwright/test';
import { historyId } from './platform-company-history';
import { fixture, login, type Owner, type Scope } from './platform-joined-owner';

const warehouses = '/v1/inventory/warehouses';
const kanban = '/v1/inventory/kanban';
const item = { sku: 'NM-2000', revision: 'A' };
const warehouseCode = 'KB-REPLENISH';
const warehouseName = 'Kanban replenishment';
const pointName = 'NovaMotion assembly line replenishment';
const containerQuantity = '4';

type Fixture = Scope & { warehouse: string };
type Warehouse = { id: string; revision: number };
type Bin = { id: string; code: string; name: string; active: boolean; warehouse_revision: number };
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
type Request = {
  request_id: string;
  point_id: string;
  point_revision: number;
  terms: Terms;
  status: 'outstanding' | 'completed';
  completion: { movement_id: string; fulfilled_by: string } | null;
};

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

  const locations = await request<{ rows: Bin[] }>(`${path}/locations`, 200);
  const general = locations.rows.find((row) => row.code === 'GENERAL');
  if (!general) throw new Error('Kanban warehouse must adopt the owner seed with a GENERAL root');
  let layout = site.revision;
  const bins: Position[] = [];
  for (const [code, name] of [['BULK', 'Central stock'], ['LINE', 'Assembly line']]) {
    const savedBin = locations.rows.find((row) => row.code === code);
    const bin = savedBin ?? await request<Bin>(`${path}/locations`, 201, 'POST', {
      code, name, parent_id: general.id, expected_revision: layout,
    });
    expect(bin).toMatchObject({ code, name, active: true, parent_id: general.id });
    if (!savedBin) layout = bin.warehouse_revision;
    bins.push({ warehouse_id: warehouse, location_id: bin.id });
  }
  const [source, destination] = bins;
  return { source, destination, layout };
}

test('seed the managed NovaMotion Kanban point and an empty-container request', async ({ page }) => {
  const scope = JSON.parse(readFileSync(fixture('KANBAN_SCOPE'), 'utf8')) as Fixture;
  const { request } = await login(page, scope, 'production');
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

  const savedPoint = await request(pointPath, [200, 404]);
  const point = savedPoint ?? await request(pointPath, 201, 'PUT', {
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
  if (saved.status === 'outstanding') {
    expect(saved.completion).toBeNull();
    expect(before[0].total).toEqual(quantities(6, 2));
    expect(before[1].total).toBeNull();
  }

  const query = new URLSearchParams({ tenant: scope.tenant, organization: scope.organization });
  const bookmark = `/warehouses/kanban/requests/${request_id}?${query}`;
  writeFileSync(join(fixture('KANBAN_ARTIFACTS'), 'kanban-evidence.json'), JSON.stringify({
    name: pointName, scope: { tenant: scope.tenant, organization: scope.organization },
    warehouse: { id: scope.warehouse, code: warehouseCode, name: warehouseName },
    point, request: saved, bookmark, opening_movement: opening.movement_id, hold: hold.reservation_id,
  }, null, 2));
  console.log(`${pointName}: ${saved.status}, ${containerQuantity} EA. Open ${bookmark}`);
});
