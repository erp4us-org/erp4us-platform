import { mkdir } from 'node:fs/promises';
import { join } from 'node:path';
import { expect, test, type Page, type Response } from '@playwright/test';
import { novaMotion } from './support/preview-browser';
import type { Order } from './platform-company-history';
import type { Settlement, SettlementIntent } from './platform-located-history';

type Company = { name: string; organization: string };
type Motor = { id: string; sku: string; name: string; revision: number };
type Partner = { code: string; name: string; roles: readonly string[] };
type Grant = {
  tenant_id: string; organization_id: string; tenant_name?: string; organization_name?: string;
};
const machineRevision = '/v1/manufacturing/boms/MACHINE-A/A';
const motorUsage = '/v1/manufacturing/where-used/MOTOR';

async function requestOwner(page: Page, path: string, headers: Record<string, string>, data?: object) {
  try {
    return await page.request.fetch(path, {
      headers, method: data ? 'POST' : 'GET', data, maxRedirects: 0, timeout: 10_000,
    });
  } catch {
    throw new Error(`Workspace owner request failed: ${path}`);
  }
}

export async function verifyCompanySelector(
  page: Page, bearer: string, tenant: string, organizations: string[],
) {
  const response = await requestOwner(page, '/v1/session', { authorization: bearer });
  let grants: Grant[];
  try {
    expect(response.status(), 'GET /v1/session').toBe(200);
    ({ grants } = await response.json());
  } finally {
    await response.dispose();
  }
  const scopeKey = (grant: Grant) => `${grant.tenant_id}/${grant.organization_id}`;
  expect(grants.map(scopeKey).sort(), 'exact verified fixture scopes')
    .toEqual(organizations.map(organization => `${tenant}/${organization}`).sort());

  const selector = page.getByLabel('Company and organization');
  // Both pinned shells use the index in verified grant order as the option value.
  const values = grants.map((_, index) => String(index));
  const options = selector.locator('option');
  expect(await options.evaluateAll(rows => rows.map(row => (row as HTMLOptionElement).value)),
    'one option per verified grant, in session order').toEqual(values);

  if (await options.first().getAttribute('data-tenant')) {
    // The current source shell exposes the exact verified scope on each option.
    for (const [index, grant] of grants.entries()) {
      const option = options.nth(index);
      await expect(option).toHaveAttribute('data-tenant', grant.tenant_id);
      await expect(option).toHaveAttribute('data-organization', grant.organization_id);
      const names = [grant.tenant_name?.trim(), grant.organization_name?.trim()].filter(Boolean);
      const current = names.join(' / ') || `Scope name unavailable (${index + 1})`;
      const previous = names.length === 2 ? current : [...names, `Scope ${index + 1}`].join(' · ');
      await expect.poll(async () => [current, previous].includes((await option.innerText()).trim()),
        `option ${index + 1} shows a verified name or neutral label`).toBe(true);
    }
    return new Map(grants.map((grant, index) => [grant.organization_id, values[index]]));
  }

  // The frozen catalog rehearsal still uses the previous shell labels.
  const labels = grants.map(grant => {
    const company = grant.tenant_name?.trim();
    const organization = grant.organization_name?.trim();
    const tenantId = grant.tenant_id.slice(0, 8);
    const organizationId = grant.organization_id.slice(0, 8);
    if (company || organization) return `${company || tenantId} / ${organization || organizationId}`;
    // The pinned UI has an existing display label for this exact legacy scope.
    if (grant.tenant_id === novaMotion['x-erp4us-tenant'] &&
        grant.organization_id === novaMotion['x-erp4us-organization']) return 'NovaMotion';
    return `${tenantId} / ${organizationId}`;
  });
  await expect(options).toHaveText(labels);
  return new Map(grants.map((grant, index) => [grant.organization_id, values[index]]));
}

export async function openSourceSearch(page: Page) {
  // The merged overview UI moved the same goal into a dialog. Older source
  // profiles still use the inline input.
  const trigger = page.locator('erp-workspace-goal .search-trigger:visible, .search-home-input:visible').first();
  const inline = page.getByRole('banner').getByRole('textbox');
  const dialog = page.locator('dialog.search-center');
  const goal = dialog.getByRole('combobox', { name: 'What do you want to do?' });
  if (await goal.isVisible()) return goal;
  await expect(trigger.or(inline).first()).toBeVisible();
  if (await trigger.isVisible()) {
    await trigger.click();
    await expect(goal).toBeVisible();
    return goal;
  }
  return inline;
}

export async function openExtendedArticles(page: Page, searchPreview = true) {
  const search = await openSourceSearch(page);
  const leavePage = page.locator('dialog.search-center').getByRole('button', { name: 'Search everywhere instead' });
  if (await leavePage.isVisible()) await leavePage.click();
  await search.fill('motor');
  await search.press('Enter');
  // The loopback profile enables the literal result preview.
  if (searchPreview) {
    await page.getByRole('link', { name: 'Show all results', exact: true }).click();
  }
  const main = page.getByRole('main');
  await expect(main.getByRole('heading', { name: 'Extended Search', exact: true })).toBeVisible();
  const articles = main.getByRole('link', { name: 'Articles', exact: true });
  await articles.click();
  await expect(articles).toHaveAttribute('aria-current', 'page');
  return main.getByRole('region', { name: 'Articles', exact: true });
}

export async function verifyBomRoleDenial(page: Page, bearer: string, tenant: string, organization: string) {
  await test.step('The Article reader can see MOTOR but cannot read Manufacturing evidence', async () => {
    const select = page.getByLabel('Company and organization');
    const scope = select.locator(`option[data-tenant="${tenant}"][data-organization="${organization}"]`);
    await expect(scope).toHaveCount(1);
    await select.selectOption({ value: (await scope.getAttribute('value'))! });
    const articles = await openExtendedArticles(page);
    await articles.getByRole('link', { name: 'MOTOR', exact: true }).click();
    const main = page.getByRole('main');
    await expect(main.getByRole('heading', { name: 'Servo motor', exact: true })).toBeVisible();
    await expect(main.getByRole('link', { name: 'Where used', exact: true })).toHaveCount(0);
    for (const path of [machineRevision, motorUsage]) {
      const response = await requestOwner(page, path, {
        authorization: bearer, 'x-erp4us-tenant': tenant, 'x-erp4us-organization': organization,
      });
      expect(response.status(), `Article-only role GET ${path}`).toBe(403);
      await response.dispose();
    }
  });
}

export async function allocateInSourceWorkspace(page: Page, fixture: {
  bearer: string; tenant: string; organization: string; organizations: string[]; artifacts: string;
  order: Order; number: string; warehouseCode: string; command: object;
}) {
  const { bearer, tenant, organization, organizations, artifacts, order, number, warehouseCode, command } = fixture;
  await openWarehouseAllocation(page, bearer, tenant, organization, organizations, order, number);
  await page.getByLabel('Choose an active warehouse').selectOption({ label: `${warehouseCode} · ${warehouseCode}` });
  await page.getByRole('button', { name: 'Review warehouse allocation' }).click();
  await expect(page.getByRole('region', { name: 'Review warehouse allocation' })).toBeVisible();
  await mkdir(artifacts, { recursive: true });
  await page.screenshot({ path: join(artifacts, '05-allocation-review.png') });

  const path = `/v1/inventory/order-admissions/${order.id}/${order.line.id}`;
  const [submitted] = await Promise.all([
    page.waitForResponse(response => response.url() === new URL(path, page.url()).href &&
      response.request().method() === 'PUT'),
    page.getByRole('button', { name: 'Submit reviewed allocation' }).click(),
  ]);
  expect(submitted.status(), `PUT ${path}`).toBe(201);
  expect(submitted.request().postDataJSON()).toEqual(command);
  expect(await submitted.request().headerValue('x-erp4us-tenant')).toBe(tenant);
  expect(await submitted.request().headerValue('x-erp4us-organization')).toBe(organization);
  const commitment = page.getByRole('region', { name: 'Original warehouse commitment' });
  await expect(commitment).toBeVisible();
  await expect(commitment.getByRole('listitem')).toHaveText(['A · Picking bin A: 2 EA', 'B · Picking bin B: 2 EA']);
  await page.screenshot({ path: join(artifacts, '06-allocation-commitment.png') });
  return submitted.json() as Promise<unknown>;
}

async function openWarehouseAllocation(
  page: Page, bearer: string, tenant: string, organization: string, organizations: string[], order: Order,
  number: string,
) {
  const values = await verifyCompanySelector(page, bearer, tenant, organizations);
  await page.getByLabel('Company and organization').selectOption({ value: values.get(organization)! });
  await page.getByRole('link', { name: 'Sales orders', exact: true }).click();
  await page.getByRole('link', { name: number, exact: true }).click();
  await page.getByRole('link', { name: 'Allocate confirmed line in a warehouse' }).click();
  await expect(page).toHaveURL(
    `/sales/orders/${order.id}/warehouse-allocation/${order.line.id}?tenant=${tenant}&organization=${organization}`,
  );
}

export async function settleInSourceWorkspace(page: Page, fixture: {
  bearer: string; tenant: string; organization: string; organizations: string[]; artifacts: string;
  order: Order; number: string; intent: SettlementIntent;
}): Promise<Settlement> {
  const { bearer, tenant, organization, organizations, artifacts, order, number, intent } = fixture;
  await openWarehouseAllocation(page, bearer, tenant, organization, organizations, order, number);
  const region = page.getByRole('region', { name: 'Settle the warehouse commitment' });
  await region.getByLabel('Settlement reason').fill(intent.reason);
  await region.getByRole('button', { name: 'Review consumption' }).click();
  await expect(region.getByRole('heading', { name: 'Review consumption' })).toBeVisible();
  const quantity = intent.commitments.reduce((sum, hold) => sum + Number(hold.quantity), 0);
  for (const text of [`Physical stock change -${quantity} EA`, `Held stock change -${quantity} EA`, 'Free stock change 0 EA']) {
    await expect(region).toContainText(text, { useInnerText: true });
  }
  await page.screenshot({ path: join(artifacts, '07-settlement-review.png') });

  const endpoint = new URL(`/v1/inventory/order-admissions/${order.id}/${order.line.id}/settlement`, page.url()).href;
  let submissions = 0;
  let loseReadback = true;
  let committed: Settlement | undefined;
  let replayed: Settlement | undefined;
  // Lose the response after the real Inventory commit, then exercise the UI's
  // exact replay. The owner responses and persisted result are never mocked.
  await page.route(endpoint, async route => {
    const request = route.request();
    if (request.method() === 'PUT') {
      expect(await request.headerValue('x-erp4us-tenant')).toBe(tenant);
      expect(await request.headerValue('x-erp4us-organization')).toBe(organization);
      expect(request.postDataJSON()).toEqual(intent);
      const owner = await route.fetch({ maxRedirects: 0 });
      try {
        submissions++;
        expect(owner.status(), `Inventory settlement attempt ${submissions}`).toBe(submissions === 1 ? 201 : 200);
        if (submissions === 1) {
          committed = await owner.json();
          return await route.abort('connectionreset');
        }
        replayed = await owner.json();
        return await route.fulfill({ response: owner });
      } finally {
        await owner.dispose();
      }
    }
    if (submissions === 1 && loseReadback) {
      loseReadback = false;
      return route.abort('connectionreset');
    }
    return route.continue();
  });
  await region.getByRole('button', { name: 'Submit reviewed settlement' }).click();
  await expect(region).toContainText('still unconfirmed');
  await region.getByRole('button', { name: 'Replay exact decision' }).click();
  await expect(region.getByRole('heading', { name: 'Consumed', exact: true })).toBeVisible();
  expect(submissions).toBe(2);
  expect(replayed).toEqual(committed);
  await page.unroute(endpoint);
  await page.getByRole('link', { name: 'Saved customer order', exact: true }).click();
  const [readback] = await Promise.all([
    page.waitForResponse(response => response.url() === endpoint && response.request().method() === 'GET'),
    page.getByRole('link', { name: 'Allocate confirmed line in a warehouse' }).click(),
  ]);
  expect(readback.status()).toBe(200);
  expect((await readback.json()).settlement).toEqual(committed);
  await expect(region).toContainText('Recorded stock changes');
  await expect(region).toContainText(intent.reason);
  await expect(region.getByRole('button')).toHaveCount(0);
  await page.screenshot({ path: join(artifacts, '08-settlement-readback.png') });
  if (!committed) throw new Error('Inventory did not return a committed settlement');
  return committed;
}

function observeOwner(page: Page, method: string, path: string,
                      matches?: (url: URL, response: Response) => boolean) {
  return page.waitForResponse(response => {
    const url = new URL(response.url());
    return url.origin === new URL(page.url()).origin && url.pathname === path
      && response.request().method() === method && (!matches || matches(url, response));
  }, { timeout: 15_000 });
}

export async function verifyClassicMotorBom(page: Page, tenant: string, organization: string,
                                            artifacts: string, searchPreview = true) {
  const main = page.getByRole('main');
  await mkdir(artifacts, { recursive: true });

  await test.step('Search motor in verified NovaMotion, then follow the released design and its usage', async () => {
    const articles = await openExtendedArticles(page, searchPreview);
    await articles.getByLabel('Lifecycle', { exact: true }).selectOption('active');
    const [filtered] = await Promise.all([
      observeOwner(page, 'POST', '/v1/articles:catalog'),
      articles.getByRole('button', { name: 'Apply filters', exact: true }).click(),
    ]);
    expect(filtered.status(), 'Master Data filtered catalog').toBe(200);
    expect(filtered.request().postDataJSON()).toMatchObject({ query: 'motor', filters: { lifecycle: ['active'] } });
    expect(await filtered.request().headerValue('x-erp4us-tenant')).toBe(tenant);
    expect(await filtered.request().headerValue('x-erp4us-organization')).toBe(organization);
    await expect(articles.getByRole('button', { name: /Remove filter:.*Active/ })).toBeVisible();
    const result = articles.getByRole('link', { name: 'MOTOR', exact: true });
    await expect(result).toBeVisible();
    await page.screenshot({ path: join(artifacts, '10-extended-motor-search.png') });
    await result.click();
    await expect(main.getByRole('heading', { name: 'Servo motor', exact: true })).toBeVisible();
    await main.getByRole('link', { name: 'Where used', exact: true }).click();
    const uses = main.getByRole('region', { name: 'Where used · MOTOR', exact: true });
    await uses.getByRole('link', { name: 'MACHINE-A/A · Machine A', exact: true }).click();
    await expect(main.getByRole('heading', { name: 'BOM revision · MACHINE-A/A', exact: true })).toBeVisible();
    await expect(main.getByText('Released revisions are immutable.')).toBeVisible();
    await main.getByRole('link', { name: 'Gross structure', exact: true }).click();
    await main.getByLabel('Pieces', { exact: true }).fill('10');
    const [gross] = await Promise.all([
      observeOwner(page, 'GET', '/v1/manufacturing/explosions', url => url.searchParams.get('quantity') === '10'),
      main.getByRole('button', { name: 'Calculate gross requirements', exact: true }).click(),
    ]);
    expect(gross.status(), 'Manufacturing gross explosion').toBe(200);
    expect(await gross.request().headerValue('x-erp4us-tenant')).toBe(tenant);
    expect(await gross.request().headerValue('x-erp4us-organization')).toBe(organization);
    const { basis, quantity, root, materials } = await gross.json();
    expect({ basis, quantity, root }).toMatchObject({ basis: 'gross', quantity: '10', root: { identifier: 'MACHINE-A/A' } });
    expect(Object.fromEntries(materials.map((row: { sku: string; quantity: string; unit: string }) =>
      [row.sku, `${row.quantity} ${row.unit}`]))).toEqual({ MOTOR: '20 EA', 'SCREW-M8': '360 EA' });
    const heading = main.getByRole('heading', { name: /Gross material.*MACHINE-A\/A × 10/ });
    const totals = main.locator('erp-section').filter({ has: heading });
    await expect(totals.getByText('20 EA', { exact: true })).toBeVisible();
    await expect(totals.getByText('360 EA', { exact: true })).toBeVisible();
    await page.screenshot({ path: join(artifacts, '11-machine-a-gross.png') });
    const drive = main.locator('summary').filter({ hasText: 'DRIVE/A · Drive module' });
    await drive.click();
    await drive.locator('..').getByRole('button', { name: 'Inspect SCREW-M8', exact: true }).click();
    await main.getByRole('region', { name: 'M8 screw', exact: true })
      .getByRole('link', { name: 'Where used · SCREW-M8', exact: true }).click();
    const screws = main.getByRole('region', { name: 'Where used · SCREW-M8', exact: true });
    await main.getByLabel('Usage view', { exact: true }).selectOption('top-level');
    await main.getByRole('button', { name: 'Find usage', exact: true }).click();
    for (const [machine, pieces, paths] of [['A', 36, 3], ['B', 24, 2]]) {
      const link = screws.getByRole('link', { name: `MACHINE-${machine}/A · Machine ${machine}`, exact: true });
      await expect(link.locator('..')).toContainText(`${pieces} EA per top-level piece · Paths: ${paths}`);
    }
    await page.screenshot({ path: join(artifacts, '12-screw-where-used.png') });
  });
}

export async function verifySourceWorkspace(page: Page, fixture: {
  bearer: string; tenant: string; company: Company; neighbor: Company;
  organizations: string[]; legacyOrganization: string; motors: Motor[]; rich: boolean;
  partners: Partner[]; artifacts: string;
  quotationOrder: { order: Order; number: string };
  combinedSalesDirectory: boolean;
}) {
  const { bearer, tenant, company, neighbor, organizations, legacyOrganization,
    motors, rich, partners, artifacts, quotationOrder, combinedSalesDirectory } = fixture;
  const scope = page.getByLabel('Company and organization');
  const values = await verifyCompanySelector(page, bearer, tenant, organizations);
  const selectCompany = (org: Company) => scope.selectOption({ value: values.get(org.organization)! });
  const headers = {
    authorization: bearer,
    'x-erp4us-tenant': tenant,
    'x-erp4us-organization': company.organization,
  };
  const owner = (path: string, access = headers, data?: object) => requestOwner(page, path, access, data);
  const observe = (method: string, path: string, matches?: (url: URL, response: Response) => boolean) =>
    observeOwner(page, method, path, matches);
  const main = page.getByRole('main');

  await scope.selectOption({ value: values.get(legacyOrganization)! });
  console.log(`Verified legacy NovaMotion scope ${tenant}/${legacyOrganization}: ${
    (await scope.locator('option:checked').innerText()).trim()}`);
  await verifyClassicMotorBom(page, tenant, legacyOrganization, artifacts);

  await test.step('The legacy BOM is absent in the neighboring granted company', async () => {
    await selectCompany(company);
    await expect(main.getByText(/Select the company and organization from the link/)).toBeVisible();
    await expect(main.getByRole('region', { name: 'Where used · SCREW-M8', exact: true })).toHaveCount(0);
    const foreignRevision = await owner(machineRevision);
    expect(foreignRevision.status(), 'different granted company BOM revision').toBe(404);
    await foreignRevision.dispose();
    const foreignUsage = await owner(motorUsage);
    expect(foreignUsage.status(), 'different granted company where-used').toBe(200);
    expect(await foreignUsage.json()).toMatchObject({ items: [], complete: true, next_after: null });
    await foreignUsage.dispose();
  });

  await test.step('Select the verified Automation company', async () => {
    await selectCompany(company);
    console.log(`Verified Automation scope ${tenant}/${company.organization}: ${
      (await scope.locator('option:checked').innerText()).trim()}`);
    await page.screenshot({ path: join(artifacts, '01-company-scope.png') });
  });

  const motor = await test.step('Search all motor pages from the Workspace and open the final match', async () => {
    const started = performance.now();
    if (rich) expect(motors.length).toBeGreaterThan(128);
    else expect(motors).toHaveLength(2);
    const articles = await openExtendedArticles(page);
    const observeSearch = () => observe('POST', '/v1/articles:search-page', (_url, response) => {
      const body = response.request().postDataJSON();
      return body.query === 'motor' && body.sort === 'name';
    });
    const first = observeSearch();
    await articles.getByLabel('Sort by', { exact: true }).selectOption('name');

    const table = articles.getByRole('table', { name: 'Articles', exact: true });
    const next = articles.getByRole('button', { name: 'Next page', exact: true });
    let read = first;
    let after: { sku: string; name: string } | null = null;
    const pageSize = 20;
    for (let offset = 0; offset < motors.length; offset += pageSize) {
      const expected = motors.slice(offset, offset + pageSize);
      const response = await read;
      expect(response.status(), 'POST /v1/articles:search-page').toBe(200);
      expect(response.request().postDataJSON()).toMatchObject({ query: 'motor', after });
      expect(await response.request().headerValue('x-erp4us-organization')).toBe(company.organization);
      expect(await response.request().headerValue('x-erp4us-tenant')).toBe(tenant);
      const body = await response.json();
      expect(body.truncated).toBe(false);
      expect(body.items.map(({ sku }: Motor) => sku)).toEqual(expected.map(row => row.sku));
      await expect(table.getByRole('link')).toHaveText(expected.map(row => row.sku));
      after = body.next_after;
      if (offset + pageSize < motors.length) {
        expect(after).toMatchObject({ sku: expected.at(-1)!.sku, name: expected.at(-1)!.name });
        read = observeSearch();
        await next.click();
      }
    }
    expect(after).toBeNull();
    await expect(next).toBeDisabled();
    console.log(`Workspace motor search: ${motors.length} matches, ${Math.ceil(motors.length / pageSize)} pages, ${
      Math.round(performance.now() - started)} ms`);
    const target = motors.at(-1)!;
    await page.screenshot({ path: join(artifacts, '02-motor-final-page.png') });
    await table.getByRole('link', { name: target.sku, exact: true }).click();
    await expect(main.getByRole('heading', { name: target.name, exact: true })).toBeVisible();
    return target;
  });

  await test.step('Rename the selected Article, read it back, and deny foreign scope', async () => {
    const path = `/v1/articles/${motor.id}`;
    const revisedName = `${motor.name} (development edit)`;
    await main.getByRole('button', { name: 'Edit name' }).click();
    await main.getByLabel('Name', { exact: true }).fill(revisedName);
    const [rename, readback] = await Promise.all([
      observe('POST', `${path}/rename`),
      observe('GET', path),
      main.getByRole('button', { name: 'Save product' }).click(),
    ]);
    expect(rename.status(), `POST ${path}/rename`).toBe(200);
    expect(readback.status(), `GET ${path}`).toBe(200);
    const saved = await readback.json();
    expect(saved).toMatchObject({
      id: motor.id, sku: motor.sku, name: revisedName, revision: motor.revision + 1,
      tenant_id: tenant, organization_id: company.organization,
    });
    await expect(main.getByText('Article name saved and read back.')).toBeVisible();
    await expect(main.getByRole('heading', { name: revisedName, exact: true })).toBeVisible();
    await page.screenshot({ path: join(artifacts, '03-article-edit-readback.png') });

    await selectCompany(neighbor);
    await expect(main.getByText(/Select the company and organization from the link/)).toBeVisible();
    await expect(main.getByRole('heading', { name: revisedName, exact: true })).toHaveCount(0);
    await expect(main.getByRole('button', { name: 'Edit name' })).toHaveCount(0);
    const wrongTenant = { ...headers, 'x-erp4us-tenant': 'a260610d-ebcf-4bb7-b871-9d221ace30a8' };
    expect((await owner(path, wrongTenant)).status(), 'foreign tenant read').toBe(403);
    expect((await owner(`${path}/rename`, wrongTenant, {
      name: 'Foreign tenant edit', expectedRevision: saved.revision,
    })).status(), 'foreign tenant rename').toBe(403);
    expect((await owner(path, {
      ...headers, 'x-erp4us-organization': neighbor.organization,
    })).status(), 'different granted company read').toBe(404);
    const retained = await owner(path);
    expect(retained.status()).toBe(200);
    expect(await retained.json()).toEqual(saved);
    await selectCompany(company);
  });

  await test.step('Find a customer and supplier from the same company by code', async () => {
    for (const role of ['customer', 'supplier']) {
      const target = partners.filter(partner => partner.roles.includes(role)).at(-1)!;
      await page.getByRole('link', { name: 'Master data', exact: true }).click();
      await page.getByRole('link', { name: 'Business partners', exact: true }).click();
      if (await page.locator('erp-workspace-goal .search-trigger:visible').count()) {
        const search = await openSourceSearch(page);
        await search.fill(`Find ${role} ${target.code}`);
        await search.press('Enter');
      } else {
        await main.getByLabel('Role', { exact: true }).selectOption(role);
        await main.getByLabel('Partner code or name').fill(target.code);
        await main.getByRole('button', { name: 'Search partners' }).click();
      }
      const link = main.getByRole('table').getByRole('link', { name: target.code, exact: true });
      await expect(link).toBeVisible();
      await link.click();
      await expect(main.getByRole('heading', { name: target.name, exact: true })).toBeVisible();
      await page.screenshot({ path: join(artifacts, `04-${role}.png`) });
    }
  });

  await test.step('Find the converted order by its Sales number only in the owning company', async () => {
    const { order, number } = quotationOrder;
    const directory = combinedSalesDirectory ? '/v1/sales/order-directory/combined' : '/v1/sales/order-directory';
    await page.getByRole('link', { name: 'Sales orders', exact: true }).click();
    const search = async (org: Company) => {
      await main.getByLabel('Search orders by').selectOption('order_number');
      await main.getByLabel('Exact reference').fill(number);
      const [response] = await Promise.all([
        observe('GET', directory, url => url.searchParams.get('order_number') === number),
        main.getByRole('button', { name: 'Find orders', exact: true }).click(),
      ]);
      expect(response.status()).toBe(200);
      expect(await response.request().headerValue('x-erp4us-tenant')).toBe(tenant);
      expect(await response.request().headerValue('x-erp4us-organization')).toBe(org.organization);
      expect(await response.request().headerValue('authorization') === bearer).toBe(true);
      return response.json();
    };
    const row = { order_number: number, order };
    expect(await search(company)).toEqual({
      items: [combinedSalesDirectory ? { kind: 'legacy', ...row } : row], next_after: null,
    });
    const link = main.getByRole('link', { name: number, exact: true });
    const bookmark = `/sales/orders/${order.id}?tenant=${tenant}&organization=${company.organization}`;
    await expect(link).toHaveAttribute('href', combinedSalesDirectory ? `${bookmark}&kind=legacy` : bookmark);
    await page.screenshot({ path: join(artifacts, '09-converted-sales-order.png') });

    await selectCompany(neighbor);
    // Wait for the scoped form reset before entering the same exact number.
    await expect(main.getByLabel('Exact reference')).toHaveValue('');
    expect(await search(neighbor)).toEqual({ items: [], next_after: null });
    await expect(main.getByText('No orders match this reference in the selected organization.')).toBeVisible();
    await expect(link).toHaveCount(0);
  });
}
