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
const booleanTypes = { 'x-erp4us-classification-types': 'boolean' };
const numericRange = { 'x-erp4us-classification-constraints': 'numeric-range' };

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
  command?: Assignment | AttributeDefinition | ClassDefinition,
  headers: Record<string, string> = booleanTypes,
) {
  return page.evaluate(
    async ({ authorization, path, scope, command, headers }) => {
      const response = await fetch(path, {
        method: command ? 'PUT' : 'GET',
        headers: {
          authorization,
          ...scope,
          ...headers,
          ...(command ? { 'content-type': 'application/json' } : {}),
        },
        body: command && JSON.stringify(command),
        cache: 'no-store',
        redirect: 'error',
        signal: AbortSignal.timeout(5000),
      });
      return {
        status: response.status,
        body:
          response.ok || response.status === 422 ? await response.json() : null,
      };
    },
    { authorization, path, scope, command, headers },
  );
}

const foreignScopes = [
  { ...novaMotion, 'x-erp4us-organization': wrongOrganization },
  { ...novaMotion, 'x-erp4us-tenant': wrongTenant },
];

interface CatalogArticle {
  id: string;
  sku: string;
  name: string;
  revision: number;
  assignment_revision: number;
}

interface SeedReceipt {
  class_id: string;
  revision: number;
  thread_id: string;
  material_id: string;
  count_id: string;
  mass_id: string;
  inspected_id: string;
  spare_count_id: string;
  next_class_name: string;
  next_class_revision: number;
  articles: CatalogArticle[];
  motor_class_id: string;
  motors: CatalogArticle[];
  authoring_article_id: string;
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
  | { type: 'boolean'; value: boolean }
  | { type: 'decimal'; value: string; unit: string };

type Criterion = { attribute_id: string } & Nominal;

interface Assignment {
  class_id: string;
  class_revision: number;
  values: { attribute_id: string; nominal: Nominal }[];
}

interface AttributeDefinition {
  name: string;
  constraint: {
    type: 'decimal';
    unit: string;
    range: { min: string; max: string };
  };
}

interface ClassDefinition {
  name: string;
  attributes: { attribute_id: string; required: boolean }[];
}

const mass = '9007199254740993.000001';
const neighbor = '9007199254740993.000002';

function facets(seed: SeedReceipt) {
  return {
    zero: { attribute_id: seed.count_id, type: 'integer', value: 0 },
    exactMass: {
      attribute_id: seed.mass_id,
      type: 'decimal',
      value: mass,
      unit: 'G',
    },
    failedInspection: {
      attribute_id: seed.inspected_id,
      type: 'boolean',
      value: false,
    },
  } as const;
}

function criteriaPath(catalog: string, ...criteria: Criterion[]) {
  return `${catalog}?${new URLSearchParams({ criteria: JSON.stringify(criteria) })}`;
}

async function searchFacets(
  page: Page,
  catalog: string,
  criteria: Criterion[],
  ...matches: CatalogArticle[]
) {
  const region = page.getByRole('region', {
    name: 'Find Articles by classification',
  });
  for (const [index, criterion] of criteria.entries()) {
    if (index > 0)
      await region.getByRole('button', { name: 'Add filter' }).click();
    const row = region.getByRole('group', { name: `Filter ${index + 1}` });
    await row
      .getByLabel('Attribute filter')
      .selectOption(criterion.attribute_id);
    const value = row.getByLabel('Exact value');
    if (criterion.type === 'boolean') {
      await value.selectOption(String(criterion.value));
    } else {
      await value.fill(String(criterion.value));
    }
    if (criterion.type === 'decimal')
      await expect(
        row.getByText('Exact decimal (G)', { exact: false }),
      ).toBeVisible();
  }
  const [response] = await Promise.all([
    page.waitForResponse((response) => {
      const url = new URL(response.url());
      return (
        response.request().method() === 'GET' &&
        url.pathname === catalog &&
        url.searchParams.has('criteria')
      );
    }),
    region.getByRole('button', { name: 'Find Articles', exact: true }).click(),
  ]);
  expect(response.status()).toBe(200);
  expect(
    JSON.parse(new URL(response.url()).searchParams.get('criteria') ?? 'null'),
  ).toEqual(criteria);
  for (const [header, expected] of Object.entries(novaMotion))
    expect(await response.request().headerValue(header), header).toBe(expected);
  if (criteria.some(({ type }) => type === 'boolean'))
    expect(
      await response.request().headerValue('x-erp4us-classification-types'),
    ).toBe('boolean');
  expect(await response.json()).toEqual({ items: matches });
  await expect(region.getByRole('link')).toHaveCount(matches.length);
  for (const article of matches)
    await expect(
      region.getByRole('link', { name: `${article.sku} · ${article.name}` }),
    ).toHaveAttribute('href', `/products/${article.id}?${scopeQuery()}`);
  return region;
}

test('real OIDC: the scoped reader finds exact motor facets without treating unknown as zero or false', async ({
  page,
  browser,
}) => {
  test.setTimeout(90_000);
  const { seed, identity } = rehearsalFixture();
  const [motor, upper, unknown] = seed.motors;
  const revision = `${seed.motor_class_id}/revisions/1`;
  const catalog = `/v1/classification/classes/${revision}/articles`;
  const authorization = await login(
    page,
    identity,
    'production',
    `/products/classifications/${revision}?${scopeQuery()}`,
  );
  await page
    .getByLabel('Company and organization')
    .selectOption({ label: 'NovaMotion' });
  const { zero, exactMass, failedInspection } = facets(seed);
  const upperMass = { ...exactMass, value: neighbor };
  const region = await searchFacets(page, catalog, [upperMass], upper);
  await expect(
    region.getByText(`${neighbor} G`, { exact: true }),
  ).toBeVisible();
  await region.getByRole('button', { name: 'Reset filters' }).click();
  await searchFacets(page, catalog, [zero, exactMass, failedInspection], motor);

  const ordered = (...items: CatalogArticle[]) =>
    items.sort((a, b) => a.id.localeCompare(b.id));
  for (const [criterion, items] of [
    [zero, [motor]],
    [failedInspection, [motor]],
    [{ ...failedInspection, value: true }, [upper]],
    [{ ...zero, value: 8 }, [upper]],
    [{ ...zero, value: 9 }, []],
    [exactMass, ordered(motor, unknown)],
  ] as const) {
    expect(
      await ownerRequest(page, authorization, criteriaPath(catalog, criterion)),
    ).toEqual({
      status: 200,
      body: { items },
    });
  }
  const combined = criteriaPath(catalog, zero, exactMass, failedInspection);
  for (const scope of foreignScopes)
    expect(
      (await ownerRequest(page, authorization, combined, scope)).status,
    ).toBe(403);

  // The comparison actor can read this same Article, but cannot search its classification.
  const context = await browser.newContext({ ignoreHTTPSErrors: true });
  try {
    const articleReader = await context.newPage();
    const readerAuthorization = await login(articleReader, identity, 'auditor');
    expect(
      (
        await ownerRequest(
          articleReader,
          readerAuthorization,
          `/v1/articles/${motor.id}`,
        )
      ).status,
    ).toBe(200);
    expect(
      (await ownerRequest(articleReader, readerAuthorization, combined)).status,
    ).toBe(403);
  } finally {
    await context.close();
  }
});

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
      {
        attribute_id: seed.inspected_id,
        nominal: { type: 'boolean', value: false },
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
    revision,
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
    'Inspection passed',
    'No',
    'Nominal spare count',
    'Unknown',
  ]);
}

function observeOwner(page: Page, method: 'PUT' | 'GET', path: string) {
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
    screw,
    detail,
    current,
    revision,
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
  await page
    .getByLabel('Inspection passed', { exact: true })
    .selectOption('false');
  await page.getByRole('button', { name: 'Review assignment' }).click();
  await checkNominalValues(page);
  expect(writes).toEqual([]);
  expect((await ownerRequest(page, authorization, exact)).status).toBe(404);

  const [saved] = await Promise.all([
    observeOwner(page, 'PUT', exact),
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
    observeOwner(page, 'GET', exact),
    link.click(),
  ]);
  expect(read.status()).toBe(200);
  expect(await read.json()).toEqual(reviewed);
  await expect(page).toHaveURL(`${origin}${bookmark}`);
  await checkNominalValues(page);
  expect(writes).toEqual([exact]);

  await test.step('Master Data rejects incompatible units and values outside the definition bounds', async () => {
    for (const [attribute, nominal, detail] of [
      [
        seed.mass_id,
        { type: 'decimal', value: mass, unit: 'KG' },
        'Incompatible nominal value, type or unit',
      ],
      [
        seed.mass_id,
        { type: 'decimal', value: '9007199254740993', unit: 'G' },
        'Nominal value is outside the definition bounds',
      ],
      [
        seed.mass_id,
        { type: 'decimal', value: '9007199254740993.000003', unit: 'G' },
        'Nominal value is outside the definition bounds',
      ],
      [
        seed.count_id,
        { type: 'integer', value: -1 },
        'Nominal value is outside the definition bounds',
      ],
      [
        seed.count_id,
        { type: 'integer', value: 9 },
        'Nominal value is outside the definition bounds',
      ],
    ] as const) {
      const command = {
        ...reviewed,
        values: reviewed.values.map((entry) =>
          entry.attribute_id === attribute
            ? { attribute_id: attribute, nominal }
            : entry,
        ),
      };
      expect(
        await ownerRequest(
          page,
          authorization,
          deniedWrite,
          novaMotion,
          command,
        ),
      ).toEqual({
        status: 422,
        body: { status: 422, detail },
      });
      expect(
        (await ownerRequest(page, authorization, deniedWrite)).status,
      ).toBe(404);
    }
    expect(await ownerRequest(page, authorization, current)).toEqual({
      status: 200,
      body: reviewed,
    });
  });

  for (const scope of foreignScopes) {
    expect((await ownerRequest(page, authorization, exact, scope)).status).toBe(
      403,
    );
    expect(
      (await ownerRequest(page, authorization, deniedWrite, scope, nextCommand))
        .status,
    ).toBe(403);
  }

  await page
    .getByRole('link', {
      name: `Published class revision: ${seed.next_class_revision}`,
      exact: true,
    })
    .click();
  const catalog = `/v1/classification/classes/${seed.class_id}/revisions/${seed.next_class_revision}/articles`;
  const { zero, exactMass, failedInspection } = facets(seed);
  await searchFacets(page, catalog, [zero, exactMass, failedInspection], {
    ...screw,
    assignment_revision: revision,
  });
  const wrongUnit = criteriaPath(catalog, { ...exactMass, unit: 'KG' });
  expect(await ownerRequest(page, authorization, wrongUnit)).toEqual({
    status: 422,
    body: { status: 422, detail: 'Incompatible nominal value, type or unit' },
  });
});

test('real OIDC: the scoped steward reviews, publishes and reopens inclusive decimal bounds', async ({
  page,
}) => {
  test.setTimeout(90_000);
  const { identity } = rehearsalFixture();
  const attributes = '/products/classifications/attributes';
  const definition: AttributeDefinition = {
    name: 'NovaMotion motor calibration mass',
    constraint: {
      type: 'decimal',
      unit: 'G',
      range: { min: mass, max: neighbor },
    },
  };
  const authorization = await login(
    page,
    identity,
    'catalog-steward',
    `${attributes}?${scopeQuery()}`,
  );
  await page
    .getByLabel('Company and organization')
    .selectOption({ label: 'NovaMotion' });
  await page
    .getByRole('link', { name: 'Create a reusable attribute', exact: true })
    .click();
  const writes: string[] = [];
  page.on('request', (request) => {
    if (
      request.method() === 'PUT' &&
      new URL(request.url()).pathname.startsWith(
        '/v1/classification/attributes/',
      )
    )
      writes.push(new URL(request.url()).pathname);
  });
  await page.getByLabel('Canonical name').fill(definition.name);
  await page.getByLabel('Value type').selectOption('decimal');
  await page.getByLabel('Unit', { exact: true }).fill('G');
  await page.getByLabel('Lower bound').fill(mass);
  await page.getByLabel('Upper bound').fill(neighbor);
  await page.getByRole('button', { name: 'Review definition' }).click();
  const apply = page.getByRole('button', { name: 'Apply definition' });
  await expect(apply).toBeVisible();
  expect(writes).toEqual([]);
  const [created] = await Promise.all([
    page.waitForResponse(
      (response) =>
        response.request().method() === 'PUT' &&
        new URL(response.url()).pathname.startsWith(
          '/v1/classification/attributes/',
        ),
    ),
    apply.click(),
  ]);
  expect(created.status()).toBe(201);
  expect(created.request().postDataJSON()).toEqual(definition);
  expect(
    await created.request().headerValue('x-erp4us-classification-constraints'),
  ).toBe('numeric-range');
  for (const [header, expected] of Object.entries(novaMotion))
    expect(await created.request().headerValue(header), header).toBe(expected);
  const path = new URL(created.url()).pathname;
  expect(writes).toEqual([path]);
  const link = page.getByRole('link', {
    name: 'Open exact attribute definition',
  });
  const bookmark = `${attributes}/${path.split('/').at(-1)}/revisions/1?${scopeQuery()}`;
  await expect(link).toHaveAttribute('href', bookmark);
  await link.click();
  await expect(page).toHaveURL(`${origin}${bookmark}`);
  await expect(
    page.getByRole('heading', { name: `${definition.name} · Revision 1` }),
  ).toBeVisible();
  await expect(
    page.getByText(`Inclusive bounds: ${mass} – ${neighbor}`),
  ).toBeVisible();
  expect(
    await ownerRequest(
      page,
      authorization,
      path,
      novaMotion,
      undefined,
      numericRange,
    ),
  ).toEqual({
    status: 200,
    body: definition,
  });
  for (const scope of foreignScopes)
    expect(
      (
        await ownerRequest(
          page,
          authorization,
          path,
          scope,
          definition,
          numericRange,
        )
      ).status,
    ).toBe(403);
});

const classes = '/products/classifications';
const ownerClasses = '/v1/classification/classes';

function classAuthoringFixture(seed: SeedReceipt) {
  const count = { id: seed.count_id, name: 'Nominal count' };
  const weight = { id: seed.mass_id, name: 'Nominal mass' };
  const inspection = { id: seed.inspected_id, name: 'Inspection passed' };
  const original: ClassDefinition = {
    name: 'NovaMotion composed motor class',
    attributes: [
      { attribute_id: count.id, required: true },
      { attribute_id: weight.id, required: false },
    ],
  };
  const successor: ClassDefinition = {
    name: 'NovaMotion composed motor inspection class',
    attributes: [
      { attribute_id: count.id, required: false },
      { attribute_id: inspection.id, required: true },
    ],
  };
  const article = `/products/${seed.authoring_article_id}?${scopeQuery()}`;
  const current = `/v1/articles/${seed.authoring_article_id}/classification`;
  const assignment = (classId: string): Assignment => ({
    class_id: classId,
    class_revision: 1,
    values: [
      { attribute_id: count.id, nominal: { type: 'integer', value: 0 } },
      {
        attribute_id: weight.id,
        nominal: { type: 'decimal', value: mass, unit: 'G' },
      },
    ],
  });
  return {
    count,
    weight,
    inspection,
    original,
    successor,
    article,
    current,
    assignment,
  };
}

async function addReusableDefinition(
  page: Page,
  definition: { id: string; name: string },
) {
  await page.getByLabel('Exact term').fill(definition.name);
  const [request] = await Promise.all([
    page.waitForRequest(
      (request) =>
        request.method() === 'GET' &&
        new URL(request.url()).pathname ===
          '/v1/classification/attributes/resolve',
      { timeout: 10_000 },
    ),
    page.getByRole('button', { name: 'Find definitions', exact: true }).click(),
  ]);
  const query = new URL(request.url()).searchParams;
  expect(query.get('locale')).toBe('en');
  expect(query.get('term')).toBe(definition.name);
  for (const [header, expected] of Object.entries({
    ...novaMotion,
    ...numericRange,
    ...booleanTypes,
  }))
    expect(await request.headerValue(header), header).toBe(expected);
  const lookup = await request.response();
  if (!lookup) throw new Error('Master Data definition lookup had no response');
  expect(lookup.status()).toBe(200);
  expect(await lookup.json()).toEqual({
    outcome: 'unique',
    matches: [{ id: definition.id, revision: 1, label: definition.name }],
  });
  await page
    .getByRole('button', {
      name: `Add definition: ${definition.name} (${definition.id})`,
      exact: true,
    })
    .click();
  const required = page.getByRole('checkbox', {
    name: `Required: ${definition.name}`,
    exact: true,
  });
  await expect(required).toBeVisible();
  await expect(required).not.toBeChecked();
  return required;
}

test('real OIDC: the steward publishes a class and its successor only after review', async ({
  page,
}) => {
  test.setTimeout(90_000);
  const { seed, identity } = rehearsalFixture();
  const {
    count,
    weight,
    inspection,
    original,
    successor,
    current,
    assignment,
  } = classAuthoringFixture(seed);
  const writes: string[] = [];
  page.on('request', (request) => {
    const url = new URL(request.url());
    if (
      url.origin === origin &&
      url.pathname.startsWith('/v1/') &&
      ['POST', 'PUT', 'PATCH', 'DELETE'].includes(request.method())
    )
      writes.push(url.pathname);
  });
  const catalog = `${classes}?${scopeQuery()}`;
  const authorization = await login(page, identity, 'catalog-steward', catalog);
  await page
    .getByLabel('Company and organization')
    .selectOption({ label: 'NovaMotion' });
  await expect(page).toHaveURL(`${origin}${catalog}`);
  const compose = page.getByRole('link', {
    name: 'Compose an Article class',
    exact: true,
  });
  await compose.click();
  await expect(
    page.getByRole('heading', { name: 'Find reusable definitions' }),
  ).toBeVisible();
  expect(writes).toEqual([]);

  const review = page.getByRole('region', { name: 'Review class revision' });
  const checkReview = async (proposal: ClassDefinition) => {
    await page.getByLabel('Canonical name').fill(proposal.name);
    await page
      .getByRole('button', { name: 'Review class revision', exact: true })
      .click();
    await expect(review).toBeVisible();
    expect(JSON.parse(await review.locator('pre').innerText())).toEqual(
      proposal,
    );
    await expect(review).toContainText('NovaMotion');
  };
  const publish = async (path: string, proposal: ClassDefinition) => {
    expect(await ownerRequest(page, authorization, path)).toEqual({
      status: 404,
      body: null,
    });
    const [saved] = await Promise.all([
      observeOwner(page, 'PUT', path),
      review
        .getByRole('button', { name: 'Publish class revision', exact: true })
        .click(),
    ]);
    expect(saved.status()).toBe(201);
    for (const [header, expected] of Object.entries({
      ...novaMotion,
      ...booleanTypes,
    }))
      expect(await saved.request().headerValue(header), header).toBe(expected);
    expect(saved.request().postDataJSON()).toEqual(proposal);
    expect(await saved.json()).toEqual(proposal);
    await expect(
      review.getByText('Master Data confirms the reviewed class revision.'),
    ).toBeVisible();
    const exact = review.getByRole('link', {
      name: 'Open exact class revision',
    });
    const bookmark = `${path.replace(ownerClasses, classes)}?${scopeQuery()}`;
    await expect(exact).toHaveAttribute('href', bookmark);
    await exact.click();
    await expect(page).toHaveURL(`${origin}${bookmark}`);
  };

  await (await addReusableDefinition(page, count)).check();
  await addReusableDefinition(page, weight);
  const slots = page.getByRole('region', { name: 'Class slots' });
  await expect(
    slots.getByRole('listitem').filter({ hasText: count.name }),
  ).toContainText(/Integer.*0.*8/);
  await expect(
    slots.getByRole('listitem').filter({ hasText: weight.name }),
  ).toContainText(
    `Exact decimal · G · Lower bound: ${mass}, Upper bound: ${neighbor}`,
  );
  await checkReview(original);
  expect(writes).toEqual([]);
  const classId = await review
    .locator('p')
    .filter({ hasText: 'Class ID:' })
    .locator('code')
    .innerText();
  expect(classId).toMatch(/^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/);
  const firstPath = `${ownerClasses}/${classId}/revisions/1`;
  const assignmentPath = `${current}/revisions/1`;
  await publish(firstPath, original);
  expect(writes).toEqual([firstPath]);

  // Give the independent Article an assignment to the browser-authored class before it has a successor.
  const pinned = assignment(classId);
  expect(
    await ownerRequest(page, authorization, assignmentPath, novaMotion, pinned),
  ).toEqual({
    status: 201,
    body: pinned,
  });

  const [source] = await Promise.all([
    observeOwner(page, 'GET', firstPath),
    page.getByRole('link', { name: 'Compose the next class revision' }).click(),
  ]);
  expect(source.status()).toBe(200);
  expect(await source.json()).toEqual(original);
  for (const [header, expected] of Object.entries(novaMotion))
    expect(await source.request().headerValue(header), header).toBe(expected);
  await expect(page.getByLabel('Canonical name')).toHaveValue(original.name);
  const requiredCount = page.getByRole('checkbox', {
    name: `Required: ${count.name}`,
  });
  await expect(requiredCount).toBeChecked();
  await expect(
    page.getByRole('checkbox', { name: `Required: ${weight.name}` }),
  ).not.toBeChecked();
  expect(writes).toEqual([firstPath, assignmentPath]);
  await requiredCount.uncheck();
  await page
    .getByRole('button', { name: `Remove slot: ${weight.name}` })
    .click();
  await (await addReusableDefinition(page, inspection)).check();
  await checkReview(successor);
  expect(writes).toEqual([firstPath, assignmentPath]);
  const secondPath = `${ownerClasses}/${classId}/revisions/2`;
  await publish(secondPath, successor);
  await expect(
    page.getByRole('heading', {
      name: `${successor.name} · Revision 2 · NovaMotion`,
    }),
  ).toBeVisible();
  await expect(page.getByRole('row', { name: /Nominal count/ })).toContainText(
    /Optional.*Integer/,
  );
  await expect(
    page.getByRole('row', { name: /Inspection passed/ }),
  ).toContainText(/Required.*Boolean/);
  await expect(page.getByRole('row', { name: /Nominal mass/ })).toHaveCount(0);
  expect(writes).toEqual([firstPath, assignmentPath, secondPath]);

  const nextPath = `${ownerClasses}/${classId}/revisions/3`;
  for (const scope of foreignScopes)
    expect(
      (await ownerRequest(page, authorization, nextPath, scope, successor))
        .status,
    ).toBe(403);
  expect((await ownerRequest(page, authorization, nextPath)).status).toBe(404);
  expect(await ownerRequest(page, authorization, firstPath)).toEqual({
    status: 200,
    body: original,
  });
  expect(await ownerRequest(page, authorization, current)).toEqual({
    status: 200,
    body: pinned,
  });
});

test(
  'real OIDC: the reader reopens the authored class history after Master Data restart',
  {
    tag: '@owner-restart',
  },
  async ({ page }) => {
    test.setTimeout(90_000);
    const { seed, identity } = rehearsalFixture();
    const { article, current, assignment, original, successor } =
      classAuthoringFixture(seed);
    const exactAssignment = `${current}/revisions/1`;
    const bookmark = `${article}&assignment=1`;
    const [read, authorization] = await Promise.all([
      observeOwner(page, 'GET', exactAssignment),
      login(page, identity, 'production', bookmark),
    ]);
    await expect(page).toHaveURL(`${origin}${bookmark}`);
    expect(read.status()).toBe(200);
    expect(await read.headerValue('content-location')).toBe(exactAssignment);
    const pinned: Assignment = await read.json();
    const classId = pinned.class_id;
    expect(pinned).toEqual(assignment(classId));
    expect(await ownerRequest(page, authorization, current)).toEqual({
      status: 200,
      body: assignment(classId),
    });
    await expect(
      page.locator('erp-article-assignment').locator('dt, dd'),
    ).toHaveText(['Nominal count', '0', 'Nominal mass', `${mass} G`]);

    const history = `${ownerClasses}/${classId}/revisions`;
    for (const [revision, body] of [
      [1, original],
      [2, successor],
    ] as const)
      expect(
        await ownerRequest(page, authorization, `${history}/${revision}`),
      ).toEqual({ status: 200, body });
    const originalLink = page.getByRole('link', {
      name: 'Published class revision: 1',
      exact: true,
    });
    const classBookmark = `${classes}/${classId}/revisions/1?${scopeQuery()}`;
    await expect(originalLink).toHaveAttribute('href', classBookmark);
    await originalLink.click();
    await expect(page).toHaveURL(`${origin}${classBookmark}`);
    await expect(
      page.getByRole('heading', {
        name: `${original.name} · Revision 1 · NovaMotion`,
      }),
    ).toBeVisible();
    await expect(page.getByRole('row', { name: /Nominal mass/ })).toContainText(
      /Optional.*Exact decimal/,
    );
    await expect(
      page.getByRole('link', { name: 'Compose the next class revision' }),
    ).toHaveCount(0);
    const nextPath = `${history}/3`;
    expect(
      (await ownerRequest(page, authorization, nextPath, novaMotion, successor))
        .status,
    ).toBe(403);
    expect((await ownerRequest(page, authorization, nextPath)).status).toBe(
      404,
    );
  },
);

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
      observeOwner(page, 'GET', originalPath),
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
      observeOwner(page, 'GET', exact),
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
