// Standalone probe, run as the unprivileged user in the disconnected probe namespace.
const { readFileSync, writeFileSync } = require('node:fs');
const { randomUUID } = require('node:crypto');
const { isIPv4 } = require('node:net');
const [playwright, workspace, identity, credentials, record, mode, publicFixtureAddress] =
  process.argv.slice(2);
const { chromium, expect } = require(playwright);

const issuer = `${identity}/realms/erp4us-preview`;
const articleCommand = '/v1/articles:register';
const nova = {
  'x-erp4us-tenant': 'ddcae139-c1e8-47d2-8b48-349cb6f30ce5',
  'x-erp4us-organization': '3e793fb5-75a7-45f6-8f66-45a58fcec674',
};
const foreign = {
  'x-erp4us-tenant': 'a260610d-ebcf-4bb7-b871-9d221ace30a8',
  'x-erp4us-organization': '2886c61e-85d8-4688-813a-b59c6641f9f8',
};
const actors = {
  production: '142a290f-4bbc-438e-aefe-e3697a8bcd16',
  auditor: '154474cf-c105-473e-9843-38dd023d8a39',
};

let step = 'browser startup and TLS';
async function probe() {
  const names = [workspace, identity].map((origin) => new URL(origin).hostname);
  if (publicFixtureAddress !== undefined &&
      (!isIPv4(publicFixtureAddress) || !names.every((name) => name.endsWith('.test')))) {
    throw new Error('Public ingress probe requires an isolated IPv4 front door and .test origins');
  }
  const passwords = JSON.parse(readFileSync(credentials, 'utf8'));
  const hosts = names.map((name) => `MAP ${name} ${publicFixtureAddress || '127.0.0.1'}`);
  const browser = await chromium.launch({
    args: ['--no-proxy-server', `--host-resolver-rules=${hosts.join(',')}`],
  });
  try {
    const context = await browser.newContext({ locale: 'en-US', serviceWorkers: 'block' });
    context.setDefaultTimeout(10_000);
    let unexpected = 0;
    let allowArticle = false;
    await context.route('**/*', (route) => {
      const request = route.request();
      const url = new URL(request.url());
      const read = ['GET', 'HEAD'].includes(request.method());
      if (url.origin === identity && (read || ['POST', 'OPTIONS'].includes(request.method()))) {
        return route.continue();
      }
      if (url.origin === workspace && !url.pathname.startsWith('/v1/workspace/goals')) {
        if (read) return route.continue();
        if (allowArticle && request.method() === 'POST' && url.pathname === articleCommand) {
          allowArticle = false;
          return route.continue();
        }
      }
      unexpected += 1;
      return route.abort();
    });
    await context.routeWebSocket('**/*', async (socket) => {
      unexpected += 1;
      await socket.close();
    });
    const page = await context.newPage();
    function response(origin, path, method = 'GET') {
      return page.waitForResponse((result) => {
        const url = new URL(result.url());
        return url.origin === origin && url.pathname === path && result.request().method() === method;
      });
    }

    async function signIn(role) {
      const button = page.getByRole('button', { name: 'Sign in with Keycloak' });
      const [authorization] = await Promise.all([
        page.waitForRequest((request) =>
          request.url().startsWith(`${issuer}/protocol/openid-connect/auth?`)),
        button.click(),
      ]);
      const query = new URL(authorization.url()).searchParams;
      expect(query.get('client_id')).toBe('erp4us-workspace');
      expect(query.get('redirect_uri')).toBe(`${workspace}/auth/callback`);
      expect(query.get('code_challenge_method')).toBe('S256');
      await page.locator('#username').fill(role);
      await page.locator('#password').fill(passwords[role]);
      const [callback, token, session] = await Promise.all([
        response(workspace, '/auth/callback'),
        response(identity, '/realms/erp4us-preview/protocol/openid-connect/token', 'POST'),
        response(workspace, '/v1/session'),
        page.locator('#kc-login').click(),
      ]);
      for (const result of [callback, token, session]) expect(result.status()).toBe(200);
      expect(await session.json()).toMatchObject({ actor_id: actors[role] });
      await page.waitForURL(`${workspace}/`);
      const { authorization: bearer } = await session.request().allHeaders();
      expect(bearer).toMatch(/^Bearer /);
      return bearer;
    }

    async function readStatus(path, authorization, scope) {
      return page.evaluate(async ({ path, authorization, scope }) => {
        const result = await fetch(path, {
          headers: { Authorization: authorization, ...scope },
          redirect: 'error',
          cache: 'no-store',
          signal: AbortSignal.timeout(5000),
        });
        return result.status;
      }, { path, authorization, scope });
    }

    await page.goto(`${workspace}/local-access`);
    const config = await page.evaluate(async () => (await fetch('/demo-oidc.json')).json());
    expect(config).toEqual({ workspaceOrigin: workspace, issuer, clientId: 'erp4us-workspace' });
    const admin = await context.newPage();
    expect((await admin.goto(`${identity}/admin/`)).status()).toBe(404);
    await admin.close();

    step = 'production OIDC and Article readback';
    const production = await signIn('production');
    let sku;
    let detail;
    if (mode === 'write') {
      sku = `DEMO-${randomUUID().replaceAll('-', '').slice(0, 27).toUpperCase()}`;
      await page.getByRole('link', { name: 'Master data', exact: true }).click();
      await page.getByRole('link', { name: 'Register product' }).click();
      await page.getByLabel('SKU', { exact: true }).fill(sku);
      await page.getByLabel('Name', { exact: true }).fill('Domain rehearsal Article');
      allowArticle = true;
      const [created] = await Promise.all([
        response(workspace, articleCommand, 'POST'),
        page.getByRole('button', { name: 'Save product' }).click(),
      ]);
      expect(created.status()).toBe(201);
      await page.waitForURL(`${workspace}/products/*`);
      detail = new URL(page.url()).pathname;
    } else {
      ({ sku, detail } = JSON.parse(readFileSync(record, 'utf8')));
    }
    expect(detail).toMatch(/^\/products\/[a-f0-9-]{36}$/);
    const article = detail.replace('/products/', '/v1/articles/');
    expect(await readStatus(article, production, nova)).toBe(200);
    expect(await readStatus('/v1/manufacturing/products', production, nova)).toBe(200);
    if (publicFixtureAddress) {
      expect(await readStatus(article, 'Bearer invalid-fixture-token', nova)).toBe(401);
      expect(await readStatus(article, production, {
        ...nova, 'x-erp4us-organization': foreign['x-erp4us-organization'],
      })).toBe(403);
    }
    await page.goto(`${workspace}${detail}`);
    await expect(page.getByRole('definition').filter({ hasText: sku })).toBeVisible();
    if (mode === 'write') {
      await page.getByRole('link', { name: 'Search ERP', exact: true }).click();
      const search = page.getByLabel('Search ERP', { exact: true });
      await search.fill(sku);
      const [found] = await Promise.all([
        response(workspace, '/v1/articles:find-by-sku'),
        search.press('Enter'),
      ]);
      expect(found.status()).toBe(200);
      await expect(page.getByRole('link', { name: `${sku} — Domain rehearsal Article` }))
        .toHaveAttribute('href', detail);
      step = 'Keycloak logout and auditor role/tenant denials';
      await page.getByRole('banner').getByRole('link', { name: 'Local demo access' }).click();
      const logoutRequest = page.waitForRequest((request) =>
        request.url().startsWith(`${issuer}/protocol/openid-connect/logout?`));
      const returned = response(workspace, '/local-access');
      await page.getByRole('button', { name: 'Sign out', exact: true }).click();
      const logout = new URL((await logoutRequest).url());
      expect(logout.searchParams.get('post_logout_redirect_uri')).toBe(`${workspace}/local-access`);
      const confirm = page.locator('#kc-logout');
      await Promise.race([returned, confirm.waitFor()]);
      if (await confirm.isVisible()) await confirm.click();
      expect((await returned).status()).toBe(200);
      await page.waitForURL(`${workspace}/local-access`);
      const auditor = await signIn('auditor');
      expect(await readStatus(article, auditor, foreign)).toBe(404);
      expect(await readStatus(article, auditor, nova)).toBe(403);
      expect(await readStatus('/v1/admin/application-health', auditor, {}))
        .toBe(publicFixtureAddress ? 404 : 403);
      expect(await readStatus('/v1/admin/restart', auditor, {})).toBe(404);
      expect(unexpected).toBe(0);
      writeFileSync(record, JSON.stringify({ sku, detail }), { flag: 'wx', mode: 0o600 });
    }
    expect(unexpected).toBe(0);
  } finally {
    await browser.close();
  }
}

probe().catch(() => {
  // Avoid logging callback URLs, authorization headers and synthetic passwords.
  console.error(`Domain browser probe failed: ${step}`);
  process.exitCode = 1;
});
