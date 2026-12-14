import { readFileSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { expect, test, type Page } from '@playwright/test';
import { historyId } from './platform-company-history';
import { fillKeycloakLogin } from './support/preview-browser';
import { selectCompanyScope } from './support/workspace-preferences';

const origin = 'https://workspace.novamotion.localhost:14201';
const issuer = 'https://login.novamotion.localhost:9443/realms/erp4us-preview';
const sales = '/v1/sales/partial-orders';
const directory = '/v1/sales/order-directory';
const combinedDirectory = `${directory}/combined`;
const foreignTenant = 'a260610d-ebcf-4bb7-b871-9d221ace30a8';
const inventory = '/v1/inventory';
const warehouses = `${inventory}/warehouses`;
const sku = 'NM-2000';
const revision = 'A';

type Scope = {
  tenant: string;
  organization: string;
  otherOrganization: string;
  warehouses: Record<string, string>;
};
type Order = {
  id: string;
  revision: number;
  order_number: string;
  lines: { id: string; sku: string; pieces: string; unit: string }[];
};
type OrderReference = Pick<Order, 'id' | 'order_number'> & { kind: 'legacy' | 'partial-delivery' };
type Site = { id: string; bin: string; layout: number };
type Position = {
  current_warehouse_revision: number;
  admission: { requested: string };
  position: { revision: number; held: string; shipped: string; backordered: string };
};
type Owner = ReturnType<typeof owner>;

function fixture(name: string) {
  const path = process.env[name];
  if (!path) throw new Error(`Missing ${name}`);
  return path;
}

async function login(page: Page, scope: Scope, user: 'production' | 'auditor') {
  await page.context().route('**/*', (route) => {
    const target = new URL(route.request().url()).origin;
    return target === origin || target === new URL(issuer).origin ? route.continue() : route.abort();
  });
  let session;
  try {
    const passwords = JSON.parse(readFileSync(join(fixture('ERP4US_IDENTITY_DIR'), 'credentials.json'), 'utf8'));
    await page.goto(`${origin}/local-access`);
    const [auth, exchange, verified] = await Promise.all([
      page.waitForRequest((request) => request.url().startsWith(`${issuer}/protocol/openid-connect/auth?`)),
      page.waitForResponse(`${issuer}/protocol/openid-connect/token`),
      page.waitForResponse(`${origin}/v1/session`),
      fillKeycloakLogin(page, issuer, user, passwords[user]),
    ]);
    expect(new URL(auth.url()).searchParams.get('code_challenge_method')).toBe('S256');
    expect(exchange.status()).toBe(200);
    session = verified;
  } catch {
    throw new Error(`Disposable HTTPS Keycloak login failed for ${user}`);
  }
  expect(session.status()).toBe(200);
  const { grants } = await session.json() as {
    grants: { tenant_id: string; organization_id: string; permissions: string[] }[];
  };
  const grant = grants.find((entry) => entry.tenant_id === scope.tenant && entry.organization_id === scope.organization);
  expect(grant?.permissions).toEqual(expect.arrayContaining([
    'sales.order.read', 'inventory.reservation.read', 'inventory.warehouse-stock.journal.read',
  ]));
  if (user === 'auditor') {
    expect(grant?.permissions.filter((permission) => /^(inventory|sales)\./.test(permission)).sort()).toEqual([
      'inventory.reservation.read', 'inventory.warehouse-stock.journal.read', 'sales.order.read',
    ]);
  }
  const authorization = await session.request().headerValue('authorization');
  if (!authorization?.startsWith('Bearer ')) throw new Error('Missing fixture bearer');
  await selectCompanyScope(page.getByLabel('Company and organization'), scope.tenant, scope.organization);
  return owner(page, scope, authorization);
}

function owner(page: Page, scope: Scope, authorization: string) {
  return async <T>(path: string, expected: number, method = 'GET', body?: object,
                   organization = scope.organization, tenant = scope.tenant) => {
    const result = await page.evaluate(async ({ path, method, headers, body }) => {
      const response = await fetch(path, {
        method, headers, body: body && JSON.stringify(body), redirect: 'error',
        signal: AbortSignal.timeout(10_000),
      });
      return { status: response.status, data: response.ok ? await response.json() : null };
    }, {
      path, method, body,
      headers: {
        authorization, 'X-Erp4us-Tenant': tenant, 'X-Erp4us-Organization': organization,
        ...(body && { 'Content-Type': 'application/json' }),
      },
    });
    expect(result.status, `${method} ${path}`).toBe(expected);
    return result.data as T;
  };
}

const quantities = (physical: number, held: number) => ({
  physical: String(physical), reserved: String(held), available: String(physical - held),
});

async function binStock(request: Owner, site: Site, physical: number, held: number) {
  const stock = await request(`${warehouses}/${site.id}/stock?sku=${sku}&revision=${revision}&location_id=${site.bin}`, 200);
  expect(stock).toMatchObject({ total: quantities(physical, held) });
}

async function putAway(request: Owner, scope: Scope, code: string, pieces: number) {
  const id = scope.warehouses[code];
  const path = `${warehouses}/${id}`;
  expect(await request(warehouses, 201, 'POST', { code, name: code, adopt_warehouse_id: id }))
    .toMatchObject({ id, code, linked_existing: true, revision: 1 });
  const { rows } = await request<{ rows: { id: string; code: string }[] }>(`${path}/locations`, 200);
  expect(rows).toEqual([expect.objectContaining({ code: 'GENERAL' })]);
  const bin = await request<{ id: string; warehouse_revision: number }>(`${path}/locations`, 201, 'POST', {
    code: 'A', name: 'A', parent_id: rows[0].id, expected_revision: 1,
  });
  const site = { id, bin: bin.id, layout: bin.warehouse_revision };
  const placement = {
    movement_id: historyId(scope.organization, `partial-opening-${code}`, 1),
    expected_revision: site.layout, location_id: site.bin,
    sku, revision, quantity: String(pieces), direction: 'put_away',
  };
  expect(await request(`${path}/stock-placements`, 201, 'POST', placement))
    .toEqual({ movement_id: placement.movement_id });
  expect(await request(`${path}/stock-placements`, 200, 'POST', placement))
    .toEqual({ movement_id: placement.movement_id });
  await binStock(request, site, pieces, 0);
  return site;
}

function orderBookmark(scope: Scope, order: OrderReference) {
  return `/sales/orders/${order.id}?tenant=${scope.tenant}&organization=${scope.organization}&kind=${order.kind}`;
}

async function findNumber(page: Page, scope: Scope, order: OrderReference, submit: () => Promise<unknown>) {
  const { order_number, id, kind } = order;
  const [response] = await Promise.all([
    page.waitForResponse(reply => {
      const url = new URL(reply.url());
      return url.origin === origin && url.pathname === combinedDirectory &&
        url.searchParams.get('order_number') === order_number && reply.request().method() === 'GET';
    }, { timeout: 15_000 }),
    submit(),
  ]);
  expect(response.status()).toBe(200);
  expect(await response.request().headerValue('x-erp4us-tenant')).toBe(scope.tenant);
  expect(await response.request().headerValue('x-erp4us-organization')).toBe(scope.organization);
  const filter = new URL(response.url()).searchParams;
  expect(filter.has('order_id')).toBe(false);
  expect(filter.has('after')).toBe(false);
  expect(await response.json()).toEqual({
    items: [{ kind, order_number, order: expect.objectContaining({ id }) }], next_after: null,
  });
  await expect(page.getByLabel('Search orders by')).toHaveValue('order_number');
  await expect(page.getByLabel('Exact reference')).toHaveValue(order_number);
  const link = page.getByRole('table', { name: 'Saved orders' }).getByRole('link', { name: order_number, exact: true });
  await expect(link).toHaveAttribute('href', orderBookmark(scope, order));
  return link;
}

async function openOrder(page: Page, scope: Scope, order: OrderReference, viaGoal = false) {
  const link = await findNumber(page, scope, order, async () => {
    if (viaGoal) {
      const goal = page.getByRole('textbox', { name: 'What do you want to do?' });
      await goal.fill(order.order_number);
      await goal.press('Enter');
    } else {
      await page.getByRole('link', { name: 'Sales orders', exact: true }).click();
      await page.getByLabel('Search orders by').selectOption('order_number');
      await page.getByLabel('Exact reference').fill(order.order_number);
      await page.getByRole('button', { name: 'Find orders', exact: true }).click();
    }
  });
  await link.click();
  await expect(page).toHaveURL(origin + orderBookmark(scope, order));
  await expect(page.getByRole('heading', { name: order.order_number, exact: true })).toBeVisible();
}

function row(page: Page, requested: number) {
  // The same stocked catalog item is sold twice, from independent warehouses.
  return page.getByRole('row').filter({
    has: page.locator('td:first-of-type').filter({ hasText: new RegExp(`^${requested} EA$`) }),
  }).filter({ has: page.getByRole('button', { name: `${sku} / ${revision}`, exact: true }) });
}

async function showPositions(page: Page, first: number[]) {
  await expect(row(page, 10).getByRole('cell')).toHaveText(first.map((value) => `${value} EA`));
  await expect(row(page, 3).getByRole('cell')).toHaveText(['3 EA', '3 EA', '0 EA', '3 EA', '0 EA']);
}

test('joined source Workspace finds real Sales numbers and reconciles a partial delivery', async ({ page, browser }) => {
  const scope = JSON.parse(readFileSync(fixture('PARTIAL_SCOPE'), 'utf8')) as Scope;
  const artifacts = fixture('PARTIAL_ARTIFACTS');
  const request = await login(page, scope, 'production');
  const ordinaryId = historyId(scope.organization, 'located-order', 1);
  const ordinaryRead = await request<{ items: { order_number: string; order: { id: string } }[] }>(
    `${directory}?order_id=${ordinaryId}`, 200,
  );
  expect(ordinaryRead.items).toEqual([{
    order_number: expect.stringMatching(/^SO-\d{8}$/), order: expect.objectContaining({ id: ordinaryId }),
  }]);
  const ordinary = { id: ordinaryId, order_number: ordinaryRead.items[0].order_number, kind: 'legacy' } as const;
  const shipping = await putAway(request, scope, 'PF-SHIPPING', 6);
  const source = await putAway(request, scope, 'PF-SOURCE', 4);
  const second = await putAway(request, scope, 'PF-SECOND', 3);

  const id = historyId(scope.organization, 'partial-order', 1);
  const orderPath = `${sales}/${id}`;
  const { items } = await request<{ items: { id: string; code: string }[] }>(
    '/v1/partners?role=customer&limit=1', 200,
  );
  expect(items[0].code).toBe('CUS-ATLAS');
  const lines = ['10', '3'].map((pieces) => ({ sku, product_revision: revision, pieces }));
  const payload = { id, customer_id: items[0].id, shipment_terms: 'partial-delivery', lines };
  const draft = await request<Order>(sales, 201, 'POST', payload);
  expect(draft).toMatchObject({ id, status: 'draft', revision: 1 });
  expect(await request(sales, 200, 'POST', payload)).toEqual(draft);
  const confirm = { command_id: historyId(scope.organization, 'partial-confirm', 1), expected_revision: draft.revision };
  const order = await request<Order>(`${orderPath}/confirmation`, 200, 'POST', confirm);
  expect(order).toMatchObject({ id, status: 'confirmed', revision: 2, lines: draft.lines });
  expect(order.order_number).toMatch(/^SO-\d{8}$/);
  expect(order.lines).toMatchObject(lines.map((line) => ({ ...line, unit: 'EA' })));
  expect(new Set(order.lines.map((line) => line.id)).size).toBe(2);
  expect(await request(`${orderPath}/confirmation`, 200, 'POST', confirm)).toEqual(order);
  await request(orderPath, 404, 'GET', undefined, scope.otherOrganization);

  const fulfillment = (line: Order['lines'][number]) => `${inventory}/order-admissions/${id}/${line.id}/fulfillment`;
  const [firstPath, secondPath] = order.lines.map(fulfillment);
  for (const [path, site, allocated, shortage] of [[firstPath, shipping, '6', '4'], [secondPath, second, '3', '0']] as const) {
    const command = { warehouse_id: site.id, expected_warehouse_revision: site.layout, expected_order_revision: 2 };
    const admitted = await request(path, 201, 'PUT', command);
    expect(admitted).toMatchObject({
      warehouse_id: site.id, allocated, shortage, commitments: [{ location_id: site.bin, quantity: allocated }],
    });
    expect(await request(path, 200, 'PUT', command)).toEqual(admitted);
  }
  const initial = await request<Position>(firstPath, 200);
  expect(initial.position).toMatchObject({ held: '6', shipped: '0', backordered: '4', revision: 1 });

  const partial = { id, order_number: order.order_number, kind: 'partial-delivery' } as const;
  expect(partial.order_number).not.toBe(ordinary.order_number);
  for (const reference of [ordinary, partial]) {
    const lookup = `${combinedDirectory}?order_number=${reference.order_number}`;
    // Number series are scoped: another organization can have the same number
    // without being allowed to see the legacy NovaMotion record.
    const sibling = await request<{ items: { order: { id: string } }[] }>(
      lookup, 200, 'GET', undefined, scope.otherOrganization,
    );
    expect(sibling.items.map(item => item.order.id)).not.toContain(reference.id);
    await request(lookup, 403, 'GET', undefined, scope.organization, foreignTenant);
  }
  const bookmark = orderBookmark(scope, partial);
  writeFileSync(join(artifacts, 'partial-order.json'), JSON.stringify({
    order_id: id, order_number: order.order_number, url: origin + bookmark,
    tenant: scope.tenant, organization: scope.organization, requested: order.lines.map((line) => line.pieces),
    warehouses: scope.warehouses,
    ordinary_order: {
      order_id: ordinary.id, order_number: ordinary.order_number, url: origin + orderBookmark(scope, ordinary),
    },
  }, null, 2) + '\n');
  console.log(`Ordinary order ${ordinary.order_number}: ${origin}${orderBookmark(scope, ordinary)}`);
  console.log(`Partial order ${order.order_number}: ${origin}${bookmark}`);
  await openOrder(page, scope, ordinary);
  await findNumber(page, scope, ordinary, () => page.goBack());
  await openOrder(page, scope, partial, true);
  await expect(page.getByRole('heading', { name: 'Partial delivery', exact: true })).toBeVisible();
  await showPositions(page, [10, 6, 0, 10, 4]);
  await page.screenshot({ path: join(artifacts, 'partial-order-opening.png') });

  const dispatchPath = `${firstPath}/${historyId(scope.organization, 'partial-dispatch', 1)}`;
  const dispatch = {
    action: 'dispatch', pieces: '6', expected_revision: initial.position.revision,
    expected_warehouse_revision: initial.current_warehouse_revision,
  };
  const auditPage = await browser.newPage({ locale: 'en-US' });
  try {
    const read = await login(auditPage, scope, 'auditor');
    expect(await read(orderPath, 200)).toEqual(order);
    expect(await read(`${combinedDirectory}?order_number=${order.order_number}`, 200)).toEqual({
      items: [{ kind: 'partial-delivery', order_number: order.order_number, order }], next_after: null,
    });
    expect(await read(firstPath, 200)).toEqual(initial);
    await read(dispatchPath, 403, 'PUT', dispatch);
    await read(dispatchPath, 404);
    await openOrder(auditPage, scope, partial);
    await showPositions(auditPage, [10, 6, 0, 10, 4]);
    await expect(auditPage.getByRole('button', { name: 'Review dispatch', exact: true })).toHaveCount(0);

    if (process.env.PARTIAL_VERIFY_DISPATCH !== '1') return;

    const firstPost = await request(dispatchPath, 201, 'PUT', dispatch);
    expect(await request(dispatchPath, 200, 'PUT', dispatch)).toEqual(firstPost);
    expect(await read(dispatchPath, 200)).toEqual(firstPost);
    expect(firstPost).toMatchObject({
      position: { held: '0', shipped: '6', backordered: '4', revision: 2 },
      effects: [{ location_id: shipping.bin, physical_delta: '-6', held_delta: '-6' }],
    });
    await binStock(request, shipping, 0, 0);
    await page.getByRole('button', { name: 'Refresh fulfillment evidence', exact: true }).click();
    await showPositions(page, [10, 0, 6, 4, 4]);
    await page.screenshot({ path: join(artifacts, 'partial-order-backorder.png') });

    const transfer = {
      movement_id: historyId(scope.organization, 'partial-receipt', 1),
      sku, revision, quantity: '4', business_reference: order.order_number,
      reason: 'Replenish the shipping warehouse for this partial delivery',
      source_location_id: source.bin, destination_location_id: shipping.bin,
      expected_revision: source.layout, destination_warehouse_id: shipping.id,
      destination_expected_revision: shipping.layout,
    };
    await request(`${warehouses}/${source.id}/stock-transfers`, 201, 'POST', transfer);
    await request(`${warehouses}/${source.id}/stock-transfers`, 200, 'POST', transfer);
    expect(await read(`${warehouses}/${shipping.id}/stock-transfers/${transfer.movement_id}`, 200)).toMatchObject({
      quantity: '4', business_reference: order.order_number,
      destination: { location_id: shipping.bin },
      reconciliation: { destination: { before: quantities(0, 0), after: quantities(4, 0) } },
    });
    await binStock(request, source, 0, 0);
    const backorder = await request<Position>(firstPath, 200);
    expect(backorder.position).toMatchObject({ held: '0', shipped: '6', backordered: '4', revision: 2 });
    const allocated = await request<Pick<Position, 'position'>>(
      `${firstPath}/${historyId(scope.organization, 'partial-reallocate', 1)}`, 201, 'PUT', {
        action: 'allocate', expected_revision: backorder.position.revision,
        expected_warehouse_revision: backorder.current_warehouse_revision,
      },
    );
    expect(allocated.position).toMatchObject({ held: '4', shipped: '6', backordered: '0', revision: 3 });
    const last = await request<Position>(firstPath, 200);
    expect(await request(`${firstPath}/${historyId(scope.organization, 'partial-dispatch', 2)}`, 201, 'PUT', {
      action: 'dispatch', pieces: '4', expected_revision: last.position.revision,
      expected_warehouse_revision: last.current_warehouse_revision,
    })).toMatchObject({
      position: { held: '0', shipped: '10', backordered: '0', revision: 4 },
      effects: [{ location_id: shipping.bin, physical_delta: '-4', held_delta: '-4' }],
    });
    expect(await read(firstPath, 200)).toMatchObject({ position: { held: '0', shipped: '10', backordered: '0' } });
    expect(await read(secondPath, 200)).toMatchObject({ position: { held: '3', shipped: '0', backordered: '0' } });
    await binStock(request, shipping, 0, 0);
    await binStock(request, second, 3, 3);
    await page.getByRole('button', { name: 'Refresh fulfillment evidence', exact: true }).click();
    await showPositions(page, [10, 0, 10, 0, 0]);
    await page.screenshot({ path: join(artifacts, 'partial-order-completed-line.png') });
  } finally {
    await auditPage.close();
  }
});
