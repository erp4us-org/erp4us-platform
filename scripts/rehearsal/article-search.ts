import { expect, type Browser, type Page } from '@playwright/test';
import { expectBuyerRequest, observe, signIn, type Login } from './platform-supplier-quote';

const goal = '/v1/workspace/goals';
const motorSku = 'NM-MOTOR';
const motorName = 'Servo motor';

export async function verifyArticleSearch(
  _browser: Browser,
  page: Page,
  login: Login,
  origin: string,
) {
  const headers = await signIn(page, 'production', login);
  await page.getByLabel('Company and organization').selectOption({ label: 'NovaMotion' });
  const input = page.getByRole('textbox', { name: 'What do you want to do?' });
  const notice = page.locator('#workspace-goal-notice');
  const links = page.getByRole('region', { name: 'Search results' }).getByRole('link');
  await expect(input).toHaveCount(1);

  for (const text of [motorSku, 'Servo motro', 'NM-MOT']) {
    const pending = observe(page, 'POST', goal);
    await input.fill(text);
    await input.press('Enter');
    const answer = await pending;
    expect(answer.status()).toBe(200);
    await expectBuyerRequest(answer, headers.authorization);
    expect(answer.request().postDataJSON()).toEqual({
      text, mode: 'article_search_v1', allow_model: false,
    });
    expect(await answer.json()).toMatchObject({
      kind: 'answer', source: 'deterministic', evidence: '/v1/articles:search',
      data: { matches: [{ sku: motorSku, name: motorName }], truncated: false },
    });
    await expect(notice).toHaveText('Matching Articles');
    await expect(links.first()).toHaveText(`${motorSku} — ${motorName}`);
    await expect(page).toHaveURL(`${origin}/`);
  }
}
