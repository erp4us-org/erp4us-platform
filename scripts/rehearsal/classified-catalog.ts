import { expect, test, type Page } from '@playwright/test';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { fillKeycloakLogin, novaMotion } from './support/preview-browser';

const origin = 'http://127.0.0.1:4200';
const issuer = 'https://127.0.0.1:9443/realms/erp4us-preview';
const wrongOrganization = '2886c61e-85d8-4688-813a-b59c6641f9f8';
const wrongTenant = 'a260610d-ebcf-4bb7-b871-9d221ace30a8';
const fixture = process.env.ERP4US_CLASSIFIED_CATALOG_RECEIPT;
const identity = process.env.ERP4US_IDENTITY_DIR;

test.use({
  ignoreHTTPSErrors: true,
  trace: 'off',
  screenshot: 'off',
  video: 'off',
});

async function login(
  page: Page,
  directory: string,
  user: 'production' | 'auditor',
) {
  const credentials: Record<typeof user, string> = JSON.parse(
    readFileSync(join(directory, 'credentials.json'), 'utf8'),
  );
  try {
    await page.goto('/local-access');
    const [response] = await Promise.all([
      page.waitForResponse(`${origin}/v1/session`),
      fillKeycloakLogin(page, issuer, user, credentials[user]),
    ]);
    expect(response.status()).toBe(200);
    await expect(page.getByLabel('Company and organization')).toBeVisible();
    const { authorization } = await response.request().allHeaders();
    if (!authorization?.startsWith('Bearer '))
      throw new Error('Missing access token');
    return authorization;
  } catch {
    throw new Error(`Disposable Keycloak session failed for ${user}`);
  }
}

async function ownerRead(
  page: Page,
  authorization: string,
  path: string,
  scope = novaMotion,
) {
  return page.evaluate(
    async ({ authorization, path, scope }) => {
      const response = await fetch(path, {
        headers: { authorization, ...scope },
        redirect: 'error',
        signal: AbortSignal.timeout(5000),
      });
      return {
        status: response.status,
        body: response.ok ? await response.json() : null,
      };
    },
    { authorization, path, scope },
  );
}

interface SeedReceipt {
  class_id: string;
  revision: number;
  thread_id: string;
  material_id: string;
  articles: {
    id: string;
    sku: string;
    name: string;
    revision: number;
    assignment_revision: number;
  }[];
}

test('real OIDC: combined exact filters in the scoped NovaMotion Article catalog', async ({
  browser,
  page,
}) => {
  test.setTimeout(90_000);
  if (!fixture || !identity)
    throw new Error('Run classified_catalog.py for the seeded Preview fixture');
  const seed: SeedReceipt = JSON.parse(readFileSync(fixture, 'utf8'));
  const [screw, brass, unknown] = seed.articles;
  const published = `/v1/classification/classes/${seed.class_id}/revisions/${seed.revision}`;
  const catalog = `${published}/articles`;
  const byThread = `${catalog}?attribute_id=${seed.thread_id}&type=text&value=M8&limit=5`;
  const byMaterial = `${catalog}?attribute_id=${seed.material_id}&type=enum&value=Stainless+steel&limit=5`;
  const ordered = (...items: SeedReceipt['articles']) =>
    items.sort((a, b) => a.id.localeCompare(b.id));
  const authorization = await login(page, identity, 'production');
  await page
    .getByLabel('Company and organization')
    .selectOption({ label: 'NovaMotion' });

  await test.step('Open the published class and render typed definitions from Master Data', async () => {
    const goal = page.getByLabel('What do you want to do?');
    await goal.fill('Browse Article classes');
    await goal.press('Enter');
    const link = page.getByRole('link', { name: /NovaMotion machine screw/ });
    await link.click();
    await expect(page).toHaveURL(
      (url) =>
        url.pathname ===
          `/products/classifications/${seed.class_id}/revisions/${seed.revision}` &&
        url.searchParams.get('tenant') === novaMotion['x-erp4us-tenant'] &&
        url.searchParams.get('organization') ===
          novaMotion['x-erp4us-organization'],
    );
    await expect(
      page.getByRole('heading', {
        name: /NovaMotion machine screw · Revision 1/,
      }),
    ).toBeVisible();
    const thread = page.getByRole('row', { name: /NovaMotion thread/ });
    await expect(thread).toContainText(seed.thread_id);
    await expect(thread).toContainText(/Optional.*Text/);
    const material = page.getByRole('row', {
      name: /NovaMotion screw material/,
    });
    await expect(material).toContainText(seed.material_id);
    await expect(material).toContainText(
      /Required.*Enumeration.*Stainless steel.*Brass/,
    );
  });

  await test.step('Read exact M8 matches and distinguish the unrecorded thread', async () => {
    expect(await ownerRead(page, authorization, catalog)).toEqual({
      status: 200,
      body: { items: ordered(screw, brass, unknown) },
    });
    expect(await ownerRead(page, authorization, byThread)).toEqual({
      status: 200,
      body: { items: ordered(screw, brass) },
    });
    expect(
      await ownerRead(
        page,
        authorization,
        byThread.replace('value=M8', 'value=m8'),
      ),
    ).toEqual({
      status: 200,
      body: { items: [] },
    });
    expect(await ownerRead(page, authorization, byMaterial)).toEqual({
      status: 200,
      body: { items: ordered(screw, unknown) },
    });
    expect(
      await ownerRead(
        page,
        authorization,
        `/v1/articles/${unknown.id}/classification/revisions/1`,
      ),
    ).toEqual({
      status: 200,
      body: {
        class_id: seed.class_id,
        class_revision: seed.revision,
        values: [
          {
            attribute_id: seed.material_id,
            nominal: { type: 'enum', value: 'Stainless steel' },
          },
        ],
      },
    });
  });

  const combined =
    await test.step('Verify an exact mismatch, then find and open only the scoped stainless M8 screw', async () => {
      const region = page.getByRole('region', {
        name: 'Find Articles by classification',
      });
      const thread = region.getByRole('group', { name: 'Filter 1' });
      await thread
        .getByLabel('Attribute filter')
        .selectOption({ label: 'NovaMotion thread' });
      const threadValue = thread.getByLabel('Exact value');
      await threadValue.fill(' m8 ');
      await region.getByRole('button', { name: 'Add filter' }).click();
      const material = region.getByRole('group', { name: 'Filter 2' });
      await material
        .getByLabel('Attribute filter')
        .selectOption({ label: 'NovaMotion screw material' });
      await material.getByLabel('Exact value').selectOption('Stainless steel');

      const find = region.getByRole('button', {
        name: 'Find Articles',
        exact: true,
      });
      const submit = async (value: string) => {
        const [response] = await Promise.all([
          page.waitForResponse(
            (response) =>
              response.request().method() === 'GET' &&
              new URL(response.url()).pathname === catalog,
          ),
          find.click(),
        ]);
        expect(response.status()).toBe(200);
        for (const [header, expected] of Object.entries(novaMotion)) {
          expect(await response.request().headerValue(header), header).toBe(
            expected,
          );
        }
        const request = new URL(response.url());
        expect(
          JSON.parse(request.searchParams.get('criteria') ?? 'null'),
        ).toEqual([
          { attribute_id: seed.thread_id, type: 'text', value },
          {
            attribute_id: seed.material_id,
            type: 'enum',
            value: 'Stainless steel',
          },
        ]);
        return `${request.pathname}${request.search}`;
      };

      await submit(' m8 ');
      const links = region.getByRole('link');
      await expect(
        region.getByText('No Articles match this page and filter.'),
      ).toBeVisible();
      await expect(links).toHaveCount(0);

      await threadValue.fill('M8');
      const request = await submit('M8');
      const scope = new URLSearchParams({
        tenant: novaMotion['x-erp4us-tenant'],
        organization: novaMotion['x-erp4us-organization'],
      });
      const href = `/products/${screw.id}?${scope}`;
      const match = region.getByRole('link', { name: /^NM-SCREW · / });
      await expect(links).toHaveCount(1);
      await expect(match).toHaveAttribute('href', href);
      await match.click();
      await expect(page).toHaveURL(`${origin}${href}`);
      await expect(
        page.getByRole('heading', { name: screw.name, exact: true }),
      ).toBeVisible();
      return request;
    });

  await test.step('Deny foreign tenant and organization and a same-scope Article-only reader', async () => {
    const paths = [published, byThread, combined];
    for (const path of paths) {
      for (const scope of [
        { ...novaMotion, 'x-erp4us-organization': wrongOrganization },
        { ...novaMotion, 'x-erp4us-tenant': wrongTenant },
      ]) {
        expect((await ownerRead(page, authorization, path, scope)).status).toBe(
          403,
        );
      }
    }
    const context = await browser.newContext({
      ignoreHTTPSErrors: true,
      locale: 'en-US',
    });
    try {
      const articleReader = await context.newPage();
      const readerAuthorization = await login(
        articleReader,
        identity,
        'auditor',
      );
      expect(
        (
          await ownerRead(
            articleReader,
            readerAuthorization,
            `/v1/articles/${screw.id}`,
          )
        ).status,
      ).toBe(200);
      for (const path of paths) {
        expect(
          (await ownerRead(articleReader, readerAuthorization, path)).status,
        ).toBe(403);
      }
    } finally {
      await context.close();
    }
  });
});
