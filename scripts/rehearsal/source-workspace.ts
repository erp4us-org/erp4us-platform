import { mkdir } from 'node:fs/promises';
import { join } from 'node:path';
import { expect, test, type Page } from '@playwright/test';

type Company = { name: string; organization: string };
type Motor = { id: string; sku: string; name: string; revision: number };
type Partner = { code: string; name: string; roles: readonly string[] };

export async function verifySourceWorkspace(page: Page, fixture: {
  bearer: string; tenant: string; company: Company; neighbor: Company;
  motors: Motor[]; partners: Partner[]; artifacts: string;
}) {
  const { bearer, tenant, company, neighbor, motors, partners, artifacts } = fixture;
  const scope = page.getByLabel('Company and organization');
  const fallbackLabel = (org: Company) => `${tenant.slice(0, 8)} / ${org.organization.slice(0, 8)}`;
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
    const response = await owner('/v1/session');
    expect(response.status(), 'GET /v1/session').toBe(200);
    const { grants } = await response.json() as { grants: {
      tenant_id: string; organization_id: string; organization_name?: string; tenant_name?: string;
    }[] };
    const grant = grants.find(row => row.tenant_id === tenant && row.organization_id === company.organization);
    expect(grant, 'signed-in Automation grant').toBeDefined();
    expect(grant?.organization_name, 'pinned Backend returns scope IDs without company names').toBeUndefined();
    expect(grant?.tenant_name).toBeUndefined();
    for (const org of [company, neighbor]) {
      console.log(`Verified company scope: ${org.name} = ${fallbackLabel(org)}`);
    }
    console.log('GET /v1/session: 200, no grant display names; using the Workspace scope labels.');
    await scope.selectOption({ label: fallbackLabel(company) });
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

    await scope.selectOption({ label: fallbackLabel(neighbor) });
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
    await scope.selectOption({ label: fallbackLabel(company) });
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
