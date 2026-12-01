import { expect, test } from '@playwright/test';

let initialPolicy: Record<string, unknown>;
test.beforeAll(async ({ request }) => {
  const policy = await (await request.get('/api/policy')).json();
  initialPolicy = { name: policy.name, rules: policy.rules, threshold: policy.threshold };
});
test.beforeEach(async ({ request }) => {
  const docs = await (await request.get('/api/documents')).json();
  for (const doc of docs) await request.delete(`/api/documents/${doc.id}`);
  expect((await request.put('/api/policy', { data: initialPolicy })).ok()).toBeTruthy();
});
test.afterAll(async ({ request }) => {
  await request.put('/api/policy', { data: initialPolicy });
  const docs = await (await request.get('/api/documents')).json();
  for (const doc of docs) await request.delete(`/api/documents/${doc.id}`);
});

test('a missing AI connection shows an incomplete review and leads to private setup instructions', async ({
  page,
  request,
}) => {
  const draft = await (
    await request.post('/api/policy/preview-text', {
      data: {
        text: '# Research standard\nEvery conclusion must explain its supporting evidence and limitations.',
      },
    })
  ).json();
  expect(
    (await request.post('/api/policy/activate', { data: { draft_id: draft.id } })).ok(),
  ).toBeTruthy();
  const doc = await (
    await request.post('/api/documents', {
      data: { title: 'Pending research review', text: 'A conclusion that still needs review.' },
    })
  ).json();
  const response = await request.post(`/api/documents/${doc.id}/evaluate`);
  expect(response.ok()).toBeTruthy();
  expect((await response.json()).score).toBeNull();

  await page.goto('/');
  await page.getByRole('button', { name: `Open ${doc.title}`, exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Review incomplete', exact: true })).toBeVisible();
  await expect(page.locator('.review-summary .score-ring')).toContainText('—');
  await expect(page.locator('.review-summary .score-ring')).not.toContainText('0%');
  await expect(page.getByRole('button', { name: /^Gaps to close/ })).toContainText('0');
  await expect(page.getByRole('button', { name: /^Not verified/ })).toContainText('1');
  await expect(page.getByRole('button', { name: /Add to knowledge base/ })).toBeDisabled();
  expect((await request.post(`/api/documents/${doc.id}/ingest`)).status()).toBe(409);

  await page.getByRole('button', { name: 'Open AI settings', exact: true }).click();
  const card = page
    .locator('.settings-card')
    .filter({ has: page.getByRole('heading', { name: 'AI assistance', exact: true }) });
  await expect(card).toContainText('AI_API_KEY');
  await expect(card).toContainText('https://api.openai.com/v1');
  await expect(card).toContainText('npm run dev');
  await expect(card.getByRole('textbox')).toHaveCount(0);
  await expect(
    card.getByRole('button', { name: 'Check AI connection', exact: true }),
  ).toBeDisabled();
});

test('controlled connection responses distinguish configured, connected and quota errors', async ({
  page,
}) => {
  // These responses are browser fixtures, not a claim of a live provider connection.
  await page.route('**/api/settings', async (route) => {
    const response = await route.fetch();
    await route.fulfill({
      response,
      json: { ...(await response.json()), ai_enabled: true, ai_model: 'gpt-4o-mini' },
    });
  });
  let diagnosticCalls = 0;
  await page.route('**/api/settings/ai/check', async (route) => {
    diagnosticCalls += 1;
    expect(route.request().method()).toBe('POST');
    expect(route.request().postData()).toBeNull();
    await route.fulfill(
      diagnosticCalls === 1
        ? {
            status: 200,
            json: {
              status: 'connected',
              model: 'gpt-4o-mini',
              message: 'The AI model responded successfully. Document reviews are ready.',
            },
          }
        : {
            status: 502,
            json: {
              detail:
                'The AI provider is rate-limited or out of quota. Check the provider account and try again later.',
            },
          },
    );
  });
  await page.goto('/');
  await page.getByRole('button', { name: 'Settings', exact: true }).click();
  const card = page
    .locator('.settings-card')
    .filter({ has: page.getByRole('heading', { name: 'AI assistance', exact: true }) });
  await expect(card).toContainText('Key configured');
  await expect(card).toContainText('Not checked');
  const check = card.getByRole('button', { name: 'Check AI connection', exact: true });
  await check.click();
  await expect(card).toContainText(
    'The AI model responded successfully. Document reviews are ready.',
  );
  await check.click();
  await expect(card).toContainText('rate-limited or out of quota');
  await expect(card).not.toContainText(
    'The AI model responded successfully. Document reviews are ready.',
  );
  await expect(card.getByRole('textbox')).toHaveCount(0);
  expect(diagnosticCalls).toBe(2);
});

test('Gemini settings show the loaded provider and direct API connection result', async ({
  page,
}) => {
  // Browser fixtures verify display; backend transport tests verify native requests.
  await page.route('**/api/settings', async (route) => {
    const response = await route.fetch();
    await route.fulfill({
      response,
      json: {
        ...(await response.json()),
        ai_enabled: true,
        ai_model: 'gemini-2.5-flash-lite',
        ai_provider: 'gemini',
      },
    });
  });
  await page.route('**/api/settings/ai/check', (route) =>
    route.fulfill({
      status: 200,
      json: {
        status: 'connected',
        provider: 'gemini',
        model: 'gemini-2.5-flash-lite',
        message: 'The AI model responded successfully. Document reviews are ready.',
      },
    }),
  );
  await page.goto('/');
  await page.getByRole('button', { name: 'Settings', exact: true }).click();
  const card = page
    .locator('.settings-card')
    .filter({ has: page.getByRole('heading', { name: 'AI assistance', exact: true }) });
  await expect(card).toContainText('Gemini (direct API)');
  await expect(card).toContainText('https://generativelanguage.googleapis.com/v1beta');
  await expect(card).toContainText('gemini-2.5-flash-lite');
  await expect(card.getByRole('textbox')).toHaveCount(0);
  await card.getByRole('button', { name: 'Check AI connection', exact: true }).click();
  await expect(card).toContainText('AI connection verified');
  await expect(card).toContainText('Gemini (direct API)');
});
