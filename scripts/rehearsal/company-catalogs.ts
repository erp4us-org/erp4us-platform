import { execFile } from 'node:child_process';
import { createHash, randomUUID } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { promisify } from 'node:util';
import { expect, test, type Locator, type Page, type Response } from '@playwright/test';
import { novaMotion } from './support/preview-browser';
import { historyId, runHistory, type OwnerRequestOptions } from './platform-company-history';
import { runLocatedHistory, type LocatedConfig } from './platform-located-history';
import {
  allocateInSourceWorkspace, settleInSourceWorkspace, verifyBomRoleDenial,
  verifyCompanySelector, verifySourceWorkspace,
} from './platform-source-workspace';

const exec = promisify(execFile);
const origin = process.env.ERP4US_CATALOG_WORKSPACE_ORIGIN ?? 'http://127.0.0.1:4200';
const issuer = process.env.ERP4US_CATALOG_ISSUER ?? 'https://127.0.0.1:9443/realms/erp4us-preview';
const articles = '/v1/articles';
const partners = '/v1/partners';
const goal = '/v1/workspace/goals';
const ownerSearch = `${articles}:search`;
const partnerSearch = `${partners}:search`;
const articleQuery = (text: string) => ({ text, mode: 'article_search_v1', allow_model: false });
type Company = {
  name: string; organization: string; slot: number; prefix: string;
  unit: string; catalog: string; families: string[]; customer: string; supplier: string;
  market: { country: string; currency: string; language: string };
};
type Article = { id: string; sku: string; name: string; revision: number };
const partnerRoles = ['customer', 'supplier'] as const;
type PartnerRole = typeof partnerRoles[number];
type Partner = {
  id: string; code: string; name: string; tenant_id: string; organization_id: string;
  roles: PartnerRole[]; revision: number;
  profile?: { currency: string };
};
type Match = Pick<Article, 'id' | 'sku' | 'name'>;
type PartnerMatch = Pick<Partner, 'id' | 'code' | 'name' | 'roles'>;
type PartnerSearchResult = { matches: PartnerMatch[]; truncated: boolean };
const partnerMatch = ({ id, code, name, roles }: Partner): PartnerMatch => ({ id, code, name, roles });
type Listing<T> = { items: T[]; next_after: string | null };
type Command = [string, ...string[]];
type QuotationOrder = Awaited<ReturnType<typeof runHistory>>['quotationOrder'];
type Run = {
  manifest: string; backend: string; compose: Command; total: number; seed: Command;
  customers: number; suppliers: number;
  development: 'quick' | 'rich' | null;
  procurement: string; quoteSamples: Record<string, string>;
  reference: { prefix: string; manufacturing: string; sales: string } | null;
  history: [orders: number, bomsPerCompany: number] | null;
  workspaceArtifacts?: string | null;
  isolatedSandbox?: boolean;
  combinedSalesDirectory?: boolean;
  located?: LocatedConfig | null;
  quotations?: number;
};

test.use({ ignoreHTTPSErrors: true }); // The disposable Preview certificate only.

async function signIn(page: Page, purpose: string, user: 'production' | 'auditor' = 'production') {
  const identity = process.env.ERP4US_IDENTITY_DIR;
  if (!identity) throw new Error('Missing disposable Preview identity directory');
  const authorizationEndpoint = `${issuer}/protocol/openid-connect/auth`;
  const tokenEndpoint = `${issuer}/protocol/openid-connect/token`;
  const callback = `${origin}/auth/callback`;
  const sessionEndpoint = `${origin}/v1/session`;
  const endpoint = (url: URL) => url.origin + url.pathname;
  const statuses = new Map<string, number>();
  const observe = (response: Response) => {
    const target = endpoint(new URL(response.url()));
    if ([authorizationEndpoint, tokenEndpoint, callback, sessionEndpoint].includes(target)) {
      statuses.set(target, response.status());
    }
  };
  let phase = 'open Workspace access';
  page.on('response', observe);
  try {
    const entry = await page.goto(`${origin}/local-access`);
    if (entry?.status() !== 200 || page.url() !== `${origin}/local-access`) {
      throw new Error('Unexpected Workspace access route');
    }
    phase = 'verify Keycloak authorization target';
    await Promise.all([
      page.waitForURL(url => endpoint(url) === authorizationEndpoint, { waitUntil: 'commit', timeout: 15_000 }),
      page.getByRole('button', { name: 'Sign in with Keycloak' }).click({ timeout: 15_000 }),
    ]);
    const authorization = new URL(page.url());
    if (authorization.searchParams.get('redirect_uri') !== callback ||
        authorization.searchParams.get('client_id') !== 'erp4us-workspace') {
      throw new Error('Unexpected Workspace OIDC client or redirect');
    }
    phase = 'fill disposable Keycloak form';
    const passwords = JSON.parse(readFileSync(`${identity}/credentials.json`, 'utf8'));
    await page.locator('#username').fill(user, { timeout: 10_000 });
    await page.locator('#password').fill(passwords[user], { timeout: 10_000 });
    phase = 'submit login and verify browser session';
    const [session] = await Promise.all([
      page.waitForResponse(response => response.url() === sessionEndpoint &&
        response.request().method() === 'GET', { timeout: 20_000 }),
      page.locator('#kc-login').click({ timeout: 15_000 }),
    ]);
    if (statuses.get(callback) !== 200 || statuses.get(tokenEndpoint) !== 200 || session.status() !== 200) {
      throw new Error('OIDC callback, token exchange or session did not succeed');
    }
    const bearer = await session.request().headerValue('authorization');
    if (!bearer?.startsWith('Bearer ')) throw new Error('Missing verified browser bearer');
    phase = 'verify signed-in Workspace';
    await expect(page).toHaveURL(`${origin}/`, { timeout: 20_000 });
    await expect(page.getByLabel('Company and organization')).toBeVisible({ timeout: 20_000 });
    return bearer;
  } catch {
    const status = (target: string) => statuses.get(target) ?? 'not observed';
    // Playwright errors can include credentials or callback queries. Report only fixed phases and statuses.
    throw new Error(`Disposable Keycloak login (${purpose}) failed at ${phase} `
      + `(authorize: ${status(authorizationEndpoint)}, callback: ${status(callback)}, `
      + `token: ${status(tokenEndpoint)}, session: ${status(sessionEndpoint)})`);
  } finally {
    page.off('response', observe);
  }
}

async function reopenWithSso(page: Page, href: string, navigate: () => Promise<unknown>, signedOut: Locator) {
  await navigate();
  await expect(signedOut).toBeVisible();
  try {
    const name = origin.startsWith('https:') ? 'Workspace access' : 'Local demo access';
    await page.getByRole('banner').getByRole('link', { name, exact: true }).click({ timeout: 15_000 });
    const [session] = await Promise.all([
      page.waitForRequest(`${origin}/v1/session`, { timeout: 15_000 }),
      page.getByRole('button', { name: 'Sign in with Keycloak' }).click({ timeout: 15_000 }),
    ]);
    const authorization = await session.headerValue('authorization');
    if (authorization?.startsWith('Bearer ')) {
      await expect(page).toHaveURL(`${origin}${href}`);
      return authorization;
    }
  } catch {
    throw new Error(`Disposable Keycloak sign-in failed to return to ${href}`);
  }
  throw new Error('Missing verified browser bearer after sign-in');
}

async function callOwner(page: Page, path: string, access: Record<string, string>, data?: object,
                         method = data ? 'POST' : 'GET') {
  try {
    return await page.request.fetch(path, {
      headers: access, method, data, maxRedirects: 0, timeout: 10_000,
    });
  } catch {
    throw new Error(`Catalog owner request failed: ${path.split('?')[0]}`);
  }
}

test('real OIDC: NovaMotion v2 company catalogs and Workspace search', async ({ page, browser }) => {
  test.setTimeout(900_000);
  const raw = process.env.ERP4US_COMPANY_CATALOGS;
  if (!raw) throw new Error('Missing isolated catalog rehearsal configuration');
  const run: Run = JSON.parse(raw);
  if (run.history && run.history[1] > 1) test.setTimeout(1_740_000);
  const { companies, tenant }: { companies: Company[]; tenant: string } =
    JSON.parse(readFileSync(run.manifest, 'utf8'));
  const [docker, ...compose] = run.compose;
  let bearer = await signIn(page, 'catalog entry');
  const headers = (company: Pick<Company, 'organization'>) => ({
    authorization: bearer,
    'x-erp4us-tenant': tenant,
    'x-erp4us-organization': company.organization,
  });
  const selector = page.getByLabel('Company and organization');
  const organizations = companies.map(company => company.organization);
  if (run.located) organizations.push(run.located.legacyOrganization);
  const scopeValues = await verifyCompanySelector(page, bearer, tenant, organizations);
  const defaultScope = await selector.inputValue();
  const companyCount = (total: number, index: number) =>
    Math.floor(total / companies.length) + Number(index < total % companies.length);

  const call = (path: string, access: Record<string, string>, data?: object) =>
    callOwner(page, path, access, data);

  async function read<T>(path: string, company: Company): Promise<T> {
    const response = await call(path, headers(company));
    expect(response.status(), path.split('?')[0]).toBe(200);
    const body = await response.json();
    await response.dispose();
    return body;
  }

  async function list<T>(path: string, company: Company, key: (row: T) => string, limit: number) {
    const rows: T[] = [];
    let after: string | null = null;
    for (let pageIndex = 0; pageIndex < 250; pageIndex++) {
      const query = new URLSearchParams({ limit: String(limit) });
      if (after !== null) query.set('after', after);
      const result: Listing<T> = await read(`${path}?${query}`, company);
      rows.push(...result.items);
      if (result.next_after === null) return rows;
      expect(result.items).toHaveLength(limit);
      expect(result.next_after).toBe(key(result.items[limit - 1]));
      expect(after === null || result.next_after > after, 'owner cursor must advance').toBe(true);
      after = result.next_after;
    }
    throw new Error(`Too many catalog pages: ${path}`);
  }

  async function snapshot() {
    const ids = new Set<string>();
    const observed = [];
    for (const [index, company] of companies.entries()) {
      const count = companyCount(run.total, index);
      const rows = await list<Article>(articles, company, row => row.sku, count <= 20 ? 7 : 50);
      expect(rows).toHaveLength(count);
      expect(rows.map(({ sku, name, revision }) => ({ sku, name, revision }))).toEqual(
        Array.from({ length: count }, (_, ordinal) => ({
          sku: `${company.prefix}-${String(ordinal + 1).padStart(5, '0')}`,
          name: `${company.families[ordinal % company.families.length]} — Series ${
            String(Math.floor(ordinal / company.families.length) + 1).padStart(3, '0')}`,
          revision: 1,
        })),
      );
      const directory = await list<Partner>(partners, company, row => row.code, 25);
      const ownScope = { tenant_id: tenant, organization_id: company.organization };
      const counts = { customer: companyCount(run.customers, index), supplier: companyCount(run.suppliers, index) };
      expect(directory).toHaveLength(counts.customer + counts.supplier);
      let offset = 0;
      for (const role of partnerRoles) {
        const code = `${company.prefix}-${role.toUpperCase()}`;
        for (const [ordinal, partner] of directory.slice(offset, offset + counts[role]).entries()) {
          expect(partner).toMatchObject({
            ...ownScope, roles: [role], revision: 1,
            ...(ordinal === 0 ? { code, name: company[role] } : {
              code: `${code}-${String(ordinal + 1).padStart(3, '0')}`,
              profile: {
                currency: company.market.currency, language: company.market.language,
                address: { country: company.market.country },
              },
            }),
          });
        }
        offset += counts[role];
      }
      const unitId = `7d57b066-f12b-8200-9000-${company.slot.toString(16).padStart(2, '0')}0200000001`;
      const unit = await read<{ id: string }>(`/v1/units/${unitId}`, company);
      expect(unit).toMatchObject({ ...ownScope, id: unitId, code: company.unit });
      const rolesPath = `${articles}/${rows[0].id}/unit-roles`;
      let roles = null;
      if (company.catalog === 'service') {
        expect(company.unit).toBe('H');
        expect((await call(rolesPath, headers(company))).status()).toBe(404);
      } else {
        roles = await read(rolesPath, company);
        expect(roles).toMatchObject({ ...ownScope, stock: { unit: company.unit, increment: '1' } });
      }
      for (const { id } of [...rows, ...directory, unit]) ids.add(id);
      const digest = createHash('sha256').update(JSON.stringify([rows, directory, unit, roles])).digest('hex');
      observed.push({ company: company.name, articles: rows.length, customers: counts.customer,
                       suppliers: counts.supplier, unit: company.unit, digest,
                       motors: run.workspaceArtifacts && company.prefix === 'NM2-AUT'
                         ? rows.filter(row => /\bmotor\b/i.test(row.name)) : [],
                       historyProducts: run.history ? rows.filter((_, index) => index % 4 === 1)
                         .slice(0, run.history[1]) : [],
                       sample: rows[0], referenceProduct: rows[1], last: rows.at(-1)!, directory });
    }
    expect(ids.size).toBe(run.total + run.customers + run.suppliers + companies.length);
    return observed;
  }

  const initial = await test.step('Count paginated owner catalogs in six verified scopes', snapshot);
  await test.step('Replay the owner seed and compare identities and catalog contents', async () => {
    const started = performance.now();
    try {
      const [program, ...args] = run.seed;
      await exec(program, args, { cwd: run.backend, timeout: 420_000 });
    } catch {
      throw new Error('NovaMotion v2 owner seed replay failed');
    }
    console.log(`NovaMotion v2 catalog replay (${run.total} Articles, ${run.customers} customers, ${
      run.suppliers} suppliers): ${Math.round(performance.now() - started)} ms Compose wall time`);
    expect(await snapshot()).toEqual(initial);
    console.log(`NovaMotion v2 verified: ${JSON.stringify(initial.map(
      ({ directory, historyProducts, motors, ...summary }) => summary))}`);
  });

  const input = page.getByRole('textbox', { name: 'What do you want to do?' });
  const submit = page.locator('#workspace-goal-entry form')
    .getByRole('button', { name: 'Continue', exact: true });
  const results = page.getByRole('region', { name: 'Search results' });
  const links = results.getByRole('link');
  const notice = page.locator('#workspace-goal-notice');

  async function selectCompany(company: Company) {
    await selector.selectOption({ value: scopeValues.get(company.organization)! });
    // The pinned Workspace resets its form in a scope-change effect.
    await expect(input, `Workspace input reset for ${company.name}`).toHaveValue('');
  }

  const observe = (method: string, path: string, query?: URLSearchParams) => page.waitForResponse(response => {
    const url = new URL(response.url());
    return url.origin === origin && url.pathname === path && response.request().method() === method
      && (!query || url.searchParams.toString() === query.toString());
  }, { timeout: 15_000 }).catch(error => {
    throw new Error(`Workspace did not observe ${method} ${path}`, { cause: error });
  });
  async function expectScope(response: Response, company: Company) {
    const request = response.request();
    const expected = headers(company);
    expect(await request.headerValue('x-erp4us-tenant')).toBe(expected['x-erp4us-tenant']);
    expect(await request.headerValue('x-erp4us-organization')).toBe(company.organization);
    expect((await request.headerValue('authorization')) === bearer).toBe(true);
  }

  async function expectPartnerDetail(
    target: Partner, company: Company, href: string, navigate: () => Promise<unknown>,
  ) {
    const [detail] = await Promise.all([
      observe('GET', `${partners}/${target.id}`),
      navigate(),
    ]);
    expect(detail.status()).toBe(200);
    await expectScope(detail, company);
    expect(await detail.json()).toEqual(target);
    await expect(page).toHaveURL(`${origin}${href}`);
    await expect(page.getByRole('heading', { name: target.name, exact: true })).toBeVisible();
    await expect(page.locator('dd').filter({ hasText: new RegExp(`^${company.market.currency}$`) })).toBeVisible();
  }

  function partnerHref(company: Company, role: PartnerRole, id?: string) {
    const query = new URLSearchParams({ tenant, organization: company.organization, role });
    return `${id ? `/partners/${id}` : '/partners'}?${query}`;
  }

  async function openPartner(link: Locator, target: Partner, company: Company, role: PartnerRole) {
    const href = partnerHref(company, role, target.id);
    await expect(link).toHaveAttribute('href', href);
    await expectPartnerDetail(target, company, href, () => link.click());
  }

  async function search(text: string, company: Company) {
    await input.fill(text);
    const started = performance.now();
    const [probe, response] = await Promise.all([
      observe('HEAD', goal),
      observe('POST', goal),
      submit.click(),
    ]);
    expect(probe.status()).toBe(204);
    expect(probe.headers()['x-erp4us-workspace-intent-contract']).toBe('read-v1');
    expect(await probe.request().headerValue('authorization') === null).toBe(true);
    expect(response.status()).toBe(200);
    expect(response.request().postDataJSON()).toEqual(articleQuery(text));
    await expectScope(response, company);
    return { body: await response.json(), started };
  }

  if (!run.workspaceArtifacts) await test.step('Search and open owner rows through Workspace in every company', async () => {
    const samples = [];
    for (const [index, company] of companies.entries()) {
      const { id, sku, name } = initial[index].last;
      await selectCompany(company);
      if (index > 0) {
        await expect(links).toHaveCount(0);
        const previous = initial[index - 1].last;
        const { body } = await search(previous.sku, company);
        expect(body).toMatchObject({ source: 'deterministic', evidence: ownerSearch });
        if (body.kind === 'no_match') {
          await expect(notice).toContainText('No matching Articles in this organization.');
        } else {
          // A common SKU token can exhaust an owner search lane at scale.
          expect(body).toMatchObject({ kind: 'answer', data: { matches: [], truncated: true } });
          await expect(notice).toContainText('Search results may be incomplete.');
        }
        await expect(links).toHaveCount(0);
        expect((await call(`${articles}/${previous.id}`, headers(company))).status()).toBe(404);
      }
      const { body, started } = await search(sku, company);
      expect(body).toMatchObject({
        kind: 'answer', source: 'deterministic', evidence: ownerSearch,
      });
      const matches: Match[] = body.data.matches;
      // Fuzzy SKU neighbors can also match; the binary exact hit must win.
      expect(matches[0]).toMatchObject({ id, sku, name });
      expect(matches.length).toBeLessThanOrEqual(10);
      expect(matches.every(row => row.sku.startsWith(`${company.prefix}-`))).toBe(true);
      await expect(links).toHaveText(matches.map(row => `${row.sku} — ${row.name}`));
      samples.push({ company: company.name, articles: initial[index].articles, sku,
                     ms: Math.round(performance.now() - started) });
      const path = `${articles}/${id}`;
      const scopeQuery = new URLSearchParams({ tenant, organization: company.organization });
      const href = `/products/${id}?${scopeQuery}`;
      await expect(links.first()).toHaveAttribute('href', href);
      const [detail] = await Promise.all([observe('GET', path), links.first().click()]);
      expect(detail.status()).toBe(200);
      await expectScope(detail, company);
      expect(await detail.json()).toMatchObject({ id, sku, name, tenant_id: tenant,
                                                  organization_id: company.organization });
      await expect(page).toHaveURL(`${origin}${href}`);
      await expect(page.locator('dl.entity-details').getByText(name, { exact: true })).toBeVisible();
      await page.locator('header a.brand').click();
      await expect(page).toHaveURL(`${origin}/`);
    }
    console.log(`Workspace v2 (${run.total} total Articles), submit to rendered result (ms): ${JSON.stringify(samples)}`);
  });

  if (!run.workspaceArtifacts) await test.step('Exercise the bounded prefix and typo search against the real Automation catalog', async () => {
    const company = companies[0];
    await selectCompany(company);
    for (const text of [company.prefix, 'washdown convyeors']) {
      const { body, started } = await search(text, company);
      expect(body).toMatchObject({ kind: 'answer', source: 'deterministic', evidence: ownerSearch });
      const matches: Match[] = body.data.matches;
      expect(matches.length).toBeGreaterThan(0);
      expect(matches.length).toBeLessThanOrEqual(10);
      expect(matches.every(row => row.sku.startsWith(`${company.prefix}-`))).toBe(true);
      if (text === company.prefix && initial[0].articles > 10) {
        expect(body.data.truncated).toBe(true);
        expect(matches).toHaveLength(10);
      }
      await expect(links).toHaveText(matches.map(row => `${row.sku} — ${row.name}`));
      console.log(`Workspace v2 query ${JSON.stringify(text)} (${run.total} total Articles): ${
        Math.round(performance.now() - started)} ms submit to rendered results`);
    }
    const services = companies.find(candidate => candidate.catalog === 'service');
    if (!services) throw new Error('Missing service-only company in owner manifest');
    await selectCompany(services);
    await expect(links).toHaveCount(0);
    await expect(notice).toContainText('Access changed. Search again in the current organization.');
  });

  if (!run.workspaceArtifacts) await test.step('Deny a foreign tenant and an ungranted organization at Registry and Master Data', async () => {
    const { id, sku } = initial[0].sample;
    for (const access of [
      { ...headers(companies[0]), 'x-erp4us-tenant': 'a260610d-ebcf-4bb7-b871-9d221ace30a8' },
      { ...headers(companies[0]), 'x-erp4us-organization': novaMotion['x-erp4us-organization'] },
    ]) {
      expect((await call(goal, access, articleQuery(sku))).status()).toBe(403);
      expect((await call(ownerSearch, access, { query: sku })).status()).toBe(403);
      expect((await call(`${articles}/${id}`, access)).status()).toBe(403);
      expect((await call(`${partners}?role=customer&limit=25`, access)).status()).toBe(403);
      const partner = initial[0].directory.find(row => row.roles.includes('customer'))!;
      expect((await call(partnerSearch, access, { query: partner.code, role: 'customer', limit: 10 }))
        .status()).toBe(403);
      expect((await call(goal, access, { text: `Find customer ${partner.code}`, allow_model: false }))
        .status()).toBe(403);
      expect((await call(`${partners}/${partner.id}`, access)).status()).toBe(403);
    }
  });

  if (run.development && !run.workspaceArtifacts) {
    await test.step('Find bilingual motor descriptions in the development catalog', async () => {
      for (const prefix of ['NM2-AUT', 'NM2-USA']) {
        const company = companies.find(candidate => candidate.prefix === prefix)!;
        await selectCompany(company);
        const { body, started } = await search('motor', company);
        expect(body).toMatchObject({ kind: 'answer', source: 'deterministic', evidence: ownerSearch });
        const matches: Match[] = body.data.matches;
        expect(matches).not.toHaveLength(0);
        expect(matches.length).toBeLessThanOrEqual(10);
        expect(matches.every(row => row.sku.startsWith(`${prefix}-`))).toBe(true);
        const sku = `${prefix}-00003`;
        const target = matches.find(row => row.sku === sku)!;
        expect(target).toMatchObject({ name: `${company.families[2]} — Series 001` });
        await expect(links).toHaveText(matches.map(row => `${row.sku} — ${row.name}`));
        console.log(`${prefix}: motor search to visible results at ${run.total} total Articles: `
          + `${Math.round(performance.now() - started)} ms`);
        const detail = await read<Article>(`${articles}/${target.id}`, company);
        expect(detail).toMatchObject(target);
      }
    });
  }

  if (!run.workspaceArtifacts) await test.step('Browse and search partners and reopen stable scoped partner links', async () => {
    const pageSize = 25;
    const searchTarget = (rows: Partner[]) => rows[Math.min(pageSize, rows.length - 1)];
    const roleSelect = page.getByLabel('Role', { exact: true });
    const field = page.getByRole('searchbox', { name: 'Partner code or name' });
    const partnerLinks = page.getByRole('table').getByRole('link');
    const status = page.getByRole('main').getByRole('status');
    const searchButton = page.getByRole('button', { name: 'Search partners', exact: true });
    const incomplete = 'Results are incomplete. Refine the code or name to narrow the search.';
    const selectLinkedScope = 'Select the company and organization from the link in the Workspace header to open this record.';
    const samples = [];
    const partnerRequests: string[] = [];
    page.on('request', request => {
      const { origin: requestOrigin, pathname, search } = new URL(request.url());
      if (requestOrigin === origin && (pathname === partners
        || pathname.startsWith(`${partners}/`) || pathname.startsWith(`${partners}:`))) {
        partnerRequests.push(`${request.method()} ${pathname}${search}`);
      }
    });

    async function expectFirstPage(
      company: Company, role: PartnerRole, rows: Partner[], navigate: () => Promise<unknown>,
    ) {
      const query = new URLSearchParams({ limit: String(pageSize), role });
      const [response] = await Promise.all([observe('GET', partners, query), navigate()]);
      expect(response.status()).toBe(200);
      await expectScope(response, company);
      const items = rows.slice(0, pageSize);
      expect(await response.json()).toEqual({
        items, next_after: rows.length > pageSize ? items.at(-1)!.code : null,
      });
      await expect(page).toHaveURL(`${origin}${partnerHref(company, role)}`);
      await expect(roleSelect).toHaveValue(role);
      await expect(partnerLinks).toHaveText(items.map(row => row.code));
    }

    async function returnToFirstPage(
      company: Company, role: PartnerRole, rows: Partner[], navigate: () => Promise<unknown>,
    ) {
      const start = partnerRequests.length;
      await expectFirstPage(company, role, rows, navigate);
      await expect(field).toHaveValue('');
      await expect(page.getByRole('button', { name: 'Previous page' })).toBeDisabled();
      expect(partnerRequests.slice(start)).toEqual([`GET ${partners}?limit=${pageSize}&role=${role}`]);
    }

    async function openClassicCatalog() {
      await page.getByRole('link', { name: 'Master data', exact: true }).click();
      await page.getByRole('link', { name: 'Business partners', exact: true }).click();
    }

    async function lookup(text: string, role: PartnerRole, company: Company, entry: 'workspace' | 'catalog') {
      const workspace = entry === 'workspace';
      await (workspace ? input : field).fill(workspace ? `Find ${role} ${text}` : text);
      const started = performance.now();
      const [response] = await Promise.all([
        observe('POST', partnerSearch),
        (workspace ? submit : searchButton).click(),
      ]);
      expect(response.status()).toBe(200);
      await expectScope(response, company);
      expect(response.request().postDataJSON()).toEqual({ query: text, role, limit: 10 });
      const body: PartnerSearchResult = await response.json();
      await expect(page).toHaveURL(`${origin}${partnerHref(company, role)}`);
      await expect(roleSelect).toHaveValue(role);
      const complete = body.matches.length
        ? 'Matching partners are shown below.' : 'No matching partners in this role and organization.';
      await expect(status).toHaveText(body.truncated ? incomplete : complete);
      await expect(partnerLinks).toHaveText(body.matches.map(row => row.code));
      await expect(page.getByRole('button', { name: 'Next page' })).toHaveCount(0);
      return { body, ms: Math.round(performance.now() - started) };
    }

    for (const [index, role] of partnerRoles.entries()) {
      const company = companies[index];
      const otherCompany = companies[1 - index];
      const otherRole = partnerRoles[1 - index];
      await selectCompany(company);
      const rows = initial[index].directory.filter(row => row.roles.includes(role));
      const target = searchTarget(rows);
      const targetOnFirstPage = Number(rows.length <= pageSize);
      const text = target.code.toLowerCase();
      const targetLink = page.getByRole('table').getByRole('link', { name: target.code, exact: true });
      await input.fill(`Browse ${role}s`);
      await expectFirstPage(company, role, rows, () => submit.click());
      await expect(targetLink).toHaveCount(targetOnFirstPage);

      const workspace = await lookup(text, role, company, 'workspace');
      expect(workspace.body).toEqual({ matches: [partnerMatch(target)], truncated: false });
      await openPartner(targetLink, target, company, role);
      await returnToFirstPage(company, role, rows, () => page.goBack());
      await expect(targetLink).toHaveCount(targetOnFirstPage);

      await openClassicCatalog();
      await expectFirstPage(company, role, rows, () => roleSelect.selectOption(role));
      await expect(targetLink).toHaveCount(targetOnFirstPage);
      const catalog = await lookup(text, role, company, 'catalog');
      expect(catalog.body).toEqual(workspace.body);
      await openPartner(targetLink, target, company, role);
      let nameMs: number | undefined;
      if (run.development) {
        await returnToFirstPage(company, role, rows, () => page.goBack());
        const found = await lookup(target.name, role, company, 'catalog');
        expect(found.body.matches[0]).toEqual(partnerMatch(target));
        expect(found.body.matches.length).toBeLessThanOrEqual(10);
        await openPartner(targetLink, target, company, role);
        nameMs = found.ms;
      }
      samples.push({ company: company.name, role, code: target.code,
                      workspaceMs: workspace.ms, catalogMs: catalog.ms, nameMs });

      const breadcrumb = page.getByRole('navigation', { name: 'Breadcrumbs' })
        .getByRole('link', { name: 'Business partners', exact: true });
      await expect(breadcrumb).toHaveAttribute('href', partnerHref(company, role));
      await returnToFirstPage(company, role, rows, () => breadcrumb.click());
      const nextPage = page.getByRole('button', { name: 'Next page' });
      if (rows.length > pageSize) {
        const query = new URLSearchParams({ limit: String(pageSize), role, after: rows[pageSize - 1].code });
        const [next] = await Promise.all([observe('GET', partners, query), nextPage.click()]);
        expect(next.status()).toBe(200);
        await expectScope(next, company);
        const secondPage: Listing<Partner> = await next.json();
        const expected = rows.slice(pageSize, 2 * pageSize);
        expect(secondPage).toEqual({
          items: expected, next_after: rows.length > 2 * pageSize ? expected.at(-1)!.code : null,
        });
        await expect(partnerLinks).toHaveText(expected.map(row => row.code));
        await expect(page).toHaveURL(`${origin}${partnerHref(company, role)}`);
        await openPartner(targetLink, target, company, role);
        await returnToFirstPage(company, role, rows, () => page.goBack());
      } else {
        await expect(nextPage).toBeDisabled();
      }

      // The gateway's model-off read agrees with both browser entry points.
      const gateway = await call(goal, headers(company), { text: `Find ${role} ${text}`, allow_model: false });
      expect(gateway.status()).toBe(200);
      expect(await gateway.json()).toEqual({
        kind: 'answer', source: 'deterministic', evidence: partnerSearch, data: workspace.body,
      });

      await roleSelect.selectOption(otherRole);
      const wrongRole = await lookup(text, otherRole, company, 'catalog');
      expect(wrongRole.body).toEqual({ matches: [], truncated: false });

      const prefix = `${company.prefix}-${role.toUpperCase()}`;
      const broad = await lookup(prefix, role, company, 'workspace');
      expect(broad.body).toEqual({
        matches: rows.slice(0, 10).map(partnerMatch), truncated: rows.length > 10,
      });
      // The old scoped URL stays blocked after switching companies. A new
      // catalog visit through the classic entry uses the newly selected scope.
      const start = partnerRequests.length;
      await selectCompany(otherCompany);
      await expect(status).toHaveText(selectLinkedScope);
      await expect(partnerLinks).toHaveCount(0);
      expect(partnerRequests.slice(start)).toEqual([]);
      const [fresh] = await Promise.all([
        observe('GET', partners, new URLSearchParams({ limit: String(pageSize) })),
        openClassicCatalog(),
      ]);
      expect(fresh.status()).toBe(200);
      await expectScope(fresh, otherCompany);
      await expect(field).toHaveValue('');
      await expect(roleSelect).toHaveValue('');
      await expect(page.getByText(incomplete, { exact: true })).toHaveCount(0);
      await expect(partnerLinks).toHaveText(initial[1 - index].directory.slice(0, pageSize).map(row => row.code));
      const foreign = await lookup(text, role, otherCompany, 'workspace');
      expect(foreign.body).toEqual({ matches: [], truncated: false });
      expect((await call(`${partners}/${target.id}`, headers(otherCompany))).status()).toBe(404);
      await page.locator('header a.brand').click();
      await expect(page).toHaveURL(`${origin}/`);
    }

    // Both companies are granted. Use a bookmark outside the default
    // selection to prove that even a granted link cannot change scope itself.
    const index = Number(defaultScope === scopeValues.get(companies[0].organization));
    const company = companies[index];
    const role = partnerRoles[index];
    const rows = initial[index].directory.filter(row => row.roles.includes(role));
    const target = searchTarget(rows);
    const detailHref = partnerHref(company, role, target.id);
    const heading = page.getByRole('heading', { name: target.name, exact: true });
    const signedOut = status.and(page.getByText('Sign in to browse business partners in your organization.', {
      exact: true,
    }));
    for (const navigate of [() => page.goto(`${origin}${detailHref}`), () => page.reload()]) {
      const start = partnerRequests.length;
      bearer = await reopenWithSso(page, detailHref, navigate, signedOut);
      await expect(selector).toHaveValue(defaultScope);
      await expect(status).toHaveText(selectLinkedScope);
      await expect(heading).toHaveCount(0);
      expect(partnerRequests.slice(start)).toEqual([]);
      await expectPartnerDetail(target, company, detailHref, () => selectCompany(company));
      expect(partnerRequests.slice(start)).toEqual([`GET ${partners}/${target.id}`]);
    }

    const start = partnerRequests.length;
    const catalogHref = partnerHref(company, role);
    bearer = await reopenWithSso(page, catalogHref, () => page.goto(`${origin}${catalogHref}`), signedOut);
    await expect(selector).toHaveValue(defaultScope);
    await expect(status).toHaveText(selectLinkedScope);
    await expect(partnerLinks).toHaveCount(0);
    expect(partnerRequests.slice(start)).toEqual([]);
    await returnToFirstPage(company, role, rows, () => selectCompany(company));
    console.log(`NovaMotion v2 partner search, submit to rendered result (ms): ${JSON.stringify(samples)}`);
  });

  async function readQuoteSamples() {
    const goods = companies.filter(company => company.catalog === 'goods');
    const services = companies.find(company => company.catalog === 'service');
    if (!services) throw new Error('Missing service-only company in owner manifest');
    expect(Object.keys(run.quoteSamples).sort()).toEqual(goods.map(company => company.organization).sort());
    const receipts = [];
    for (const [index, company] of goods.entries()) {
      const id = run.quoteSamples[company.organization];
      const path = `${run.procurement}/v1/procurement/supplier-quote-drafts/${id}/configured-units`;
      const response = await call(path, headers(company));
      expect(response.status()).toBe(200);
      const catalog = initial[companies.indexOf(company)];
      const supplier = catalog.directory.find(row => row.code === `${company.prefix}-SUPPLIER`)!;
      const receipt = await response.json();
      expect(receipt).toMatchObject({
        draft_id: id, status: 'draft',
        calculation: {
          terms: {
            quote_reference: `${company.prefix}-Q-00001`,
            article_id: catalog.sample.id, supplier_id: supplier.id,
          },
          supplier: { id: supplier.id, code: supplier.code, name: supplier.name },
        },
      });
      receipts.push(receipt);
      await response.dispose();
      expect((await call(path, headers(goods[(index + 1) % goods.length]))).status()).toBe(404);
      expect((await call(path, headers(services))).status()).toBe(403);
    }
    return receipts;
  }
  const receipts = await test.step('Read the saved quote sample with real OIDC only in the owning goods company',
    readQuoteSamples);

  if (run.development) {
    await test.step('Restart both catalog owners and compare retained catalog and quote receipts', async () => {
      const owners = ['master-data', 'procurement'];
      try {
        const options = { cwd: run.backend, timeout: 120_000 };
        await exec(docker, [...compose, 'restart', ...owners], options);
        await exec(docker, [...compose, 'up', '--no-build', '--wait', '--wait-timeout', '90', ...owners], options);
      } catch {
        throw new Error('Restart or readiness failed for the disposable catalog owners');
      }
      expect(await snapshot()).toEqual(initial);
      expect(await readQuoteSamples()).toEqual(receipts);
    });
  }

  let quotationOrder: QuotationOrder = null;
  if (run.reference) {
    const { prefix, manufacturing, sales } = run.reference;
    await test.step('Author the Automation BOM and verify the priced Sales order lifecycle', async () => {
      const index = companies.findIndex(company => company.prefix === prefix);
      const company = companies[index];
      const other = companies.find(company => company.prefix === (run.history ? 'NM2-SVC' : 'NM2-TIM'));
      const catalog = initial[index];
      const product = catalog?.referenceProduct;
      const component = catalog?.sample; // Also used by the verified Procurement quote sample.
      const customer = catalog?.directory.find(row => row.code === `${prefix}-CUSTOMER-002`);
      if (!company || company.catalog !== 'goods' || !other || !product || !component || !customer) {
        throw new Error('Missing seeded Automation reference inputs');
      }
      expect(company.unit).toBe('EA');
      expect(customer).toMatchObject({ roles: ['customer'], profile: { currency: 'EUR' } });
      expect(await read(`${articles}/${product.id}/unit-roles`, company))
        .toMatchObject({ stock: { unit: 'EA', increment: '1' } });

      for (const owner of [manufacturing, sales]) {
        await expect.poll(async () => {
          try {
            const response = await page.request.get(`${owner}/health/ready`, {
              timeout: 2_000, maxRedirects: 0,
            });
            const status = response.status();
            await response.dispose();
            return status;
          } catch {
            return 0;
          }
        }, { message: `Owner readiness: ${owner}`, timeout: 30_000 }).toBe(204);
      }

      const access = headers(company);
      const foreign = headers(other);
      const boms = `${manufacturing}/v1/manufacturing/bom-revisions`;
      const revision = 'A';
      const pin = { sku: component.sku, pieces: 2 };
      const bom = { sku: product.sku, revision, components: [pin] };
      const detail = `${boms}/${product.sku}/${revision}`;
      expect((await call(boms, foreign, bom)).status()).toBe(403);
      const created = await call(boms, access, bom);
      expect(created.status()).toBe(201);
      const expected = {
        ...bom, article_id: product.id, name: product.name,
        components: [{ ...pin, revision: null, article_id: component.id, name: component.name }],
      };
      expect(await created.json()).toEqual(expected);
      expect((await call(boms, access, bom)).status()).toBe(409);
      expect(await read(detail, company)).toEqual(expected);
      expect((await call(detail, foreign)).status()).toBe(403);

      const requirements = await call(`${manufacturing}/v1/manufacturing/requirements:preview`, access, {
        sku: product.sku, revision, pieces: '3',
      });
      expect(requirements.status()).toBe(200);
      const originalRequirements = await requirements.json();
      expect(originalRequirements).toMatchObject({
        materials: [{ sku: component.sku, name: component.name, pieces: '6', unit: 'EA' }],
      });
      // The authored BOM supplies requirements but never adds a priced Sales product.
      expect(await read(`${manufacturing}/v1/manufacturing/products`, company)).toEqual([]);
      const orders = `${sales}/v1/sales/orders`;
      const draft = { id: run.history ? historyId(company.organization, 'order', 1) : randomUUID(),
                      customer_id: customer.id, sku: product.sku,
                      product_revision: revision, pieces: '3' };
      expect((await call(orders, foreign, draft)).status()).toBe(403);
      expect((await call(orders, access, draft)).status()).toBe(422);
      const orderDetail = `${orders}/${draft.id}`;
      expect((await call(orderDetail, access)).status()).toBe(404);

      const seedPrice = async () => {
        try {
          await exec(docker, [...compose, 'run', '--rm', '-T', '--no-deps',
            '-e', `ERP4US_SEED_TENANT=${tenant}`, '-e', `ERP4US_SEED_ORGANIZATION=${company.organization}`,
            'manufacturing-seed', 'seed-preview-automation-product',
          ], { cwd: run.backend, timeout: 40_000 });
        } catch {
          throw new Error('Manufacturing Automation priced-product seed failed');
        }
      };
      await seedPrice();
      const products = `${manufacturing}/v1/manufacturing/products`;
      const priced = [{ sku: product.sku, revision, name: product.name, price_eur: '1290.00' }];
      expect(await read(products, company)).toEqual(priced);
      expect((await call(products, foreign)).status()).toBe(403);

      const order = await call(orders, access, draft);
      expect(order.status()).toBe(201);
      const saved = await order.json();
      expect(saved).toMatchObject({
        id: draft.id, status: 'draft', revision: 1,
        customer: {
          id: customer.id, revision: customer.revision, code: customer.code,
          name: customer.name, profile: customer.profile,
        },
        currency: 'EUR', total: '3870.00',
        line: {
          sku: product.sku, product_revision: revision, name: product.name,
          pieces: '3', unit: 'EA', unit_price: '1290.00',
        },
      });

      await seedPrice();
      expect(await read(products, company)).toEqual(priced);
      expect(await read(detail, company)).toEqual(expected);
      const replay = await call(orders, access, draft);
      expect(replay.status()).toBe(200);
      expect(await replay.json()).toEqual(saved);
      expect((await call(orders, access, { ...draft, pieces: '4' })).status()).toBe(409);
      expect((await call(orders, foreign, draft)).status()).toBe(403);
      expect((await call(orderDetail, foreign)).status()).toBe(403);
      expect(await read(orderDetail, company)).toEqual(saved);

      const confirmationPath = `${orderDetail}/confirmation`;
      const confirmation = {
        command_id: run.history ? historyId(company.organization, 'confirmation', 1) : randomUUID(),
        expected_revision: 1,
      };
      expect((await call(confirmationPath, foreign, confirmation)).status()).toBe(403);
      const accepted = await call(confirmationPath, access, confirmation);
      expect(accepted.status(), 'Sales confirmation of the Automation draft').toBe(200);
      const confirmed = await accepted.json();
      expect(confirmed).toEqual({
        ...saved, revision: 2, status: 'confirmed',
        confirmed_at: expect.any(String),
        confirmation_event_id: expect.stringMatching(/^[0-9a-f-]{36}$/),
      });
      const repeated = await call(confirmationPath, access, confirmation);
      expect(repeated.status()).toBe(200);
      expect(await repeated.json()).toEqual(confirmed);
      expect((await call(confirmationPath, access, { ...confirmation, command_id: randomUUID() })).status())
        .toBe(409);
      expect(await read(orderDetail, company)).toEqual(confirmed);
      expect(await read(orders, company)).toEqual({ items: [confirmed], next_after: null });
      expect((await call(orderDetail, foreign)).status()).toBe(403);

      const demand = {
        sku: confirmed.line.sku, revision: confirmed.line.product_revision, pieces: confirmed.line.pieces,
      };
      const preview = `${manufacturing}/v1/manufacturing/requirements:preview`;
      expect((await call(preview, foreign, demand)).status()).toBe(403);
      const planned = await call(preview, access, demand);
      expect(planned.status(), 'Manufacturing requirements for the confirmed Automation line').toBe(200);
      expect(await planned.json()).toEqual(originalRequirements);
      console.log(`NovaMotion v2 ${prefix}: confirmed ${product.sku}/${revision} × 3 at EUR 1290.00/EA; `
        + `Manufacturing previews 6 EA of ${component.sku}.`);
    });

    if (run.history) {
      const [orders, bomsPerCompany] = run.history;
      let refreshAfter = 0;
      const sources = companies.flatMap((company, index) => {
        if (company.catalog !== 'goods') return [];
        return [{
          ...company, component: initial[index].sample, outputs: initial[index].historyProducts,
          customers: initial[index].directory.filter(partner =>
            partner.roles.includes('customer') && partner.profile?.currency === 'EUR'),
          supplier: initial[index].directory.find(partner => partner.code === `${company.prefix}-SUPPLIER`)!,
        }];
      });
      async function request<T>(
        path: string, scope: Pick<Company, 'organization'>, statuses: number[], data?: object,
        { wrongTenant = false, method }: OwnerRequestOptions = {},
      ): Promise<T> {
        if (performance.now() > refreshAfter) {
          const session = await browser.newContext({ baseURL: origin, ignoreHTTPSErrors: true });
          try {
            bearer = await signIn(await session.newPage(), 'history bearer renewal');
            // Stay well within the pinned Preview realm's 15-minute bearer lifetime.
            refreshAfter = performance.now() + 10 * 60_000;
          } finally {
            await session.close();
          }
        }
        const access = headers(scope);
        if (wrongTenant) access['x-erp4us-tenant'] = historyId(tenant, 'foreign-tenant', 1);
        const verb = method ?? (data ? 'POST' : 'GET');
        const response = await callOwner(page, path, access, data, verb);
        try {
          expect(statuses, `${verb} ${path.split('?')[0]}`).toContain(response.status());
          return response.ok() ? await response.json() as T : undefined as T;
        } finally {
          await response.dispose();
        }
      }
      async function restart(owners: string[]) {
        const options = { cwd: run.backend, timeout: 120_000 };
        try {
          await exec(docker, [...compose, 'restart', ...owners], options);
          await exec(docker, [...compose, 'up', '--no-build', '--wait', '--wait-timeout', '90', ...owners], options);
        } catch {
          throw new Error('Restart or readiness failed for the disposable history owners');
        }
      }
      const history = await runHistory({
        orders, bomsPerCompany, sources, endpoints: { manufacturing, sales, procurement: run.procurement },
        request, restart: () => restart(['manufacturing', 'sales', 'procurement']),
        numbered: Boolean(run.workspaceArtifacts),
        quotations: run.quotations ?? 0,
      });
      quotationOrder = history.quotationOrder;
      if (run.located && run.workspaceArtifacts) {
        const located = run.located;
        const artifacts = run.workspaceArtifacts;
        const inWorkspace = async <T>(journey: string, verify: (workspace: Page, bearer: string) => Promise<T>) => {
          const context = await browser.newContext({ baseURL: origin, ignoreHTTPSErrors: true });
          try {
            const workspace = await context.newPage();
            return await verify(workspace, await signIn(workspace, journey));
          } finally {
            await context.close();
          }
        };
        await test.step('Reconcile scoped admissions and settlements with Sales, stock, and journal readback', () =>
          runLocatedHistory(located, {
            automation: sources[0], neighbor: sources[1], sales, automationOrders: history.orders, request,
            restart: () => restart(['inventory', 'sales']),
            allocateInWorkspace: (order, number, warehouse, command) =>
              inWorkspace('warehouse allocation', (workspace, bearer) => allocateInSourceWorkspace(workspace, {
                bearer, tenant, organizations, artifacts, order, number, command,
                organization: located.legacyOrganization, warehouseCode: warehouse.code,
              })),
            settleInWorkspace: (order, number, intent) =>
              inWorkspace('warehouse settlement', (workspace, bearer) => settleInSourceWorkspace(workspace, {
                bearer, tenant, organizations, artifacts, order, number, intent, organization: located.legacyOrganization,
              })),
          }));
      }
    }
  }

  if (run.workspaceArtifacts) {
    if (!run.located) throw new Error('Missing legacy NovaMotion scope for the source Workspace');
    if (!quotationOrder) throw new Error('Missing converted quotation order for Workspace readback');
    const [company, neighbor] = companies;
    const context = await browser.newContext({ baseURL: origin, ignoreHTTPSErrors: true });
    try {
      const workspace = await context.newPage();
      const authorization = await signIn(workspace, 'fresh Workspace after owner restart');
      await verifySourceWorkspace(workspace, {
        bearer: authorization, tenant, company, neighbor, organizations,
        legacyOrganization: run.located.legacyOrganization,
        motors: initial[0].motors, rich: run.development === 'rich',
        partners: initial[0].directory, artifacts: run.workspaceArtifacts, quotationOrder,
        combinedSalesDirectory: run.combinedSalesDirectory ?? false,
      });
    } finally {
      await context.close();
    }
    const auditor = await browser.newContext({ baseURL: origin, ignoreHTTPSErrors: true });
    try {
      const workspace = await auditor.newPage();
      const authorization = await signIn(workspace, 'Article reader without Manufacturing access', 'auditor');
      await verifyBomRoleDenial(workspace, authorization, tenant, run.located.legacyOrganization);
    } finally {
      await auditor.close();
    }
  }

  const options = { cwd: run.backend, timeout: 15_000 };
  const { stdout: services } = await exec(docker, [...compose, 'ps', '--services', '--status', 'running'], options);
  const expectedServices = ['master-data', 'mongo', 'preview-identity', 'procurement'];
  if (run.reference) expectedServices.push('manufacturing', 'sales');
  if (run.located) expectedServices.push('inventory');
  if (run.isolatedSandbox) expectedServices.push('sandbox-access');
  expect(services.trim().split('\n').sort()).toEqual(expectedServices.sort());
  try {
    const { stdout } = await exec(docker, [...compose, 'ps', '-q', '--status', 'running'], options);
    const ids = stdout.trim().split('\n');
    if (!ids.every(id => /^[a-f0-9]{12,64}$/.test(id))) throw new Error('Missing running catalog services');
    const sample = await exec(docker, [
      'stats', '--no-stream', '--format', '{{.Name}}: CPU {{.CPUPerc}}, memory {{.MemUsage}}', ...ids,
    ], options);
    console.log(`NovaMotion v2 running-container resource snapshot:\n${sample.stdout.trim()}`);
  } catch {
    console.log('NovaMotion v2 resource snapshot unavailable (project process list or Docker stats failed)');
  }
});

test('real HTTPS OIDC: reopen the owner-saved manual purchase draft bookmark', async ({ page }) => {
  test.setTimeout(120_000);
  const raw = process.env.ERP4US_MANUAL_DRAFT_BOOKMARK;
  if (!raw) throw new Error('Missing isolated manual draft rehearsal configuration');
  const { manifest, procurement, prefix }: { manifest: string; procurement: string; prefix: string } =
    JSON.parse(raw);
  const { companies, tenant }: { companies: Company[]; tenant: string } =
    JSON.parse(readFileSync(manifest, 'utf8'));
  const company = companies.find(candidate => candidate.prefix === prefix);
  const neighbor = companies.find(candidate => candidate.prefix === 'NM2-TIM');
  if (!company || !neighbor) throw new Error('Missing manual draft rehearsal scopes');

  let bearer = await signIn(page, 'purchase draft entry');
  const headers = (scope: Company) => ({
    authorization: bearer,
    'x-erp4us-tenant': tenant,
    'x-erp4us-organization': scope.organization,
  });
  const selector = page.getByLabel('Company and organization');
  const defaultScope = await selector.inputValue();
  const label = (scope: Company) => `${tenant.slice(0, 8)} / ${scope.organization.slice(0, 8)}`;
  const selectCompany = (scope: Company) => selector.selectOption({ label: label(scope) });
  expect((await selector.locator('option:checked').innerText()).trim()).not.toBe(label(company));

  // The configured-unit supplier quotes use a different owner route and store.
  const id = randomUUID();
  const path = `/v1/procurement/manual-drafts/${id}`;
  const ownerPath = `${procurement}${path}`;
  const description = 'NovaMotion Trading maintenance sockets';
  const command = {
    command_id: randomUUID(), expected_revision: 0,
    line: { description, quantity: '20', unit: 'EA', supplier_id: null, price: null, source: null },
  };
  const created = await callOwner(page, ownerPath, headers(company), command);
  expect(created.status()).toBe(201);
  const saved = await created.json();
  await created.dispose();
  expect(saved).toMatchObject({
    draft_id: id, revision: 1, status: 'draft',
    line: { description, quantity: '20', unit: 'EA', supplier: null, price: null, source: null },
    missing_details: ['supplier', 'price'],
  });

  const main = page.getByRole('main');
  const signedOut = main.getByText('Sign in to open this purchase draft.', { exact: true });
  const selectLinkedScope = 'Select the company and organization from the link in the Workspace header to open this record.';
  const line = main.getByText(description, { exact: true });
  const href = (scope: Company) =>
    `/purchase-drafts/${id}?${new URLSearchParams({ tenant, organization: scope.organization })}`;
  const target = href(company);
  const requests: string[] = [];
  page.on('request', request => {
    const url = new URL(request.url());
    const method = request.method();
    if (url.origin === origin && (/^\/v[12]\/procurement\//.test(url.pathname)
      || (/^\/v[12]\//.test(url.pathname) && !['GET', 'HEAD', 'OPTIONS'].includes(method)))) {
      requests.push(`${method} ${url.pathname}`);
    }
  });

  for (const navigate of [() => page.goto(`${origin}${target}`), () => page.reload()]) {
    const start = requests.length;
    bearer = await reopenWithSso(page, target, navigate, signedOut);
    await expect(selector).toHaveValue(defaultScope);
    await expect(main).toContainText(selectLinkedScope);
    await expect(line).toHaveCount(0);
    expect(requests.slice(start)).toEqual([]);
    const [response] = await Promise.all([
      page.waitForResponse(response => response.url() === `${origin}${path}`
        && response.request().method() === 'GET', { timeout: 15_000 }),
      selectCompany(company),
    ]);
    expect(response.status()).toBe(200);
    expect(await response.request().headerValue('x-erp4us-tenant')).toBe(tenant);
    expect(await response.request().headerValue('x-erp4us-organization')).toBe(company.organization);
    expect((await response.request().headerValue('authorization')) === bearer).toBe(true);
    expect(await response.json()).toEqual(saved);
    await expect(main.getByRole('status')).toHaveText('Draft opened.');
    await expect(line).toBeVisible();
    await expect(main).toContainText('20 EA');
    expect(requests.slice(start)).toEqual([`GET ${path}`]);
  }

  await selectCompany(neighbor);
  await expect(main).toContainText(selectLinkedScope);
  await expect(line).toHaveCount(0);
  const wrongTarget = href(neighbor);
  bearer = await reopenWithSso(page, wrongTarget, () => page.goto(`${origin}${wrongTarget}`), signedOut);
  await expect(main).toContainText('where you have permission to open this record');
  await expect(line).toHaveCount(0);
  expect(requests).toEqual([`GET ${path}`, `GET ${path}`]);

  const denied = await callOwner(page, ownerPath, headers(neighbor));
  expect(denied.status()).toBe(403);
  await denied.dispose();
  const unchanged = await callOwner(page, ownerPath, headers(company));
  expect(unchanged.status()).toBe(200);
  expect(await unchanged.json()).toEqual(saved);
  await unchanged.dispose();
});
