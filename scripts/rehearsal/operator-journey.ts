import { expect, type Page } from '@playwright/test';

const origin = 'http://127.0.0.1:4200';
const issuer = 'https://127.0.0.1:9443/realms/erp4us-preview';
const access = `${origin}/local-access`;

const originAndPath = (url: URL) => url.origin + url.pathname;

export async function assertAuthorizationTarget(page: Page) {
  const authorization = new URL(page.url());
  expect(originAndPath(authorization)).toBe(
    `${issuer}/protocol/openid-connect/auth`,
  );
  expect(authorization.searchParams.get('client_id')).toBe('erp4us-workspace');
  expect(authorization.searchParams.get('redirect_uri')).toBe(
    `${origin}/auth/callback`,
  );
}

export async function submitSignIn(page: Page) {
  await Promise.all([
    page.waitForRequest(
      (request) =>
        request.isNavigationRequest() &&
        originAndPath(new URL(request.url())) === `${origin}/auth/callback`,
    ),
    page.locator('#kc-login').click(),
  ]);
}

// Use Chromium's SSH route for the pinned auditor probes, including the
// same-origin owner proxy. Playwright's APIRequestContext is a Node client.
export async function browserGet(
  page: Page,
  path: string,
  options: { headers: Record<string, string> },
) {
  const { headers } = options;
  expect(Boolean(headers.Authorization)).toBe(true);
  return page.evaluate(
    async ({ path, headers }) => {
      const response = await fetch(path, {
        headers,
        redirect: 'error',
        signal: AbortSignal.timeout(10_000),
      });
      return response.status;
    },
    { path, headers },
  );
}

export async function signOut(page: Page) {
  await page.getByRole('link', { name: 'Local demo access' }).click();
  await expect(page).toHaveURL(access);
  const logout = `${issuer}/protocol/openid-connect/logout`;
  const [destination] = await Promise.all([
    page.waitForEvent('framenavigated', (frame) => {
      const target = originAndPath(new URL(frame.url()));
      return (
        frame === page.mainFrame() && (target === logout || target === access)
      );
    }),
    page.getByRole('button', { name: 'Sign out', exact: true }).click(),
  ]);
  if (originAndPath(new URL(destination.url())) === logout) {
    // Keycloak can ask for confirmation when logout has no ID token hint.
    await page.locator('#kc-logout').click();
  }
  await expect(page).toHaveURL(access);
  await expect(
    page.getByRole('button', { name: 'Sign out', exact: true }),
  ).toHaveCount(0);
  await page.getByRole('button', { name: 'Sign in with Keycloak' }).click();
  await page.locator('#username').waitFor({ state: 'visible' });
  await assertAuthorizationTarget(page);
}
