import { expect, test, type Page } from '@playwright/test';
import {
  expectBuyerRequest,
  observe,
  signIn,
  type Login,
} from './platform-supplier-quote';

const goal = '/v1/workspace/goals';
const articles = '/v1/articles';
const ownerSearch = `${articles}:search`;
const motorSku = 'NM-MOTOR';
const motorName = 'Servo motor';
const missing = 'Zyphorium';
const evidence = { source: 'deterministic', evidence: ownerSearch };
const requestBody = (text: string) => ({
  text,
  mode: 'article_search_v1',
  allow_model: false,
});
type Article = { id: string; sku: string; name: string };

export async function verifyArticleSearch(page: Page, login: Login, origin: string) {
  const headers = await signIn(page, 'production', login);
  const scope = page.getByLabel('Company and organization');
  await scope.selectOption({ label: 'NovaMotion' });
  const input = page.getByRole('textbox', { name: 'What do you want to do?' });
  const notice = page.locator('#workspace-goal-notice');
  const results = page.getByRole('region', { name: 'Search results' });
  const links = results.getByRole('link');
  await expect(input).toHaveCount(1);

  async function call(path: string, data?: object, access = headers) {
    try {
      return await page.request.fetch(path, {
        method: data ? 'POST' : 'GET',
        headers: access,
        data,
        maxRedirects: 0,
        timeout: 10_000,
      });
    } catch {
      throw new Error(`Article rehearsal request failed: ${new URL(path, origin).pathname}`);
    }
  }

  const catalog = await call(`${articles}?limit=50`);
  expect(catalog.status()).toBe(200);
  const { items, next_after }: { items: Article[]; next_after: string | null } =
    await catalog.json();
  expect(next_after).toBeNull();
  expect(items).toHaveLength(15);
  const seededMotor = items.find(({ sku }) => sku === motorSku);
  if (!seededMotor) throw new Error('Missing seeded NM-MOTOR');
  const motor = { id: seededMotor.id, sku: seededMotor.sku, name: seededMotor.name };
  expect(motor.name).toBe(motorName);
  const detailPath = `${articles}/${motor.id}`;

  const requests: string[] = [];
  page.on('request', (request) => {
    const { pathname } = new URL(request.url());
    if (pathname === goal || pathname.startsWith(articles))
      requests.push(`${request.method()} ${pathname}`);
  });
  const expectOnlyGoal = () => {
    expect(requests.splice(0)).toEqual([`HEAD ${goal}`, `POST ${goal}`]);
  };
  async function submit(text: string) {
    await input.fill(text);
    await input.press('Enter');
  }
  async function search(text: string, message: string, status = 200) {
    const probe = observe(page, 'HEAD', goal);
    const answer = observe(page, 'POST', goal);
    const started = performance.now();
    await submit(text);
    const [head, response] = await Promise.all([probe, answer]);
    expect(head.status()).toBe(204);
    expect(head.headers()['x-erp4us-workspace-intent-contract']).toBe('read-v1');
    expect(await head.request().headerValue('authorization') === null).toBe(true);
    expect(new URL(response.url()).search).toBe('');
    expect(response.status()).toBe(status);
    await expectBuyerRequest(response, headers.authorization);
    expect(response.request().postDataJSON()).toEqual(requestBody(text));
    await expect(notice).toContainText(message);
    await expect(page).toHaveURL(`${origin}/`);
    expectOnlyGoal();
    return { body: status === 200 ? await response.json() : null, started };
  }

  await test.step('Measure real model-off search against the 15 seeded Articles', async () => {
    const samples = [];
    for (const text of [motorSku, 'Servo motro', 'NM-MOT', 'Servo motro', 'NM-MOT']) {
      const { body, started } = await search(text, 'Matching Articles');
      expect(body).toMatchObject({
        kind: 'answer', ...evidence, data: { matches: [motor], truncated: false },
      });
      await expect(links).toHaveText([`${motorSku} — ${motorName}`]);
      samples.push({ query: text, ms: Math.round(performance.now() - started) });
    }
    console.log(`Workspace Article search, scoped NovaMotion v1 (15 Articles), submit to rendered result: ${JSON.stringify(samples)}`);

    expect((await search(missing, 'No matching Articles in this organization.')).body)
      .toEqual({ kind: 'no_match', ...evidence });
    await expect(links).toHaveCount(0);
    await search('one two three four five six seven eight nine', 'Enter an Article SKU or name', 422);
    await expect(links).toHaveCount(0);
  });

  await test.step('Reject independent tenant, organization and Article permission mismatches at both real owners', async () => {
    for (const access of [
      { ...headers, 'x-erp4us-tenant': 'a260610d-ebcf-4bb7-b871-9d221ace30a8' },
      { ...headers, 'x-erp4us-organization': '8af68084-19d6-4e31-8203-f9f4708b9bee' },
      { ...headers, 'x-erp4us-organization': '2886c61e-85d8-4688-813a-b59c6641f9f8' },
    ]) {
      expect((await call(goal, requestBody(motorSku), access)).status()).toBe(403);
      expect((await call(ownerSearch, { query: motorSku }, access)).status()).toBe(403);
      expect((await call(detailPath, undefined, access)).status()).toBe(403);
    }
  });

  await test.step('Discard an in-flight authorized answer after selecting the scope without Article access', async () => {
    let release = () => {};
    const held = new Promise<void>((resolve) => { release = resolve; });
    let reportStatus = (_status: number) => {};
    const received = new Promise<number>((resolve) => { reportStatus = resolve; });
    await page.route(`${origin}${goal}`, async (route) => {
      if (route.request().method() !== 'POST') return route.fallback();
      try {
        const answer = await route.fetch({ timeout: 10_000, maxRedirects: 0 });
        reportStatus(answer.status());
        await held;
        // The real, unchanged response may already have been canceled by the UI.
        await route.fulfill({ response: answer });
      } catch {
        reportStatus(0);
      }
    });
    try {
      await submit('Servo motro');
      expect(await received).toBe(200);
      await scope.selectOption({ label: 'ddcae139 / 2886c61e' });
      await expect(input).toHaveValue('');
      await expect(notice).toHaveText('Access changed. Search again in the current organization.');
    } finally {
      release();
      await page.unrouteAll({ behavior: 'wait' });
    }
    await expect(notice).toHaveText('Access changed. Search again in the current organization.');
    await expect(results).toHaveCount(0);
    expectOnlyGoal();
    await submit(motorSku);
    await expect(notice).toHaveText('Article search requires a verified read permission.');
    await expect(links).toHaveCount(0);
    expect(requests).toEqual([]);
    await scope.selectOption({ label: 'NovaMotion' });
  });

  await test.step('Show real bounded evidence and keep the exact SKU first among prefix matches', async () => {
    // Test the result limit separately from the supported v1 population.
    for (let index = 0; index < 11; index++) {
      const sku = `NM-MOTOR-QA-${String(index).padStart(2, '0')}`;
      expect((await call(`${articles}:register`, { sku, name: 'Rehearsal motor bracket' })).status()).toBe(201);
    }
    const { body } = await search(motorSku, 'Search results may be incomplete.');
    expect(body).toMatchObject({ kind: 'answer', ...evidence, data: { truncated: true } });
    const matches: Article[] = body.data.matches;
    expect(matches).toHaveLength(10);
    expect(matches[0]).toMatchObject(motor);
    expect(matches.slice(1).every(({ sku }) => sku.startsWith('NM-MOTOR-QA-'))).toBe(true);
    await expect(links).toHaveText(matches.map(({ sku, name }) => `${sku} — ${name}`));

    const query = new URLSearchParams({
      tenant: headers['x-erp4us-tenant'],
      organization: headers['x-erp4us-organization'],
    });
    const href = `/products/${motor.id}?${query}`;
    const link = links.first();
    await expect(link).toHaveAttribute('href', href);
    expect(requests).toEqual([]);
    const opened = observe(page, 'GET', detailPath);
    await link.click();
    await expect(page).toHaveURL(`${origin}${href}`);
    const detail = await opened;
    expect(detail.status()).toBe(200);
    await expectBuyerRequest(detail, headers.authorization);
    expect(await detail.json()).toMatchObject(motor);
  });
}
