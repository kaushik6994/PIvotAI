import { test, expect, type APIRequestContext } from '@playwright/test';

let initialPolicy: Record<string, unknown>;
test.beforeAll(async ({ request }) => {
  const policy = await (await request.get('/api/policy')).json();
  initialPolicy = { name: policy.name, rules: policy.rules, threshold: policy.threshold };
});
test.beforeEach(async ({ request }) => {
  const documents = await (await request.get('/api/documents')).json();
  for (const doc of documents) await request.delete(`/api/documents/${doc.id}`);
  expect((await request.put('/api/policy', { data: initialPolicy })).ok()).toBeTruthy();
});

async function ingestSample(request: APIRequestContext) {
  const doc = await (await request.post('/api/demo')).json();
  await request.patch(`/api/documents/${doc.id}`, {
    data: { text: doc.text.replace('Editorial note: TBD', '') },
  });
  expect((await request.post(`/api/documents/${doc.id}/evaluate`)).ok()).toBeTruthy();
  expect((await request.post(`/api/documents/${doc.id}/ingest`)).ok()).toBeTruthy();
  return doc;
}

test('sample: inspect gaps, preview a fix, review, ingest, and retrieve persisted sources', async ({
  page,
  request,
}) => {
  const browserErrors: string[] = [];
  page.on('pageerror', (error) => browserErrors.push(error.message));
  await page.goto('/');
  await expect(page.getByRole('heading', { name: /Good documents/ })).toBeVisible();
  await page.locator('.hero-card').getByRole('button', { name: 'Try a sample' }).click();
  await expect(page.getByRole('heading', { name: /Employee onboarding/i })).toBeVisible();
  const addButton = page.getByRole('button', { name: /Add to knowledge base/ });
  await expect(addButton).toBeDisabled();
  await expect(page.getByText('Resolve unfinished notes', { exact: true })).toBeVisible();
  const before = await page.getByRole('textbox', { name: 'Document content' }).inputValue();
  expect(before).toContain('TBD');
  await page.getByRole('button', { name: 'Preview suggested fixes' }).click();
  const preview = page.getByRole('dialog', { name: 'Your suggested improvements' });
  await expect(preview).toBeVisible();
  const documents = await (await request.get('/api/documents')).json();
  expect(documents[0].text).toBe(before);
  await preview.getByRole('button', { name: 'Apply to editor' }).click();
  await expect(page.getByRole('textbox', { name: 'Document content' })).not.toHaveValue(/TBD/);
  await page.getByRole('button', { name: 'Review again' }).click();
  await expect(addButton).toBeEnabled();
  await addButton.click();
  await expect(page.getByRole('button', { name: 'In knowledge base', exact: true })).toBeDisabled();
  await page
    .getByRole('navigation', { name: 'Main navigation' })
    .getByRole('button', { name: /Knowledge base/ })
    .click();
  await page.getByRole('textbox', { name: 'Search knowledge base' }).fill('onboarding');
  await page.getByRole('button', { name: 'Search knowledge base', exact: true }).click();
  await expect(page.locator('.source-card').first()).toContainText('People Operations');
  await page.reload();
  await expect(
    page.getByRole('navigation').getByRole('button', { name: /Knowledge base/ }),
  ).toContainText('1');
  expect(browserErrors).toEqual([]);
});

test('real text upload is reviewed, blocked when incomplete, and removable', async ({
  page,
  request,
}) => {
  await page.goto('/');
  await page.getByLabel('Upload document file').setInputFiles({
    name: 'project-notes.txt',
    mimeType: 'text/plain',
    buffer: Buffer.from('A short incomplete draft about an upcoming project.'),
  });
  await expect(page.getByRole('heading', { name: 'project-notes', exact: true })).toBeVisible();
  await page.getByRole('button', { name: 'Run quality review' }).click();
  await expect(page.getByRole('button', { name: /Add to knowledge base/ })).toBeDisabled();
  const docs = await (await request.get('/api/documents')).json();
  expect((await request.post(`/api/documents/${docs[0].id}/ingest`)).status()).toBe(409);
  await page.getByRole('button', { name: 'Delete document', exact: true }).click();
  await page
    .getByRole('dialog', { name: 'Delete this document?' })
    .getByRole('button', { name: 'Delete document', exact: true })
    .click();
  await expect(page.getByRole('heading', { name: /Every document/ })).toBeVisible();
  expect(await (await request.get('/api/documents')).json()).toEqual([]);
});

test('changing a rulebook invalidates old approvals and searchable content', async ({
  page,
  request,
}) => {
  await ingestSample(request);
  await page.goto('/');
  await page.getByRole('navigation').getByRole('button', { name: 'Rulebook', exact: true }).click();
  await expect(page.getByRole('button', { name: 'Create a rules document', exact: true })).toBeVisible();
  await expect(page.getByRole('spinbutton')).toHaveCount(0);
  await expect(page.getByRole('combobox')).toHaveCount(0);
  await expect(page.getByRole('textbox')).toHaveCount(0);
  await page.getByLabel('Upload rules document file').setInputFiles({
    name: 'manager-standard.txt',
    mimeType: 'text/plain',
    buffer: Buffer.from('# Manager standard\nPass threshold: 90%\nMust include a section named "Purpose".\nMust contain at least 250 words.'),
  });
  await expect(page.getByRole('button', { name: 'Use this rulebook', exact: true })).toBeVisible();
  expect((await (await request.get('/api/library')).json()).document_count).toBe(1);
  await page.getByRole('button', { name: 'Use this rulebook', exact: true }).click();
  const dialog = page.getByRole('dialog');
  await expect(dialog).toContainText(/review/i);
  await dialog.getByRole('button', { name: 'Activate rulebook', exact: true }).click();
  await expect
    .poll(async () => (await (await request.get('/api/library')).json()).document_count)
    .toBe(0);
  const docs = await (await request.get('/api/documents')).json();
  expect(docs[0].evaluation).toBeNull();
  expect((await request.post(`/api/documents/${docs[0].id}/ingest`)).status()).toBe(409);
  const policy = await (await request.get('/api/policy')).json();
  expect(policy.threshold).toBe(90);
  expect(policy.source_document.filename).toBe('manager-standard.txt');
  await page.reload();
  await page.getByRole('navigation').getByRole('button', { name: 'Rulebook', exact: true }).click();
  await expect(page.getByText('manager-standard.txt', { exact: true }).first()).toBeVisible();
});

test('author a rules document without individual rule fields and use it to review content', async ({ page, request }) => {
  await page.goto('/');
  await page.getByRole('navigation').getByRole('button', { name: 'Rulebook', exact: true }).click();
  await page.getByRole('button', { name: 'Create a rules document', exact: true }).click();
  await page.getByRole('textbox', { name: 'Rules document content', exact: true }).fill('# Team standard\nPass threshold: 80%\nMust include the phrase "Owner:".\nMust contain at least 20 words.');
  await expect(page.getByRole('spinbutton')).toHaveCount(0);
  await expect(page.getByRole('combobox')).toHaveCount(0);
  await page.getByRole('button', { name: 'Preview rules document', exact: true }).click();
  await page.getByRole('button', { name: 'Use this rulebook', exact: true }).click();
  await page.getByRole('dialog').getByRole('button', { name: 'Activate rulebook', exact: true }).click();
  await expect.poll(async () => (await (await request.get('/api/policy')).json()).name).toBe('Team standard');
  const doc = await (await request.post('/api/documents', { data: { title: 'Team guide', text: 'Owner: People Operations\nThis guide describes how every new colleague can locate important tools and the approved process for seeking help during their first working week.' } })).json();
  const reviewed = await (await request.post(`/api/documents/${doc.id}/evaluate`)).json();
  expect(reviewed.evaluation.passed).toBe(true);
  expect((await request.post(`/api/documents/${doc.id}/ingest`)).ok()).toBeTruthy();
});

test('freeform requirements stay visible and cannot pass without AI verification', async ({ page, request }) => {
  await page.goto('/');
  await page.getByRole('navigation').getByRole('button', { name: 'Rulebook', exact: true }).click();
  await page.getByLabel('Upload rules document file').setInputFiles({ name: 'research-policy.txt', mimeType: 'text/plain', buffer: Buffer.from('# Research quality\nAll scientific claims must be backed by credible sources and acknowledge limitations.') });
  await expect(page.getByRole('button', { name: 'Use this rulebook', exact: true })).toBeVisible();
  await expect(page.getByText(/AI/).first()).toBeVisible();
  await page.getByRole('button', { name: 'Use this rulebook', exact: true }).click();
  await page.getByRole('dialog').getByRole('button', { name: 'Activate rulebook', exact: true }).click();
  await expect.poll(async () => (await (await request.get('/api/policy')).json()).source_document?.filename).toBe('research-policy.txt');
  const doc = await (await request.post('/api/documents', { data: { title: 'Unverified study', text: 'A claim about scientific results with no supporting evidence.' } })).json();
  const reviewed = await (await request.post(`/api/documents/${doc.id}/evaluate`)).json();
  expect(reviewed.evaluation.results.some((result: {status:string}) => result.status === 'unverified')).toBe(true);
  expect((await request.post(`/api/documents/${doc.id}/ingest`)).status()).toBe(409);
});

test('mobile navigation and forms remain usable without horizontal overflow', async ({
  page,
  request,
}) => {
  await request.post('/api/demo');
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/');
  await expect(page.getByRole('heading', { name: /Good documents/ })).toBeVisible();
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
  ).toBeTruthy();
  await page.getByRole('button', { name: 'Open navigation' }).click();
  await page
    .getByRole('navigation')
    .getByRole('button', { name: /^Documents/ })
    .click();
  await page.getByRole('button', { name: 'Write a document' }).click();
  await page
    .getByRole('textbox', { name: 'Document title', exact: true })
    .fill('Mobile research notes');
  await page
    .getByRole('textbox', { name: 'Your content' })
    .fill('Draft research content for reviewing and editing on a small screen.');
  await page.getByRole('button', { name: 'Create document', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Mobile research notes' })).toBeVisible();
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
  ).toBeTruthy();
});
