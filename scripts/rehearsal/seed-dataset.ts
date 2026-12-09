import { execFile } from 'node:child_process';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { isDeepStrictEqual, promisify } from 'node:util';
import { expect, test, type Page } from '@playwright/test';

type Article = { id: string; sku: string; name: string };
type Partner = { id: string; code: string; tenant_id: string; organization_id: string };
type Product = { sku: string; name: string; revision: string };
type Part = { sku: string; name: string; children: Part[] };
type Listing<T> = { items: T[]; next_after: string | null };
type Counts = Record<'companies' | 'customers' | 'suppliers' | 'articles' | 'products', number>;
type Dataset = {
  backend: string;
  compose: [string, ...string[]];
  seeds: string[];
  profile: { profile: string; expected_counts: Counts };
};

const exec = promisify(execFile);
const articlesPath = '/v1/articles';
const partnersPath = '/v1/partners';
const productsPath = '/v1/manufacturing/products';

async function sampleResources(dataset: Dataset) {
  try {
    const [docker, ...compose] = dataset.compose;
    const options = { cwd: dataset.backend, timeout: 15_000 };
    const { stdout } = await exec(docker, [...compose, 'ps', '-q', '--status', 'running'], options);
    const ids = stdout.trim().split('\n');
    if (!ids.every((id) => /^[a-f0-9]{12,64}$/.test(id))) throw new Error('No running fixture services');
    const sample = await exec(docker, [
      'stats', '--no-stream', '--format', '{{.Name}}: CPU {{.CPUPerc}}, memory {{.MemUsage}}', ...ids,
    ], options);
    console.log(`Dataset resource snapshot after replay (running project containers):\n${sample.stdout.trim()}`);
  } catch {
    console.log('Dataset resource snapshot unavailable (project process list or Docker stats failed)');
  }
}

export async function verifySeedDataset(
  page: Page,
  login: (page: Page, user: 'production') => Promise<void>,
) {
  const raw = process.env.ERP4US_SEED_DATASET;
  if (!raw) throw new Error('The isolated seed dataset configuration is missing');
  const dataset: Dataset = JSON.parse(raw);
  const catalog: { scope: { tenant: string; organization: string }; articles: Article[] } =
    JSON.parse(readFileSync(join(dataset.backend, 'services/master-data/src/novamotion-articles-v1.json'), 'utf8'));
  const partnerFixture: { code: string; roles: string[] }[] =
    JSON.parse(readFileSync(join(dataset.backend, 'services/master-data/src/novamotion-partners.json'), 'utf8'));
  const scenario: { customer: string; supplier: string } =
    JSON.parse(readFileSync(join(dataset.backend, 'tests/integration/fixtures/novamotion/v1/scenario.json'), 'utf8'));
  const session = page.waitForRequest((request) => new URL(request.url()).pathname === '/v1/session');
  await login(page, 'production');
  const authorization = await (await session).headerValue('authorization');
  if (!authorization?.startsWith('Bearer ')) throw new Error('No verified browser session');
  const headers = {
    Authorization: authorization,
    'X-Erp4us-Tenant': catalog.scope.tenant,
    'X-Erp4us-Organization': catalog.scope.organization,
  };

  async function call(path: string, scope = headers, data?: object) {
    try {
      return await page.request.fetch(path, {
        method: data ? 'POST' : 'GET', headers: scope, data, maxRedirects: 0, timeout: 10_000,
      });
    } catch {
      // Playwright's transport error may include Authorization headers.
      throw new Error(`Dataset owner call failed: ${path.split('?')[0]}`);
    }
  }

  async function read<T>(path: string, data?: object): Promise<T> {
    const response = await call(path, headers, data);
    expect(response.status(), path.split('?')[0]).toBe(200);
    return response.json();
  }

  async function snapshot() {
    const [articles, customers, suppliers, products] = await Promise.all([
      read<Listing<Article>>(`${articlesPath}?limit=50`),
      read<Listing<Partner>>(`${partnersPath}?role=customer&limit=50`),
      read<Listing<Partner>>(`${partnersPath}?role=supplier&limit=50`),
      read<Product[]>(productsPath),
    ]);
    for (const list of [articles, customers, suppliers]) expect(list.next_after).toBeNull();
    const counts = {
      companies: new Set([...customers.items, ...suppliers.items].map(
        ({ tenant_id, organization_id }) => `${tenant_id}/${organization_id}`,
      )).size,
      customers: customers.items.length,
      suppliers: suppliers.items.length,
      articles: articles.items.length,
      products: products.length,
    };
    expect(counts).toEqual(dataset.profile.expected_counts);
    for (const [role, rows] of [['customer', customers.items], ['supplier', suppliers.items]] as const) {
      expect(rows.map(({ code }) => code).sort()).toEqual(
        partnerFixture.filter(({ roles }) => roles.includes(role)).map(({ code }) => code).sort(),
      );
      expect(new Set(rows.map(({ id }) => id)).size).toBe(rows.length);
      expect(rows.every(({ tenant_id, organization_id }) =>
        tenant_id === catalog.scope.tenant && organization_id === catalog.scope.organization)).toBe(true);
    }
    expect(articles.items.map(({ id, sku, name }) => ({ id, sku, name }))).toEqual(catalog.articles);
    const bySku = new Map(articles.items.map((row) => [row.sku, row]));
    const linked = new Set<string>();
    const bom = [];
    for (const { sku, name, revision } of products) {
      expect(bySku.get(sku)?.name).toBe(name);
      linked.add(sku);
      const { tree } = await read<{ tree: Part[] }>('/v1/manufacturing/requirements:preview', {
        sku, revision, pieces: '1',
      });
      expect(tree.length).toBeGreaterThan(0);
      const parts = [...tree];
      while (parts.length) {
        const { sku: component, name: componentName, children } = parts.pop()!;
        expect(bySku.get(component)?.name, component).toBe(componentName);
        linked.add(component);
        parts.push(...children);
      }
      bom.push(tree);
    }
    expect(articles.items.filter(({ sku }) => !linked.has(sku)).map(({ sku }) => sku))
      .toEqual(['SVC-COMMISSION']);
    return { articles, customers, suppliers, products, bom, counts };
  }

  async function seed(round: string) {
    const [docker, ...compose] = dataset.compose;
    for (const service of dataset.seeds) {
      const started = performance.now();
      try {
        await exec(docker, [...compose, 'run', '--rm', '-T', '--no-deps', service], {
          cwd: dataset.backend, timeout: 30_000,
        });
      } catch {
        throw new Error(`${round}: ${service} failed on the isolated Compose project`);
      }
      console.log(`Dataset ${round} ${service}: ${Math.round(performance.now() - started)} ms (Compose wall time)`);
    }
  }

  const links = await test.step('Count the owner dataset and compare persisted identities and BOM links after reseeding', async () => {
    await seed('initial');
    const first = await snapshot();
    await seed('replay');
    expect(isDeepStrictEqual(await snapshot(), first), 'owner state changed after seed replay').toBe(true);
    console.log(`Dataset ${dataset.profile.profile} counts: ${JSON.stringify(first.counts)}`);

    // Measure the exact SKU owner lookup, including loopback/proxy and response
    // decoding. Keep observations bounded and independent of a timing threshold.
    const expected = first.articles.items.find(({ sku }) => sku === 'NM-1000');
    const customer = first.customers.items.find(({ code }) => code === scenario.customer);
    const supplier = first.suppliers.items.find(({ code }) => code === scenario.supplier);
    if (!expected || !customer || !supplier) throw new Error('Missing NovaMotion workflow references');
    const samples = [];
    for (let sample = 0; sample < 5; sample++) {
      const started = performance.now();
      const { id } = await read<Article>(`${articlesPath}:find-by-sku?sku=NM-1000`);
      samples.push(Math.round(performance.now() - started));
      expect(id).toBe(expected.id);
    }
    console.log(`Dataset exact SKU search samples (ms): ${samples.join(', ')}`);
    await sampleResources(dataset);
    return { customerId: customer.id, supplierId: supplier.id };
  });

  await test.step('Deny reads with either a foreign tenant or a foreign organization', async () => {
    for (const scope of [
      { ...headers, 'X-Erp4us-Tenant': 'a260610d-ebcf-4bb7-b871-9d221ace30a8' },
      { ...headers, 'X-Erp4us-Organization': '8af68084-19d6-4e31-8203-f9f4708b9bee' },
    ]) {
      for (const path of [articlesPath, partnersPath, productsPath]) {
        expect((await call(path, scope)).status(), path).toBe(403);
      }
    }
  });
  return links;
}
