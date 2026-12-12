import { mkdir } from 'node:fs/promises';
import { join } from 'node:path';
import { expect, test, type Page } from '@playwright/test';
import { novaMotion } from './support/preview-browser';
import type { Order } from './platform-company-history';

type Company = { name: string; organization: string };
type Motor = { id: string; sku: string; name: string; revision: number };
type Partner = { code: string; name: string; roles: readonly string[] };
type Grant = {
  tenant_id: string; organization_id: string; tenant_name?: string; organization_name?: string;
};

export async function verifyCompanySelector(
  page: Page, bearer: string, tenant: string, organizations: string[],
) {
  const response = await page.request.get('/v1/session', {
    headers: { authorization: bearer }, maxRedirects: 0, timeout: 10_000,
  });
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

export async function allocateInSourceWorkspace(page: Page, fixture: {
  bearer: string; tenant: string; organization: string; organizations: string[]; artifacts: string;
  order: Order; warehouseCode: string; command: object;
}) {
  const { bearer, tenant, organization, organizations, artifacts, order, warehouseCode, command } = fixture;
  const values = await verifyCompanySelector(page, bearer, tenant, organizations);
  const scope = page.getByLabel('Company and organization');
  await scope.selectOption({ value: values.get(organization)! });
  await page.getByRole('link', { name: 'Sales orders', exact: true }).click();
  await page.getByRole('link', { name: order.id, exact: true }).click();
  await page.getByRole('link', { name: 'Allocate confirmed line in a warehouse' }).click();
  const bookmark = `/sales/orders/${order.id}/warehouse-allocation/${order.line.id}?tenant=${tenant}&organization=${organization}`;
  await expect(page).toHaveURL(bookmark);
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

export async function verifySourceWorkspace(page: Page, fixture: {
  bearer: string; tenant: string; company: Company; neighbor: Company;
  organizations: string[]; motors: Motor[]; partners: Partner[]; artifacts: string;
}) {
  const { bearer, tenant, company, neighbor, organizations, motors, partners, artifacts } = fixture;
  const scope = page.getByLabel('Company and organization');
  const values = await verifyCompanySelector(page, bearer, tenant, organizations);
  const selectCompany = (org: Company) => scope.selectOption({ value: values.get(org.organization)! });
  const headers = {
    authorization: bearer,
    'x-erp4us-tenant': tenant,
    'x-erp4us-organization': company.organization,
  };
  async function owner(path: string, access = headers, data?: object) {
    try {
      return await page.request.fetch(path, {
        headers: access, method: data ? 'POST' : 'GET', data, maxRedirects: 0, timeout: 10_000,
      });
    } catch {
      throw new Error(`Workspace owner request failed: ${path}`);
    }
  }
  const observe = (method: string, path: string) => page.waitForResponse(response => {
    const url = new URL(response.url());
    return url.origin === 'http://127.0.0.1:4200' && url.pathname === path
      && response.request().method() === method;
  });
  const main = page.getByRole('main');
  await mkdir(artifacts, { recursive: true });

  await test.step('Select the verified Automation company', async () => {
    await selectCompany(company);
    console.log(`Verified Automation scope ${tenant}/${company.organization}: ${
      (await scope.locator('option:checked').innerText()).trim()}`);
    await page.screenshot({ path: join(artifacts, '01-company-scope.png') });
  });

  const motor = await test.step('Search all motor pages from the Workspace and open the final match', async () => {
    const started = performance.now();
    expect(motors.length).toBeGreaterThan(128);
    await page.getByRole('link', { name: 'Open products', exact: true }).click();
    const search = page.getByRole('banner').getByRole('textbox');
    await search.fill('motor');
    const first = observe('POST', '/v1/articles:search-page');
    await search.press('Enter');
    await expect(main.getByLabel('Search by SKU or name')).toHaveValue('motor');

    const table = main.getByRole('table', { name: 'Article catalog' });
    const next = main.getByRole('button', { name: 'Next page' });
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
        read = observe('POST', '/v1/articles:search-page');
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
      await main.getByLabel('Role', { exact: true }).selectOption(role);
      await main.getByLabel('Partner code or name').fill(target.code);
      await main.getByRole('button', { name: 'Search partners' }).click();
      const link = main.getByRole('table').getByRole('link', { name: target.code, exact: true });
      await expect(link).toBeVisible();
      await link.click();
      await expect(main.getByRole('heading', { name: target.name, exact: true })).toBeVisible();
      await page.screenshot({ path: join(artifacts, `04-${role}.png`) });
    }
  });
}
