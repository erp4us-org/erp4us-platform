import { createHash } from 'node:crypto';
import { readFileSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { crc32, deflateSync } from 'node:zlib';
import { expect, test, type Page } from '@playwright/test';
import { fillKeycloakLogin } from './support/preview-browser';

const origin = 'https://workspace.novamotion.localhost:14201';
const issuer = 'https://login.novamotion.localhost:9443/realms/erp4us-preview';
const maxBytes = 5 * 1024 * 1024;
const altText = 'Reviewed motor housing';
const replacementReason = 'Compatible synthetic motor after fit review';
const sku = 'PIM-PROOF-MOTOR-A';
const nextSku = 'PIM-PROOF-MOTOR-B';
const name = 'PIM proof motor A';
const saved = 'Change saved and confirmed by Master Data.';

function fixturePath(variable: string) {
  const value = process.env[variable];
  if (!value) throw new Error(`Missing ${variable}`);
  return value;
}

function scope() {
  return JSON.parse(readFileSync(fixturePath('PIM_SCOPE'), 'utf8')) as {
    tenant: string;
    organization: string;
    otherOrganization: string;
    otherTenant: string;
  };
}

async function signIn(page: Page, user: 'production' | 'auditor') {
  const passwords = JSON.parse(
    readFileSync(
      join(fixturePath('ERP4US_IDENTITY_DIR'), 'credentials.json'),
      'utf8',
    ),
  ) as Record<typeof user, string>;
  try {
    await page.goto('/local-access');
    const [session] = await Promise.all([
      page.waitForResponse(`${origin}/v1/session`, { timeout: 30_000 }),
      fillKeycloakLogin(page, issuer, user, passwords[user]),
    ]);
    expect(session.status()).toBe(200);
    const company = page.getByLabel('Company and organization');
    await expect(company).toBeVisible();
    const { grants } = (await session.json()) as {
      grants: {
        tenant_id: string;
        organization_id: string;
        permissions: string[];
      }[];
    };
    const { tenant, organization, otherOrganization } = scope();
    expect(
      grants
        .map((grant) => `${grant.tenant_id}/${grant.organization_id}`)
        .sort(),
    ).toEqual(
      [`${tenant}/${organization}`, `${tenant}/${otherOrganization}`].sort(),
    );
    const values = grants.map((_, index) => String(index));
    expect(
      await company
        .locator('option')
        .evaluateAll((entries) =>
          entries.map((entry) => (entry as HTMLOptionElement).value),
        ),
    ).toEqual(values);
    async function selectCompany(id: string) {
      const index = grants.findIndex((grant) => grant.organization_id === id);
      if (index < 0) throw new Error('Expected the verified company grant');
      await company.selectOption(values[index]);
    }
    const { authorization } = await session.request().allHeaders();
    if (!authorization?.startsWith('Bearer '))
      throw new Error('Missing bearer');
    await selectCompany(organization);
    return { authorization, selectCompany };
  } catch {
    // Do not surface credential-bearing Playwright call details.
    throw new Error(`Disposable Keycloak sign-in failed for ${user}`);
  }
}

function owner(page: Page, authorization: string) {
  const { tenant, organization } = scope();
  return async (
    path: string,
    method = 'GET',
    data?: object | Buffer,
    overrides: Record<string, string> = {},
  ) => {
    try {
      // Disallow redirects and keep credentials confined to the HTTPS Workspace.
      if (!path.startsWith('/v1/')) throw new Error('Not an owner path');
      return await page.request.fetch(path, {
        method,
        data,
        maxRedirects: 0,
        timeout: 20_000,
        headers: {
          authorization,
          'x-erp4us-tenant': tenant,
          'x-erp4us-organization': organization,
          ...(Buffer.isBuffer(data) ? { 'content-type': 'image/png' } : {}),
          ...overrides,
        },
      });
    } catch {
      throw new Error(
        `Same-origin owner request failed: ${method} ${path.split('?')[0]}`,
      );
    }
  };
}

// Valid RGB pixels in an uncompressed PNG, sized to the configured owner cap.
function uploadPng() {
  const width = 1200;
  const height = 1450;
  const chunk = (name: string, data: Buffer) => {
    const payload = Buffer.concat([Buffer.from(name), data]);
    const framing = Buffer.alloc(8);
    framing.writeUInt32BE(data.length, 0);
    framing.writeUInt32BE(crc32(payload), 4);
    return Buffer.concat([
      framing.subarray(0, 4),
      payload,
      framing.subarray(4),
    ]);
  };
  const header = Buffer.alloc(13);
  header.writeUInt32BE(width, 0);
  header.writeUInt32BE(height, 4);
  header.set([8, 2], 8);
  const stride = 1 + width * 3;
  const pixels = Buffer.alloc(stride * height);
  for (let row = 0; row < height; row++) {
    pixels.fill(40 + (row % 100), row * stride + 1, (row + 1) * stride);
  }
  const start = Buffer.concat([
    Buffer.from('89504e470d0a1a0a', 'hex'),
    chunk('IHDR', header),
    chunk('IDAT', deflateSync(pixels, { level: 0 })),
  ]);
  const end = chunk('IEND', Buffer.alloc(0));
  const text = Buffer.alloc(maxBytes - start.length - end.length - 12, 32);
  text.write('Comment\0Synthetic gradient');
  return Buffer.concat([start, chunk('tEXt', text), end]);
}

function articleDetail(page: Page) {
  const main = page.getByRole('main');
  return {
    main,
    open: () =>
      main
        .locator('summary')
        .getByText('Article management and image', { exact: true })
        .click(),
    policy: main.getByRole('region', { name: 'Lifecycle and company policy' }),
    gallery: main.getByRole('region', { name: 'Article images' }),
    replacements: main.getByRole('region', { name: 'Article replacements' }),
  };
}

async function findArticles(page: Page) {
  const goal = page.getByLabel('What do you want to do?');
  await goal.fill('motor');
  await goal.press('Enter');
  const main = page.getByRole('main');
  await main.getByLabel('Search by SKU or name').fill('PIM proof motor');
  await main.locator('summary').getByText('Browse filters').press('Enter');
  await main.getByLabel('Lifecycle', { exact: true }).selectOption('active');
  await main.getByRole('button', { name: 'Search', exact: true }).click();
  const table = main.getByRole('table', { name: 'Article catalog' });
  await expect(table.getByRole('link')).toHaveText([sku, nextSku]);
  return table;
}

async function captureReadback(
  request: ReturnType<typeof owner>,
  article: string,
  image: string,
) {
  const projections = await Promise.all(
    ['management', 'images', 'substitutions'].map(async (projection) => {
      const response = await request(`${article}/${projection}`);
      expect(response.status(), projection).toBe(200);
      return response.json();
    }),
  );
  const hashes = await Promise.all(
    ['content', 'thumbnail'].map(async (kind) => {
      const response = await request(`${article}/images/${image}/${kind}`);
      expect(response.status(), kind).toBe(200);
      const bytes = await response.body();
      expect(bytes.length).toBeGreaterThan(0);
      return createHash('sha256').update(bytes).digest('hex');
    }),
  );
  return { projections, hashes };
}

test('steward edits policy, replacement and a maximum-size image through HTTPS @edit', async ({
  page,
}) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const { authorization } = await signIn(page, 'production');
  const request = owner(page, authorization);
  const register = async (sku: string, name: string) => {
    const response = await request('/v1/articles:register', 'POST', {
      sku,
      name,
    });
    expect(response.status()).toBe(201);
    return (await response.json()).id as string;
  };
  const id = await register(sku, name);
  const nextId = await register(nextSku, 'PIM proof motor B');
  const article = `/v1/articles/${id}`;
  const table = await findArticles(page);
  await page.screenshot({
    path: join(fixturePath('PIM_ARTIFACTS'), 'article-pim-catalog.png'),
  });
  await table.getByRole('link', { name: sku }).click();
  const { tenant, organization } = scope();
  const detail = `/products/${id}?${new URLSearchParams({ tenant, organization })}`;
  await expect(page).toHaveURL(detail);
  const { open, policy, gallery, replacements } = articleDetail(page);
  await open();
  await policy.getByRole('button', { name: 'Edit company policy' }).click();
  await policy.getByLabel('Part standard').selectOption('standard_part');
  await policy.getByLabel('Standard references (one per line)').fill('DIN 933');
  await policy.getByLabel('Preferred part', { exact: true }).check();
  await policy.getByRole('button', { name: 'Review change' }).click();
  await policy.getByRole('button', { name: 'Confirm change' }).click();
  await expect(policy).toContainText(saved);
  await expect(policy).toContainText('Preferred in this scope');

  await replacements.getByRole('button', { name: 'Add replacement' }).click();
  await replacements.getByLabel('Exact replacement SKU').fill(nextSku);
  await replacements
    .getByRole('button', { name: 'Find replacement Article' })
    .click();
  await replacements.getByLabel('Reason').fill('Compatible synthetic motor');
  await replacements.getByRole('button', { name: 'Review change' }).click();
  await replacements.getByRole('button', { name: 'Confirm change' }).click();
  await expect(replacements).toContainText(saved);
  await expect(
    replacements.getByRole('link', { name: /PIM-PROOF-MOTOR-B/ }).first(),
  ).toHaveAttribute('href', new RegExp(`/products/${nextId}\\?`));
  await replacements
    .getByRole('button', { name: `Edit replacement ${nextSku}` })
    .click();
  await replacements.getByLabel('Reason').fill(replacementReason);
  await replacements.getByRole('button', { name: 'Review change' }).click();
  await replacements.getByRole('button', { name: 'Confirm change' }).click();
  await expect(replacements).toContainText(replacementReason);
  await replacements.scrollIntoViewIfNeeded();
  await page.screenshot({
    path: join(fixturePath('PIM_ARTIFACTS'), 'article-pim-replacement.png'),
  });

  const png = uploadPng();
  expect(png.length).toBe(maxBytes);
  await gallery.getByRole('button', { name: 'Upload image' }).click();
  await gallery.getByLabel('Image file').setInputFiles({
    name: 'synthetic-motor.png',
    mimeType: 'image/png',
    buffer: png,
  });
  await gallery.getByLabel('Alternative text').fill('Motor housing');
  await gallery.getByRole('button', { name: 'Review change' }).click();
  await gallery.getByRole('button', { name: 'Confirm change' }).click();
  await expect(gallery).toContainText(saved);
  await gallery.getByRole('button', { name: 'Edit image description' }).click();
  await gallery.getByLabel('Alternative text').fill(altText);
  await gallery.getByRole('button', { name: 'Review change' }).click();
  await gallery.getByRole('button', { name: 'Confirm change' }).click();
  const thumbnail = gallery.getByRole('img', { name: altText });
  await expect(thumbnail).toHaveJSProperty('naturalHeight', 256);
  await thumbnail.scrollIntoViewIfNeeded();
  await page.screenshot({
    path: join(fixturePath('PIM_ARTIFACTS'), 'article-pim-image.png'),
  });

  const listing = await request(`${article}/images`);
  expect(listing.status()).toBe(200);
  const {
    images_revision,
    primary_image_id: image,
    items,
    storage,
  } = await listing.json();
  expect(storage).toMatchObject({
    configured: true,
    max_image_bytes: maxBytes,
  });
  expect(items).toMatchObject([
    { id: image, alt_text: altText, width: 1200, height: 1450 },
  ]);
  const oversize = await request(
    `${article}/images?expected_images_revision=${images_revision}&alt_text=Oversized`,
    'POST',
    Buffer.concat([png, Buffer.alloc(1)]),
  );
  expect(oversize.status()).toBe(413);
  expect(oversize.headers()['content-type']).toContain('json');
  expect((await request('/v1/articles:catalog', 'POST', png)).status()).toBe(
    413,
  );
  const readback = await captureReadback(request, article, image);
  expect(readback.projections[0]).toMatchObject({
    standard_kind: 'standard_part',
    standard_references: ['DIN 933'],
    preferred: true,
  });
  expect(readback.projections[1]).toMatchObject({
    images_revision,
    primary_image_id: image,
    items,
  });
  expect(readback.hashes[0]).toBe(
    createHash('sha256').update(png).digest('hex'),
  );
  writeFileSync(
    fixturePath('PIM_RECEIPT'),
    JSON.stringify({ article, detail, image, readback }),
  );
});

test('reader sees retained PIM records and enforced role and scope denials @restart', async ({
  page,
}) => {
  const { article, detail, image, readback } = JSON.parse(
    readFileSync(fixturePath('PIM_RECEIPT'), 'utf8'),
  );
  const { authorization, selectCompany } = await signIn(page, 'auditor');
  const request = owner(page, authorization);
  expect(await captureReadback(request, article, image)).toEqual(readback);
  await (await findArticles(page)).getByRole('link', { name: sku }).click();
  await expect(page).toHaveURL(detail);
  const { main, open, policy, gallery, replacements } = articleDetail(page);
  await open();
  await expect(policy).toContainText('DIN 933');
  await expect(replacements).toContainText(replacementReason);
  await expect(gallery.getByRole('img', { name: altText })).toHaveJSProperty(
    'naturalHeight',
    256,
  );
  for (const [region, command] of [
    [policy, 'Edit company policy'],
    [replacements, 'Add replacement'],
    [gallery, 'Upload image'],
  ] as const) {
    await expect(region.getByRole('button', { name: command })).toHaveCount(0);
  }
  const write = await request(`${article}/set-policy`, 'POST', {
    expected_revision: 2,
    standard_kind: 'regular',
    standard_references: [],
    preferred: false,
  });
  expect(write.status()).toBe(403);
  const media = `${article}/images/${image}/content`;
  expect(
    (await request(media, 'GET', undefined, { authorization: '' })).status(),
  ).toBe(401);
  const { otherOrganization, otherTenant } = scope();
  expect(
    (
      await request(media, 'GET', undefined, { 'x-erp4us-tenant': otherTenant })
    ).status(),
  ).toBe(403);
  await selectCompany(otherOrganization);
  await expect(main).toContainText(
    'Select the company and organization from the link',
  );
  await expect(gallery.getByRole('img', { name: altText })).toHaveCount(0);
  for (const path of [
    `${article}/management`,
    `${article}/substitutions`,
    `${article}/images`,
    media,
  ]) {
    expect(
      (
        await request(path, 'GET', undefined, {
          'x-erp4us-organization': otherOrganization,
        })
      ).status(),
    ).toBe(404);
  }
  await selectCompany(scope().organization);
  await expect(main.getByRole('heading', { name })).toBeVisible();
  await page.screenshot({
    path: join(
      fixturePath('PIM_ARTIFACTS'),
      'article-pim-reader-after-restart.png',
    ),
  });
});
