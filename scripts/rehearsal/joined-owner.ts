import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { expect, type Page } from '@playwright/test';
import { fillKeycloakLogin } from './support/preview-browser';
import { selectCompanyScope } from './support/workspace-preferences';

export const origin = 'https://workspace.novamotion.localhost:14201';
const issuer = 'https://login.novamotion.localhost:9443/realms/erp4us-preview';

export type Scope = { tenant: string; organization: string; otherOrganization: string };

export function fixture(name: string) {
  const path = process.env[name];
  if (!path) throw new Error(`Missing ${name}`);
  return path;
}

export async function login(page: Page, scope: Scope, user: 'production' | 'auditor') {
  await page.context().route('**/*', (route) => {
    const target = new URL(route.request().url()).origin;
    return target === origin || target === new URL(issuer).origin ? route.continue() : route.abort();
  });
  let session;
  try {
    const passwords = JSON.parse(readFileSync(join(fixture('ERP4US_IDENTITY_DIR'), 'credentials.json'), 'utf8'));
    await page.goto(`${origin}/local-access`);
    const [auth, exchange, verified] = await Promise.all([
      page.waitForRequest((request) => request.url().startsWith(`${issuer}/protocol/openid-connect/auth?`)),
      page.waitForResponse(`${issuer}/protocol/openid-connect/token`),
      page.waitForResponse(`${origin}/v1/session`),
      fillKeycloakLogin(page, issuer, user, passwords[user]),
    ]);
    expect(new URL(auth.url()).searchParams.get('code_challenge_method')).toBe('S256');
    expect(exchange.status()).toBe(200);
    session = verified;
  } catch {
    throw new Error(`Disposable HTTPS Keycloak login failed for ${user}`);
  }
  expect(session.status()).toBe(200);
  const { grants } = await session.json() as {
    grants: { tenant_id: string; organization_id: string; permissions: string[] }[];
  };
  const grant = grants.find((entry) => entry.tenant_id === scope.tenant && entry.organization_id === scope.organization);
  if (!grant) throw new Error(`Missing verified legacy NovaMotion scope for ${user}`);
  const authorization = await session.request().headerValue('authorization');
  if (!authorization?.startsWith('Bearer ')) throw new Error('Missing fixture bearer');
  await selectCompanyScope(page.getByLabel('Company and organization'), scope.tenant, scope.organization);
  return { request: owner(page, scope, authorization), permissions: grant.permissions, authorization };
}

export type Owner = ReturnType<typeof owner>;

function owner(page: Page, scope: Scope, authorization: string) {
  return async <T>(path: string, expected: number | readonly number[], method = 'GET', body?: object,
                   organization = scope.organization, tenant = scope.tenant) => {
    const result = await page.evaluate(async ({ path, method, headers, body }) => {
      const response = await fetch(path, {
        method, headers, body: body && JSON.stringify(body), redirect: 'error',
        signal: AbortSignal.timeout(10_000),
      });
      return { status: response.status, data: response.ok ? await response.json() : null };
    }, {
      path, method, body,
      headers: {
        authorization, 'X-Erp4us-Tenant': tenant, 'X-Erp4us-Organization': organization,
        ...(body && { 'Content-Type': 'application/json' }),
      },
    });
    expect(typeof expected === 'number' ? [expected] : expected, `${method} ${path}`).toContain(result.status);
    return result.data as T;
  };
}
