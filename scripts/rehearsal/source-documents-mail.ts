import { createHash } from 'node:crypto';
import { readFileSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { expect, test, type Page } from '@playwright/test';
import { fixture, login, type Owner, type Scope } from './platform-joined-owner';

const documents = '/v1/documents';
const orders = '/v1/procurement/purchase-orders';
const media = 'message/rfc822';
const filename = 'supplier-confirmation.eml';
const uuid = '[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}';

type Purchase = {
  plan: string; order: string; line: string; number: string;
  supplier: { id: string; code: string; name: string };
  pieces: string; requestedDate: string; confirmedDate: string; confirmationCommand: string;
};
type State = {
  revision: number;
  requested_delivery: { date: string; terms_revision: number };
  confirmed_delivery_date: string | null;
};
type Source = { document_id: string; version: number; sha256: string; mime_part: number };
type Evidence = Source & { status: string; text: string };
type UploadedPdf = { document: string; sha256: string };
type Preview = { review: { resolution: unknown; extracted: unknown }; current_confirmation: State };

function sample() {
  const purchase = JSON.parse(readFileSync(fixture('DOCUMENTS_PURCHASE'), 'utf8')) as Purchase;
  const scope = JSON.parse(readFileSync(fixture('DOCUMENTS_SCOPE'), 'utf8')) as Scope & { otherTenant: string };
  const batch = `/procurement/proposals/by-plan/${purchase.plan}/purchase-orders`;
  const confirmation = `${batch}/${purchase.order}/lines/${purchase.line}/supplier-confirmation`;
  const text = [
    `Supplier: ${purchase.supplier.code}`, `Purchase order: ${purchase.order}`,
    `Line: ${purchase.line}`, `Quantity: ${purchase.pieces} EA`, `Delivery date: ${purchase.confirmedDate}`,
  ].join('\r\n');
  // Use one plain part and encode it to retain the exact excerpt across MIME decoding.
  const original = [
    'From: supplier@example.invalid', 'Date: Mon, 14 Dec 2026 10:00:00 +0000',
    `Subject: Delivery confirmation for ${purchase.number}`, 'MIME-Version: 1.0',
    'Content-Type: text/plain; charset=utf-8', 'Content-Transfer-Encoding: base64', '',
    ...Buffer.from(text).toString('base64').match(/.{1,76}/g)!, '',
  ].join('\r\n');
  const sha256 = createHash('sha256').update(original).digest('hex');
  const references = [
    { kind: 'purchase-order', id: purchase.order }, { kind: 'partner', id: purchase.supplier.id },
  ];
  return { purchase, scope, confirmation, preview: `/v2${batch}/confirmation-preview`, text, original, sha256, references };
}

type Sample = ReturnType<typeof sample>;

function textPdf(text: string) {
  // The five fixture lines contain only PDF-safe ASCII.
  const stream = `BT /F1 12 Tf 40 700 Td 18 TL\n${text.split('\r\n').map((line) => `(${line}) Tj`).join('\nT*\n')}\nET`;
  const objects = [
    '<< /Type /Catalog /Pages 2 0 R >>',
    '<< /Type /Pages /Count 1 /Kids [3 0 R] >>',
    '<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>',
    '<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>',
    `<< /Length ${Buffer.byteLength(stream)} >>\nstream\n${stream}\nendstream`,
  ];
  let pdf = '%PDF-1.4\n';
  const offsets = objects.map((body, index) => {
    const offset = Buffer.byteLength(pdf);
    pdf += `${index + 1} 0 obj\n${body}\nendobj\n`;
    return `${String(offset).padStart(10, '0')} 00000 n \n`;
  });
  const xref = Buffer.byteLength(pdf);
  return `${pdf}xref\n0 6\n0000000000 65535 f \n${offsets.join('')}trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n${xref}\n%%EOF\n`;
}

async function content(page: Page, scope: Scope, authorization: string, path: string, method: string,
                       body: string, contentType: string, expected: number) {
  const result = await page.evaluate(async ({ path, method, headers, body }) => {
    const response = await fetch(path, { method, headers, body, redirect: 'error', signal: AbortSignal.timeout(20_000) });
    const disposition = response.headers.get('content-disposition');
    return {
      status: response.status, disposition, sha256: response.headers.get('x-document-sha256'),
      bytes: disposition ? Array.from(new Uint8Array(await response.arrayBuffer())) : [],
    };
  }, {
    path, method, body, headers: {
      authorization, 'X-Erp4us-Tenant': scope.tenant, 'X-Erp4us-Organization': scope.organization,
      'Content-Type': contentType,
    },
  });
  expect(result.status, `${method} ${path}`).toBe(expected);
  return result;
}

async function verifyOrder(request: Owner, { purchase }: Sample) {
  const detail = await request<Record<string, unknown>>(`${orders}/${purchase.order}`, 200);
  expect(detail).toMatchObject({
    plan_id: purchase.plan, purchase_order_number: purchase.number, state: 'issued',
    order: { purchase_order_id: purchase.order, supplier: purchase.supplier,
      lines: [expect.objectContaining({ purchase_line_id: purchase.line, pieces: purchase.pieces })] },
  });
  expect(await request(`${orders}?purchase_order_number=${purchase.number}`, 200)).toMatchObject({
    items: [expect.objectContaining(detail)], next_cursor: null,
  });
}

async function verifyMail(page: Page, actor: Awaited<ReturnType<typeof login>>, fixtureData: Sample, document: string) {
  const { request, authorization } = actor;
  const { purchase, scope, original, sha256, references, text } = fixtureData;
  const path = `${documents}/${document}`;
  const version = `${path}/versions/1`;
  for (const { kind, id } of references) {
    expect(await request(`${documents}?entity_kind=${kind}&entity_id=${id}`, 200)).toMatchObject({
      items: [expect.objectContaining({ document_id: document })],
    });
  }
  const reopened = await request(path, 200);
  expect(reopened).toMatchObject({
    document_id: document,
    references: expect.arrayContaining(references.map((reference) => expect.objectContaining(reference))),
  });
  expect(await request(version, 200)).toMatchObject({ version: 1, file_name: filename, media_type: media, sha256 });

  const { grant, redeem_path } = await request<{ grant: string; redeem_path: string }>(`${version}/download-grants`, 201, 'POST');
  if (!new RegExp(`^${documents}/downloads/${uuid}$`).test(redeem_path)) {
    throw new Error('Expected a same-origin Documents redemption path');
  }
  const downloaded = await content(page, scope, authorization, redeem_path, 'POST', JSON.stringify({ grant }),
                                   'application/json', 200);
  expect(downloaded.disposition).toMatch(/^attachment\b/);
  expect(downloaded.sha256).toBe(sha256);
  expect(Buffer.from(downloaded.bytes)).toEqual(Buffer.from(original));

  const pathToEvidence = `${version}/purchase-orders/${purchase.order}/mail-evidence`;
  const source = { document_id: document, version: 1, sha256, mime_part: 1 };
  const evidence = await request<Evidence>(pathToEvidence, 200);
  expect(evidence).toEqual({ ...source, purchase_order_id: purchase.order, media_type: media, status: 'text_available', text });
  await request(pathToEvidence, 405, 'POST');
  await request(pathToEvidence, 403, 'GET', undefined, scope.otherOrganization);
  await request(pathToEvidence, 403, 'GET', undefined, scope.organization, scope.otherTenant);
  return { evidence, source };
}

async function verifyPdf(request: Owner, { purchase, scope, text }: Sample, { document, sha256 }: UploadedPdf) {
  const path = `${documents}/${document}/versions/1/purchase-orders/${purchase.order}/pdf-evidence`;
  expect(await request(path, 200)).toEqual({
    document_id: document, version: 1, purchase_order_id: purchase.order, sha256,
    media_type: 'application/pdf', status: 'text_available', page: 1, text: text.replaceAll('\r\n', '\n'),
  });
  await request(path, 405, 'POST');
  await request(`${path}?page=1`, 404);
  await request(path, 403, 'GET', undefined, scope.otherOrganization);
  await request(path, 403, 'GET', undefined, scope.organization, scope.otherTenant);
}

test('@mail-apply uploads an original, reviews without writes, then explicitly records the date via API', async ({ page }) => {
  const data = sample();
  const { purchase, scope, confirmation, preview, original, sha256, references } = data;
  const buyer = await login(page, scope, 'production');
  const { request, authorization } = buyer;
  await verifyOrder(request, data);
  for (const path of [`${orders}/${purchase.order}`, `/v1/partners/${purchase.supplier.id}`]) {
    await request(`${path}/document-attach-check`, 404);
  }

  const declaration = {
    command_id: 'novamotion-original-supplier-mail', file_name: filename, media_type: media,
    size_bytes: Buffer.byteLength(original), sha256,
    document: { title: `Original supplier confirmation — ${purchase.number}`, references },
  };
  // A scoped upload grant alone cannot attach to a missing owner record.
  await request(`${documents}/uploads`, 404, 'POST', {
    ...declaration, command_id: 'novamotion-missing-purchase',
    document: { ...declaration.document, references: [{ kind: 'purchase-order', id: purchase.confirmationCommand }] },
  });
  const staged = await request<{ upload_id: string }>(`${documents}/uploads`, 201, 'POST', declaration);
  expect(staged.upload_id).toMatch(new RegExp(`^${uuid}$`));
  const upload = `${documents}/uploads/${staged.upload_id}`;
  await content(page, scope, authorization, `${upload}/content`, 'PUT', original, media, 200);
  const release = await request<{ document: { document_id: string } }>(`${upload}/finalize`, 201, 'POST');
  const document = release.document.document_id;
  expect(document).toMatch(new RegExp(`^${uuid}$`));

  const pdfBytes = textPdf(data.text);
  const pdfSha256 = createHash('sha256').update(pdfBytes).digest('hex');
  const pdfMedia = 'application/pdf';
  const pdfUpload = await request<{ upload_id: string }>(`${documents}/uploads`, 201, 'POST', {
    command_id: 'novamotion-supplier-text-pdf', file_name: 'supplier-confirmation.pdf', media_type: pdfMedia,
    size_bytes: Buffer.byteLength(pdfBytes), sha256: pdfSha256,
    document: { title: `Synthetic supplier PDF — ${purchase.number}`, references: [references[0]] },
  });
  expect(pdfUpload.upload_id).toMatch(new RegExp(`^${uuid}$`));
  const pdfUploadPath = `${documents}/uploads/${pdfUpload.upload_id}`;
  await content(page, scope, authorization, `${pdfUploadPath}/content`, 'PUT', pdfBytes, pdfMedia, 200);
  const pdfRelease = await request<typeof release>(`${pdfUploadPath}/finalize`, 201, 'POST');
  const pdf = { document: pdfRelease.document.document_id, sha256: pdfSha256 };
  expect(pdf.document).toMatch(new RegExp(`^${uuid}$`));

  const getState = () => request<State>(`/v2${confirmation}`, 200);
  const initial = await getState();
  expect(initial).toMatchObject({
    revision: 0, requested_delivery: { date: purchase.requestedDate, terms_revision: 1 }, confirmed_delivery_date: null,
  });
  const { evidence, source } = await verifyMail(page, buyer, data, document);
  await verifyPdf(request, data, pdf);
  const outcome = await request<Preview>(preview, 200, 'POST', { text: evidence.text });
  expect(outcome).toMatchObject({
    review: {
      resolution: { status: 'matched', quantity_differs: false, line: {
        purchase_order_id: purchase.order, purchase_line_id: purchase.line,
        supplier: purchase.supplier, ordered_pieces: purchase.pieces,
      } },
      extracted: {
        unrecognized_lines: [],
        supplier_code: { status: 'extracted', value: purchase.supplier.code, source_lines: [1] },
        purchase_order_id: { status: 'extracted', value: purchase.order, source_lines: [2] },
        purchase_line_id: { status: 'extracted', value: purchase.line, source_lines: [3] },
        proposed_pieces: { status: 'extracted', value: purchase.pieces, source_lines: [4] },
        proposed_delivery_date: { status: 'extracted', value: purchase.confirmedDate, source_lines: [5] },
      },
    },
    current_confirmation: initial,
  });
  expect(await getState()).toEqual(initial);

  const command = {
    command_id: purchase.confirmationCommand, expected_revision: initial.revision,
    supplier_id: purchase.supplier.id, supplier_code: purchase.supplier.code, confirmed_pieces: purchase.pieces,
    confirmed_delivery_date: purchase.confirmedDate, source_excerpt: evidence.text, mail_source: source,
  };
  await request(`/v1${confirmation}`, 409, 'POST', { ...command, mail_source: { ...source, sha256: '0'.repeat(64) } });
  expect(await getState()).toEqual(initial);
  const receipt = await request(`/v1${confirmation}`, 201, 'POST', command);
  expect(receipt).toMatchObject({ revision: 1, confirmed_delivery_date: purchase.confirmedDate, mail_source: source });
  expect(await request(`/v1${confirmation}`, 200, 'POST', command)).toEqual(receipt);

  writeFileSync(join(fixture('DOCUMENTS_ARTIFACTS'), 'purchase-mail.json'), JSON.stringify({
    tenant: scope.tenant, organization: scope.organization, ...purchase, source, pdf,
  }, null, 2) + '\n');
  writeFileSync(join(fixture('DOCUMENTS_ARTIFACTS'), filename), original);
  writeFileSync(join(fixture('DOCUMENTS_ARTIFACTS'), 'supplier-confirmation.pdf'), pdfBytes);
});

test('@mail-readback reopens the order, original version and persisted date as a reader', async ({ page }) => {
  const data = sample();
  const { purchase, scope, confirmation } = data;
  const auditor = await login(page, scope, 'auditor');
  const { request, permissions } = auditor;
  expect(permissions).toContain('procurement.purchase-order.read');
  expect(permissions).not.toContain('procurement.purchase-order.confirmation.write');
  expect(permissions).not.toContain('procurement.purchase-order.issue');
  const { source, pdf } = JSON.parse(readFileSync(join(fixture('DOCUMENTS_ARTIFACTS'), 'purchase-mail.json'), 'utf8')) as {
    source: Source; pdf: UploadedPdf;
  };
  await verifyOrder(request, data);
  const { evidence } = await verifyMail(page, auditor, data, source.document_id);
  await verifyPdf(request, data, pdf);
  await request(`${documents}/uploads`, 403, 'POST', {});
  await request(`/v1${confirmation}`, 403, 'POST', {});
  const current = await request<State>(`/v2${confirmation}`, 200);
  expect(current).toMatchObject({
    revision: 1, requested_delivery: { date: purchase.requestedDate, terms_revision: 1 },
    confirmed_delivery_date: purchase.confirmedDate,
  });

  const query = new URLSearchParams({ tenant: scope.tenant, organization: scope.organization });
  await page.goto(`/purchase-orders/${purchase.number}?${query}`);
  await expect(page.getByRole('heading', { name: purchase.number, exact: true })).toBeVisible();
  await page.screenshot({ path: join(fixture('DOCUMENTS_ARTIFACTS'), 'numbered-purchase.png') });
  if (process.env.DOCUMENTS_OVERVIEW === '1') {
    await page.getByRole('link', { name: `Original supplier confirmation — ${purchase.number}`, exact: true }).click();
    await expect(page.getByText('E-mail file: download it to open it in your mail program.')).toBeVisible();
    const [download] = await Promise.all([
      page.waitForEvent('download'),
      page.getByRole('button', { name: `Download · Version 1 · ${filename}`, exact: true }).click(),
    ]);
    expect(download.suggestedFilename()).toBe(filename);
    expect(readFileSync(await download.path())).toEqual(Buffer.from(data.original));
  }

  // The pinned Workspace has the paste review only. Use it as a reader;
  // the source-backed confirmation above is deliberately an API action.
  await page.goto('/supplier-confirmations');
  await page.getByLabel('Plan ID').fill(purchase.plan);
  await page.getByLabel('Source excerpt').fill(evidence.text);
  await page.getByRole('button', { name: 'Preview evidence', exact: true }).press('Enter');
  const review = page.getByRole('region', { name: 'Review the supplier confirmation' });
  await expect(review).toContainText(purchase.requestedDate);
  await expect(review.locator('dt').filter({ hasText: 'Current confirmed date' }).locator('..').locator('dd'))
    .toHaveText(purchase.confirmedDate);
  await expect(review.getByRole('button', { name: 'Confirm and apply date' })).toHaveCount(0);
  await page.screenshot({ path: join(fixture('DOCUMENTS_ARTIFACTS'), 'reader-date-preview.png') });
  expect(await request(`/v2${confirmation}`, 200)).toEqual(current);
});
