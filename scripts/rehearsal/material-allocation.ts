import {
  expect,
  test,
  type Browser,
  type Page,
  type Response,
} from '@playwright/test';

type Actor = 'production' | 'material-evidence-planner' | 'purchase-receiver';
type Login = (
  page: Page,
  actor: Actor,
  allocationProof?: boolean,
) => Promise<void>;

const tenant = 'ddcae139-c1e8-47d2-8b48-349cb6f30ce5';
const organization = '3e793fb5-75a7-45f6-8f66-45a58fcec674';
const warehouse = '49e7372b-0b8d-4363-b610-99ce38348825';
const historicalHeading = 'Historical shortages at netting time';
const allocationHeading = 'Observed current allocation';
const sku = 'NM-ENDPLATE';
const otherTenant = 'a260610d-ebcf-4bb7-b871-9d221ace30a8';
const otherOrganization = '2886c61e-85d8-4688-813a-b59c6641f9f8';

function responseFor(page: Page, method: 'GET' | 'POST', path: string) {
  return page.waitForResponse(
    (response) =>
      new URL(response.url()).pathname === path &&
      response.request().method() === method,
  );
}

export async function verifySavedPlanOwner(
  page: Page,
  plan: { materials: { sku: string }[] },
  reopenedPlan: unknown,
  reopened: Response,
) {
  expect(plan).toMatchObject({
    sku: 'NM-1000',
    product_revision: 'A',
    warehouse_id: warehouse,
    unit: 'EA',
  });
  expect(plan.materials.filter((row: { sku: string }) => row.sku === sku))
    .toEqual([
      expect.objectContaining({ requested: '20', reserved: '8', uncovered: '12' }),
    ]);
  expect(reopenedPlan).toEqual(plan);

  const authorization = await reopened.request().headerValue('authorization');
  if (!authorization?.startsWith('Bearer '))
    throw new Error('No verified browser session');
  for (const [label, selectedTenant, selectedOrganization] of [
    ['other tenant', otherTenant, organization],
    ['other organization', tenant, otherOrganization],
  ]) {
    const denied = await page.request.get(reopened.url(), {
      headers: {
        Authorization: authorization,
        'X-Erp4us-Tenant': selectedTenant,
        'X-Erp4us-Organization': selectedOrganization,
      },
    });
    expect(denied.status(), label).toBe(403);
    expect(await denied.text(), label).toBe('');
  }
}

async function postSixPlates(page: Page, order: string) {
  await page.getByRole('link', { name: 'Sales orders' }).click();
  await page
    .getByRole('row')
    .filter({ hasText: order })
    .getByRole('link', { name: 'Check reservation' })
    .click();
  const receiving = page.getByRole('region', {
    name: 'Local purchase receiving',
  });
  await receiving
    .getByRole('button', { name: 'Find issued purchase lines' })
    .click();
  const choices = receiving.getByLabel('Issued purchase line', { exact: true });
  const option = choices.getByRole('option', { name: /\bNM-ENDPLATE\b/ });
  await expect(option).toHaveCount(1);
  const value = await option.getAttribute('value');
  if (!value)
    throw new Error('The receiver did not get an issued end-plate line');
  const firstLot = page.waitForResponse(
    (response) =>
      response.request().method() === 'GET' &&
      response.url().endsWith('/receipts/intent'),
  );
  await choices.selectOption(value);
  expect((await firstLot).status()).toBe(404);
  await receiving.getByLabel('Physical pieces received (EA)').fill('6');
  const prepared = page.waitForResponse(
    (response) =>
      response.request().method() === 'POST' &&
      response.url().endsWith('/receipts/intent'),
  );
  await receiving.getByRole('button', { name: 'Prepare first lot' }).click();
  const intent = await prepared;
  expect(intent.status()).toBe(201);
  const { receipt_id } = await intent.json();
  const posted = responseFor(
    page,
    'POST',
    new URL(intent.url()).pathname.replace(/\/intent$/, ''),
  );
  await receiving
    .getByRole('button', { name: 'Confirm and post receipt' })
    .click();
  const receipt = await posted;
  expect(receipt.status()).toBe(201);
  expect(await receipt.json()).toMatchObject({
    receipt_id,
    pieces: '6',
    allocation_after: {
      through_receipt_sequence: 1,
      plan_held_pieces: '14',
      line_open_pieces: '6',
      receipt_allocated_pieces: '6',
      plan_remaining_shortage_pieces: '6',
    },
  });
}

export async function verifyMaterialAllocation(
  browser: Browser,
  login: Login,
  origin: string,
  order: string,
  line: string,
  receive?: (afterPartial: () => Promise<void>) => Promise<void>,
) {
  const reservation = `/v1/inventory/reservations/${order}/${line}`;
  const contexts: Awaited<ReturnType<Browser['newContext']>>[] = [];

  async function signIn(actor: Actor) {
    const context = await browser.newContext({
      baseURL: origin,
      ignoreHTTPSErrors: true,
    });
    contexts.push(context);
    const page = await context.newPage();
    const session = page.waitForRequest(
      (request) => new URL(request.url()).pathname === '/v1/session',
    );
    await login(page, actor, actor !== 'purchase-receiver');
    const authorization = await (await session).headerValue('authorization');
    if (!authorization?.startsWith('Bearer '))
      throw new Error('No verified browser session');
    const headers = {
      Authorization: authorization,
      'X-Erp4us-Tenant': tenant,
      'X-Erp4us-Organization': organization,
    };
    return { page, headers };
  }

  try {
    const producer = await signIn('production');
    const saved = await producer.page.request.get(
      `${reservation}/material-plan`,
      { headers: producer.headers },
    );
    expect(saved.status()).toBe(200);
    const plan = await saved.json();
    expect(plan).toMatchObject({
      order_id: order,
      line_id: line,
      warehouse_id: warehouse,
    });
    const frozenPath = `${reservation}/material-plan/${plan.id}/shortages`;
    const livePath = `${reservation}/material-plan/${plan.id}/current-leaf-allocation`;
    const planner = await signIn('material-evidence-planner');
    const { page, headers } = planner;
    const reads: string[] = [];
    page.on('request', (request) => {
      const path = new URL(request.url()).pathname;
      if (
        path.startsWith('/v1/inventory/') ||
        path.startsWith('/v1/procurement/')
      )
        reads.push(`${request.method()} ${path}`);
    });

    await page
      .getByRole('link', { name: 'Explain material shortages' })
      .click();
    await page.getByLabel('Sales order ID').fill(order);
    await page.getByLabel('Sales line ID').fill(line);
    await page.getByLabel('Inventory plan ID').fill(plan.id);

    async function readEvidence(
      held: '8' | '14',
      missing: '12' | '6',
      submit: () => Promise<void>,
    ) {
      const frozenRead = responseFor(page, 'GET', frozenPath);
      const liveRead = responseFor(page, 'GET', livePath);
      await submit();
      const [frozenResponse, liveResponse] = await Promise.all([
        frozenRead,
        liveRead,
      ]);
      expect(frozenResponse.status()).toBe(200);
      expect(liveResponse.status()).toBe(200);
      expect(new URL(liveResponse.url()).origin).toBe(origin);
      expect(await liveResponse.request().headerValue('x-erp4us-tenant')).toBe(
        tenant,
      );
      expect(
        await liveResponse.request().headerValue('x-erp4us-organization'),
      ).toBe(organization);
      const frozen = await frozenResponse.json();
      expect(frozen).toMatchObject({
        order_id: order,
        line_id: line,
        plan_id: plan.id,
        sku: 'NM-1000',
        product_revision: 'A',
        unit: 'EA',
        basis: 'frozen_net_plan',
        expected_open_purchase_supply: 'not_evaluated',
      });
      expect(
        frozen.shortages.filter((row: { sku: string }) => row.sku === sku),
      ).toEqual([
        expect.objectContaining({
          requested: '20',
          reserved: '8',
          uncovered: '12',
        }),
      ]);
      const live = await liveResponse.json();
      expect(live).toMatchObject({
        order_id: order,
        line_id: line,
        plan_id: plan.id,
        sku: 'NM-1000',
        product_revision: 'A',
        unit: 'EA',
        allocation: { state: 'observed' },
      });
      expect(
        live.allocation.leaves.filter(
          (row: { sku: string }) => row.sku === sku,
        ),
      ).toEqual([
        {
          sku,
          required_pieces: '20',
          held_pieces: held,
          missing_pieces: missing,
        },
      ]);
      const historical = page.getByRole('region', { name: historicalHeading });
      const frozenPlate = historical.locator('section').filter({
        has: page.getByRole('heading', { name: sku, exact: true }),
      });
      await expect(frozenPlate.locator('dl dd')).toHaveText([
        '20 EA',
        '8 EA',
        '12 EA',
      ]);
      const observed = page.getByRole('region', { name: allocationHeading });
      const currentPlate = observed.locator('section').filter({
        has: page.getByRole('heading', { name: sku, exact: true }),
      });
      await expect(currentPlate.locator('dd')).toHaveText([
        '20 EA',
        `${held} EA`,
        `${missing} EA`,
      ]);
      const snapshot = page.locator('details').filter({
        has: page.getByText('Inventory allocation snapshot', { exact: true }),
      });
      await snapshot.locator('summary').press('Enter');
      await expect(
        snapshot.getByText('NM-1000 / A', { exact: true }),
      ).toBeVisible();
      await expect(snapshot.locator('time')).toHaveAttribute(
        'datetime',
        live.observed_at,
      );
      await expect(observed).toContainText(
        'does not establish build readiness',
      );
      const expectedSupply = page.getByRole('region', {
        name: 'Expected supply · issued purchase lines',
      });
      await expect(expectedSupply).toContainText(
        'Purchase evidence is unavailable in this runtime.',
      );
      await expect(
        expectedSupply.getByRole('button', { name: /^Check purchase evidence/ }),
      ).toHaveCount(0);
      return frozen;
    }

    const before =
      await test.step('Read frozen and current evidence after issuance, before receipt', () =>
        readEvidence('8', '12', () =>
          page.getByRole('button', { name: 'Read frozen shortages' }).click(),
        ));

    await test.step('Deny missing grant and mismatched scope through the same owner proxy', async () => {
      for (const [actorPage, denied] of [
        [producer.page, producer.headers],
        [
          page,
          {
            ...headers,
            'X-Erp4us-Tenant': otherTenant,
          },
        ],
        [
          page,
          {
            ...headers,
            'X-Erp4us-Organization': otherOrganization,
          },
        ],
      ] as const) {
        const response = await actorPage.request.get(livePath, {
          headers: denied,
        });
        expect(response.status()).toBe(403);
        expect(await response.text()).toBe('');
      }
    });

    async function checkPartialReceipt() {
      const after = await test.step('Read changed allocation with unchanged frozen evidence', () =>
        readEvidence('14', '6', async () => {
          const goal = page.getByLabel('What do you want to do?');
          await goal.fill(
            `Explain material shortages ${order} ${line} ${plan.id}`,
          );
          await goal.press('Enter');
        }));
      expect(after).toEqual(before);
    }

    if (receive) {
      await test.step('Receive all issued material, including partial receipt and lost-reply recovery', () =>
        receive(checkPartialReceipt));
    } else {
      await test.step('Post exactly six physical end plates as the receiver', async () => {
        const receiver = await signIn('purchase-receiver');
        await postSixPlates(receiver.page, order);
      });
      await checkPartialReceipt();
    }
    expect(reads).toEqual([
      `GET ${frozenPath}`,
      `GET ${livePath}`,
      `GET ${frozenPath}`,
      `GET ${livePath}`,
    ]);
  } finally {
    await Promise.all(contexts.map((context) => context.close()));
  }
}
