const { chromium } = require('playwright');

async function checkEntry() {
  const [proxy, spki, origin, issuer] = process.argv.slice(2);
  const browser = await chromium.launch({
    args: [
      `--proxy-server=${proxy}`,
      '--proxy-bypass-list=<-loopback>',
      `--ignore-certificate-errors-spki-list=${spki}`,
    ],
  });
  try {
    const page = await browser.newPage();
    const authorization = `${issuer}/protocol/openid-connect/auth`;
    await page.goto(`${origin}/local-access`);
    await Promise.all([
      page.waitForURL((url) => url.origin + url.pathname === authorization),
      page.getByRole('button', { name: 'Sign in with Keycloak' }).click(),
    ]);
    const params = new URL(page.url()).searchParams;
    if (
      params.get('client_id') !== 'erp4us-workspace' ||
      params.get('redirect_uri') !== `${origin}/auth/callback`
    ) {
      throw new Error('Unexpected Preview authorization target');
    }
    await page.locator('#username').waitFor({ state: 'visible' });
  } finally {
    await browser.close();
  }
}

checkEntry().catch(() => {
  // Playwright failures can include the full authorization URL.
  console.error('Browser did not reach the expected Keycloak login form');
  process.exitCode = 1;
});
