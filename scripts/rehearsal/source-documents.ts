import { createHash } from 'node:crypto';
import { readFileSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { expect, test, type Page } from '@playwright/test';
import { expectDatasheetDownload, motorDatasheet, uploadDatasheet } from './support/article-datasheet';
import { fillKeycloakLogin } from './support/preview-browser';
import { selectCompanyScope } from './support/workspace-preferences';
import { openSourceSearch } from './platform-source-workspace';

const origin = 'https://workspace.novamotion.localhost:14201';
const issuer = 'https://login.novamotion.localhost:9443/realms/erp4us-preview';
const root = '/v1/documents';
const read = 'documents.document.read';
const directoryRead = 'documents.directory.read';
const download = 'documents.version.read';
const upload = 'documents.upload';
const attach = 'master-data.article.rename';
const title = 'Servo motor PDF datasheet';
const maxBytes = 10 * 1024 * 1024;
const uuid = '[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}';
const overview = process.env.DOCUMENTS_OVERVIEW === '1';

function fixture(name: string) {
  const path = process.env[name];
  if (!path) throw new Error(`Missing ${name}`);
  return path;
}

function scope() {
  return JSON.parse(readFileSync(fixture('DOCUMENTS_SCOPE'), 'utf8')) as {
    tenant: string;
    organization: string;
    otherOrganization: string;
    otherTenant: string;
  };
}

test.beforeEach(async ({ page }) => {
  await page.context().route('**/*', (route) => {
    const target = new URL(route.request().url()).origin;
    return target === origin || target === new URL(issuer).origin ? route.continue() : route.abort();
  });
});

async function login(page: Page, user: 'production' | 'auditor', bookmark?: string) {
  const { tenant, organization } = scope();
  let session;
  try {
    const passwords = JSON.parse(readFileSync(join(fixture('ERP4US_IDENTITY_DIR'), 'credentials.json'), 'utf8'));
    await page.goto(bookmark ?? '/local-access');
    if (bookmark) {
      await page.getByRole('main').getByRole('link', { name: 'Workspace access', exact: true }).click();
    }
    const [auth, exchange, verified] = await Promise.all([
      page.waitForRequest((request) => request.url().startsWith(`${issuer}/protocol/openid-connect/auth?`)),
      page.waitForResponse(`${issuer}/protocol/openid-connect/token`),
      page.waitForResponse(`${origin}/v1/session`),
      fillKeycloakLogin(page, issuer, user, passwords[user]),
    ]);
    const params = new URL(auth.url()).searchParams;
    expect(params.get('redirect_uri')).toBe(`${origin}/auth/callback`);
    expect(params.get('code_challenge_method')).toBe('S256');
    expect(exchange.status()).toBe(200);
    session = verified;
  } catch {
    throw new Error(`Disposable HTTPS Keycloak login failed for ${user}`);
  }
  expect(session.status()).toBe(200);
  const { grants } = await session.json() as {
    grants: { tenant_id: string; organization_id: string; permissions: string[] }[];
  };
  const granted = grants.filter((grant) => grant.permissions.some((permission) => permission.startsWith('documents.')));
  expect(granted).toHaveLength(1);
  expect(granted[0]).toMatchObject({ tenant_id: tenant, organization_id: organization });
  const permissions = [read, download];
  if (overview) permissions.push(directoryRead);
  if (user === 'production') permissions.push(upload);
  expect(granted[0].permissions.filter((permission) => permission.startsWith('documents.')).sort())
    .toEqual(permissions.sort());
  expect(granted[0].permissions.includes(attach)).toBe(user === 'production');
  const authorization = await session.request().headerValue('authorization');
  if (!authorization?.startsWith('Bearer ')) throw new Error('Missing fixture bearer');
  await selectCompanyScope(page.getByLabel('Company and organization'), tenant, organization);
  return authorization;
}

async function status(page: Page, path: string, authorization: string, options: {
  tenant?: string;
  organization?: string;
  method?: string;
  oversized?: boolean;
} = {}) {
  const selected = scope();
  try {
    return await page.evaluate(async ({ path, authorization, tenant, organization, method, oversized, maxBytes }) => {
      const response = await fetch(path, {
        method,
        headers: {
          authorization, 'X-Erp4us-Tenant': tenant, 'X-Erp4us-Organization': organization,
          ...(oversized ? { 'Content-Type': 'application/pdf' } : {}),
        },
        body: oversized ? new Uint8Array(maxBytes + 1) : undefined,
        redirect: 'error',
        signal: AbortSignal.timeout(10_000),
      });
      await response.body?.cancel();
      return response.status;
    }, { path, authorization, maxBytes, ...selected, method: 'GET', ...options });
  } catch {
    throw new Error(`Same-origin Documents check failed: ${path}`);
  }
}

function capture(page: Page, name: string) {
  return page.screenshot({ path: join(fixture('DOCUMENTS_ARTIFACTS'), `${name}.png`) });
}

async function publish(page: Page, version: number, revision: string) {
  if (!overview) {
    await uploadDatasheet(page, revision, version === 1 ? title : undefined);
    await expect(page.getByText('PDF stored.', { exact: false })).toBeVisible();
  }
  const [released] = await Promise.all([
    page.waitForResponse((response) =>
      new RegExp(`^${root}/uploads/${uuid}/finalize$`).test(new URL(response.url()).pathname) &&
      response.request().method() === 'POST'),
    overview
      ? uploadDatasheet(page, revision, version === 1 ? title : undefined)
      : page.getByRole('button', { name: 'Publish version', exact: true }).press('Enter'),
  ]);
  expect(released.status()).toBe(201);
  if (overview) {
    await expect(page.getByText(version === 1
      ? 'Documents confirmed the publication.' : 'Documents confirmed the new version.')).toBeVisible();
    return;
  }
  await expect(page.getByText(`Documents confirmed publication: Version ${version}.`)).toBeVisible();
}

test('@publish the author opens the seeded motor from central search and publishes two immutable versions', async ({ page }) => {
  const authorization = await login(page, 'production');
  const modelCalls: string[] = [];
  page.on('request', (request) => {
    const { pathname } = new URL(request.url());
    if (/^\/v1\/(?:workspace\/goals|admin\/workspace-models)(?:\/|$)/.test(pathname)) modelCalls.push(pathname);
  });
  const goal = await openSourceSearch(page);
  await goal.fill('Find article named "Servo motor"');
  await goal.press('Enter');
  await page.getByRole('link', { name: 'MOTOR — Servo motor', exact: true }).press('Enter');
  const main = page.getByRole('main');
  await expect(main.getByRole('heading', { name: 'Servo motor', exact: true })).toBeVisible();
  if (overview) {
    await main.getByRole('navigation', { name: 'Article sections' })
      .getByRole('link', { name: 'Documents', exact: true }).click();
  }
  await expect(main.getByText(overview ? 'No documents for this record yet.' : 'No linked documents.')).toBeVisible();
  const article = new URL(page.url()).pathname.split('/').at(-1)!;
  expect(article).toMatch(new RegExp(`^${uuid}$`));
  expect(await status(page, `/v1/articles/${article}/document-attach-check`, authorization)).toBe(404);
  expect(await status(page, `${root}/categories`, authorization)).toBe(200);
  expect(await status(page, `${root}/categories`, authorization, { method: 'POST' })).toBe(405);

  await publish(page, 1, 'A');
  await publish(page, 2, 'B');
  await expect(main.getByRole('list', { name: 'Version history' }).getByRole('listitem')).toHaveCount(2);
  const bookmark = page.url();
  expect(new URL(bookmark).hash).toMatch(new RegExp(`^#document-${uuid}$`));
  writeFileSync(fixture('DOCUMENTS_BOOKMARK'), bookmark);
  await capture(page, 'author-versions');
  expect(modelCalls).toEqual([]);

  const directory = `${root}?entity_kind=article&entity_id=${article}`;
  const record = `${root}/${new URL(bookmark).hash.slice('#document-'.length)}`;
  for (const otherScope of [{ tenant: scope().otherTenant }, { organization: scope().otherOrganization }]) {
    for (const path of [root, directory, record]) {
      expect(await status(page, path, authorization, otherScope), `foreign scope: ${path}`).toBe(403);
    }
  }
  await selectCompanyScope(page.getByLabel('Company and organization'), scope().tenant, scope().otherOrganization);
  await expect(main.getByRole('heading', { name: title })).toHaveCount(0);
});

test('@readback a fresh reader reopens the linked Article and downloads both versions after restart', async ({ page }) => {
  const bookmark = readFileSync(fixture('DOCUMENTS_BOOKMARK'), 'utf8');
  const authorization = await login(page, 'auditor', bookmark);
  await expect(page).toHaveURL(bookmark);
  const main = page.getByRole('main');
  await expect(main.getByRole('heading', { name: title })).toBeVisible();
  await expect(main.getByRole('list', { name: 'Version history' }).getByRole('listitem')).toHaveCount(2);
  await expect(main.getByRole('button', { name: /Add PDF|Publish version|Add new version|Edit details/ })).toHaveCount(0);
  if (overview) {
    await main.getByRole('link', { name: 'Back to documents', exact: true }).click();
    await expect(main.getByRole('table', { name: 'Documents', exact: true })
      .getByRole('link', { name: title, exact: true })).toBeVisible();
    await capture(page, 'reader-article-panel');

    await page.getByRole('navigation', { name: 'Modules' })
      .getByRole('link', { name: 'Documents', exact: true }).click();
    const table = main.getByRole('table', { name: 'Documents in this organization' });
    const purchase = JSON.parse(readFileSync(fixture('DOCUMENTS_PURCHASE'), 'utf8')) as { number: string };
    const mail = table.getByRole('link', { name: `Original supplier confirmation — ${purchase.number}` });
    const pdf = table.getByRole('link', { name: `Synthetic supplier PDF — ${purchase.number}` });
    await expect(mail).toBeVisible();
    await expect(pdf).toBeVisible();
    const article = table.getByRole('link', { name: title, exact: true });
    await expect(article).toBeVisible();
    await capture(page, 'reader-documents-overview');

    const search = await openSourceSearch(page);
    await search.fill('motor-B');
    const [filtered] = await Promise.all([
      page.waitForResponse(response => {
        const url = new URL(response.url());
        return url.origin === origin && url.pathname === root && url.searchParams.get('q') === 'motor-B';
      }),
      search.press('Enter'),
    ]);
    expect(filtered.status()).toBe(200);
    await expect(page).toHaveURL(/\/documents\?(?:.*&)?q=motor-B(?:&|$)/);
    await expect(article).toBeVisible();
    await expect(mail).toHaveCount(0);
    await expect(pdf).toHaveCount(0);
    await article.click();
    const id = new URL(bookmark).hash.slice('#document-'.length);
    await expect(page).toHaveURL(new RegExp(`/documents/${id}\\?`));
    await expect(main.getByRole('heading', { name: title, exact: true, level: 1 })).toBeVisible();
    await expect(main.getByRole('link', { name: 'MOTOR · Servo motor', exact: true })).toBeVisible();
  }
  for (const [version, revision] of [[1, 'A'], [2, 'B']] as const) {
    const [redeemed] = await Promise.all([
      page.waitForResponse((response) => new RegExp(`^${origin}${root}/downloads/${uuid}$`).test(response.url())),
      expectDatasheetDownload(page, version, revision),
    ]);
    expect(redeemed.status()).toBe(200);
    expect(redeemed.headers()['x-document-sha256']).toBe(createHash('sha256').update(motorDatasheet(revision).buffer).digest('hex'));
    expect(redeemed.headers()['content-disposition']).toMatch(/^attachment\b/);
  }
  expect(await status(page, `${root}/uploads`, authorization, { method: 'POST' })).toBe(403);
  const content = `${root}/uploads/00000000-0000-4000-8000-000000000001/content`;
  expect(await status(page, content, authorization)).toBe(405);
  expect(await status(page, content, authorization, { method: 'PUT', oversized: true })).toBe(413);
  expect(page.context().pages()).toHaveLength(1);
  await capture(page, 'reader-after-restart');
});
