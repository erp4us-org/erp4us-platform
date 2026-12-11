import { expect, test, type Page } from '@playwright/test';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { fillKeycloakLogin, novaMotion } from './support/preview-browser';
import { openWorkspaceAccess } from './support/workspace-preferences';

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
  user: 'production' | 'auditor' | 'catalog-steward',
  target?: string,
) {
  const credentials: Record<typeof user, string> = JSON.parse(
    readFileSync(join(directory, 'credentials.json'), 'utf8'),
  );
  try {
    await page.goto(target ?? '/local-access');
    if (target) await openWorkspaceAccess(page);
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

async function ownerRequest(
  page: Page,
  authorization: string,
  path: string,
  scope = novaMotion,
  command?: Assignment,
) {
  return page.evaluate(
    async ({ authorization, path, scope, command }) => {
      const response = await fetch(path, {
        method: command ? 'PUT' : 'GET',
        headers: {
          authorization,
          ...scope,
          ...(command ? { 'content-type': 'application/json' } : {}),
        },
        body: command && JSON.stringify(command),
        cache: 'no-store',
        redirect: 'error',
        signal: AbortSignal.timeout(5000),
      });
      return {
        status: response.status,
        body: response.ok ? await response.json() : null,
      };
    },
    { authorization, path, scope, command },
  );
}

const foreignScopes = [
  { ...novaMotion, 'x-erp4us-organization': wrongOrganization },
  { ...novaMotion, 'x-erp4us-tenant': wrongTenant },
];

interface SeedReceipt {
  class_id: string;
  revision: number;
  thread_id: string;
  material_id: string;
  count_id: string;
  mass_id: string;
  spare_count_id: string;
  next_class_name: string;
  next_class_revision: number;
  articles: {
    id: string;
    sku: string;
    name: string;
    revision: number;
    assignment_revision: number;
  }[];
}

function rehearsalFixture() {
  if (!fixture || !identity)
    throw new Error('Run classified_catalog.py for the seeded Preview fixture');
  const seed: SeedReceipt = JSON.parse(readFileSync(fixture, 'utf8'));
  return { seed, identity };
}

function scopeQuery() {
  return new URLSearchParams({
    tenant: novaMotion['x-erp4us-tenant'],
    organization: novaMotion['x-erp4us-organization'],
  });
}

test('real OIDC: combined exact filters in the scoped NovaMotion Article catalog', async ({
  browser,
  page,
}) => {
  test.setTimeout(90_000);
  const { seed, identity } = rehearsalFixture();
  const [screw, brass, unknown] = seed.articles;
  const published = `/v1/classification/classes/${seed.class_id}/revisions/${seed.revision}`;
  const catalog = `${published}/articles`;
  const byThread = `${catalog}?attribute_id=${seed.thread_id}&type=text&value=M8&limit=5`;
  const byMaterial = `${catalog}?attribute_id=${seed.material_id}&type=enum&value=Stainless+steel&limit=5`;
  const ordered = (...items: SeedReceipt['articles']) =>
    items.sort((a, b) => a.id.localeCompare(b.id));
  const authorization = await login(
    page,
    identity,
    'production',
    `/products/${screw.id}?${scopeQuery()}`,
  );
  await page
    .getByLabel('Company and organization')
    .selectOption({ label: 'NovaMotion' });

  await test.step('Open the published class and render typed definitions from Master Data', async () => {
    // The catalog list now points to class revision 2; use the seeded Article's
    // exact class link to reach the original revision used by the filter proof.
    await page
      .getByRole('link', { name: 'Published class revision: 1', exact: true })
      .click();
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
    expect(await ownerRequest(page, authorization, catalog)).toEqual({
      status: 200,
      body: { items: ordered(screw, brass, unknown) },
    });
    expect(await ownerRequest(page, authorization, byThread)).toEqual({
      status: 200,
      body: { items: ordered(screw, brass) },
    });
    expect(
      await ownerRequest(
        page,
        authorization,
        byThread.replace('value=M8', 'value=m8'),
      ),
    ).toEqual({
      status: 200,
      body: { items: [] },
    });
    expect(await ownerRequest(page, authorization, byMaterial)).toEqual({
      status: 200,
      body: { items: ordered(screw, unknown) },
    });
    expect(
      await ownerRequest(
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
      const href = `/products/${screw.id}?${scopeQuery()}`;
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
      for (const scope of foreignScopes) {
        expect(
          (await ownerRequest(page, authorization, path, scope)).status,
        ).toBe(403);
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
          await ownerRequest(
            articleReader,
            readerAuthorization,
            `/v1/articles/${screw.id}`,
          )
        ).status,
      ).toBe(200);
      for (const path of paths) {
        expect(
          (await ownerRequest(articleReader, readerAuthorization, path)).status,
        ).toBe(403);
      }
    } finally {
      await context.close();
    }
  });
});

type Nominal =
  | { type: 'text' | 'enum'; value: string }
  | { type: 'integer'; value: number }
  | { type: 'decimal'; value: string; unit: string };

interface Assignment {
  class_id: string;
  class_revision: number;
  values: { attribute_id: string; nominal: Nominal }[];
}

const mass = '9007199254740993.000001';

function assignmentFixture(seed: SeedReceipt) {
  const [screw] = seed.articles;
  const detail = `/products/${screw.id}?${scopeQuery()}`;
  const current = `/v1/articles/${screw.id}/classification`;
  const revision = screw.assignment_revision + 1;
  const exact = `${current}/revisions/${revision}`;
  const bookmark = `${detail}&assignment=${revision}`;
  const deniedWrite = `${current}/revisions/${revision + 1}`;
  const reviewed: Assignment = {
    class_id: seed.class_id,
    class_revision: seed.next_class_revision,
    values: [
      { attribute_id: seed.thread_id, nominal: { type: 'text', value: 'M10' } },
      {
        attribute_id: seed.material_id,
        nominal: { type: 'enum', value: 'Brass' },
      },
      { attribute_id: seed.count_id, nominal: { type: 'integer', value: 0 } },
      {
        attribute_id: seed.mass_id,
        nominal: { type: 'decimal', value: mass, unit: 'G' },
      },
    ],
  };
  const nextCommand: Assignment = {
    ...reviewed,
    values: [
      ...reviewed.values,
      {
        attribute_id: seed.spare_count_id,
        nominal: { type: 'integer', value: 1 },
      },
    ],
  };
  return {
    screw,
    detail,
    current,
    exact,
    bookmark,
    deniedWrite,
    reviewed,
    nextCommand,
  };
}

async function checkNominalValues(page: Page) {
  const values = page.locator('erp-article-assignment');
  await expect(values.locator('dt, dd')).toHaveText([
    'NovaMotion thread',
    'M10',
    'NovaMotion screw material',
    'Brass',
    'Nominal count',
    '0',
    'Nominal mass',
    `${mass} G`,
    'Nominal spare count',
    'Unknown',
  ]);
}

function observeAssignment(page: Page, method: 'PUT' | 'GET', path: string) {
  return page.waitForResponse(
    (response) =>
      response.request().method() === method &&
      response.url() === `${origin}${path}`,
  );
}

test('real OIDC: a scoped steward reviews and appends exactly one typed assignment', async ({
  page,
}) => {
  test.setTimeout(90_000);
  const { seed, identity } = rehearsalFixture();
  const {
    detail,
    current,
    exact,
    bookmark,
    deniedWrite,
    reviewed,
    nextCommand,
  } = assignmentFixture(seed);
  const authorization = await login(page, identity, 'catalog-steward', detail);
  await page
    .getByLabel('Company and organization')
    .selectOption({ label: 'NovaMotion' });
  await expect(page).toHaveURL(`${origin}${detail}`);
  await expect(
    page.getByRole('link', {
      name: 'Published class revision: 1',
      exact: true,
    }),
  ).toBeVisible();

  const writes: string[] = [];
  page.on('request', (request) => {
    if (
      request.method() === 'PUT' &&
      request.url().startsWith(`${origin}${current}/`)
    )
      writes.push(new URL(request.url()).pathname);
  });
  await page.getByRole('button', { name: 'Edit nominal assignment' }).click();
  await page
    .getByRole('combobox', { name: 'Select a published class revision' })
    .selectOption(seed.class_id);
  await page.getByRole('button', { name: 'Use class revision' }).click();
  await expect(
    page.getByRole('heading', {
      name: `${seed.next_class_name} — Revision ${seed.next_class_revision}`,
    }),
  ).toBeVisible();
  await page.getByLabel('NovaMotion thread', { exact: true }).fill('M10');
  await page
    .getByLabel('NovaMotion screw material', { exact: true })
    .selectOption('Brass');
  await page.getByLabel('Nominal count', { exact: true }).fill('0');
  await page.getByLabel('Nominal mass', { exact: true }).fill(mass);
  await page.getByRole('button', { name: 'Review assignment' }).click();
  await checkNominalValues(page);
  expect(writes).toEqual([]);
  expect((await ownerRequest(page, authorization, exact)).status).toBe(404);

  const [saved] = await Promise.all([
    observeAssignment(page, 'PUT', exact),
    page.getByRole('button', { name: 'Apply assignment' }).click(),
  ]);
  expect(saved.status()).toBe(201);
  expect(await saved.headerValue('content-location')).toBe(exact);
  expect(saved.request().postDataJSON()).toEqual(reviewed);
  for (const [header, expected] of Object.entries(novaMotion))
    expect(await saved.request().headerValue(header), header).toBe(expected);
  await expect(
    page.getByText('Master Data saved the assignment.'),
  ).toBeVisible();
  const link = page.getByRole('link', {
    name: 'Open exact assignment revision',
  });
  await expect(link).toHaveAttribute('href', bookmark);
  const [read] = await Promise.all([
    observeAssignment(page, 'GET', exact),
    link.click(),
  ]);
  expect(read.status()).toBe(200);
  expect(await read.json()).toEqual(reviewed);
  await expect(page).toHaveURL(`${origin}${bookmark}`);
  await checkNominalValues(page);
  expect(writes).toEqual([exact]);

  for (const scope of foreignScopes) {
    expect((await ownerRequest(page, authorization, exact, scope)).status).toBe(
      403,
    );
    expect(
      (await ownerRequest(page, authorization, deniedWrite, scope, nextCommand))
        .status,
    ).toBe(403);
  }
});

test(
  'real OIDC: the scoped reader reopens the saved and original revisions after Master Data restart',
  {
    tag: '@owner-restart',
  },
  async ({ page }) => {
    test.setTimeout(90_000);
    const { seed, identity } = rehearsalFixture();
    const {
      screw,
      detail,
      current,
      exact,
      bookmark,
      deniedWrite,
      reviewed,
      nextCommand,
    } = assignmentFixture(seed);
    const originalBookmark = `${detail}&assignment=${screw.assignment_revision}`;
    const originalPath = `${current}/revisions/${screw.assignment_revision}`;
    const [original, authorization] = await Promise.all([
      observeAssignment(page, 'GET', originalPath),
      login(page, identity, 'production', originalBookmark),
    ]);
    await expect(page).toHaveURL(`${origin}${originalBookmark}`);
    expect(original.status()).toBe(200);
    expect(await original.headerValue('content-location')).toBe(originalPath);
    expect(await original.json()).toEqual({
      class_id: seed.class_id,
      class_revision: seed.revision,
      values: [
        {
          attribute_id: seed.material_id,
          nominal: { type: 'enum', value: 'Stainless steel' },
        },
        {
          attribute_id: seed.thread_id,
          nominal: { type: 'text', value: 'M8' },
        },
      ],
    });
    await expect(
      page.getByRole('heading', {
        name: 'NovaMotion machine screw',
        exact: true,
      }),
    ).toBeVisible();
    await expect(
      page.locator('erp-article-assignment').locator('dt, dd'),
    ).toHaveText([
      'NovaMotion thread',
      'M8',
      'NovaMotion screw material',
      'Stainless steel',
    ]);

    await page
      .getByRole('link', { name: 'Back to current assignment' })
      .click();
    await expect(page).toHaveURL(`${origin}${detail}`);
    await checkNominalValues(page);
    await expect(
      page.getByRole('button', { name: 'Edit nominal assignment' }),
    ).toHaveCount(0);
    expect(
      (
        await ownerRequest(
          page,
          authorization,
          deniedWrite,
          novaMotion,
          nextCommand,
        )
      ).status,
    ).toBe(403);
    expect((await ownerRequest(page, authorization, deniedWrite)).status).toBe(
      404,
    );
    expect(await ownerRequest(page, authorization, current)).toEqual({
      status: 200,
      body: reviewed,
    });

    const link = page.getByRole('link', {
      name: 'Open exact assignment revision',
    });
    await expect(link).toHaveAttribute('href', bookmark);
    const [read] = await Promise.all([
      observeAssignment(page, 'GET', exact),
      link.click(),
    ]);
    await expect(page).toHaveURL(`${origin}${bookmark}`);
    expect(read.status()).toBe(200);
    expect(await read.headerValue('content-location')).toBe(exact);
    expect(await read.json()).toEqual(reviewed);
    for (const [header, expected] of Object.entries(novaMotion))
      expect(await read.request().headerValue(header), header).toBe(expected);
    await expect(
      page.getByRole('heading', { name: seed.next_class_name, exact: true }),
    ).toBeVisible();
    await checkNominalValues(page);

    for (const scope of foreignScopes) {
      expect(
        (await ownerRequest(page, authorization, exact, scope)).status,
      ).toBe(403);
    }
  },
);
