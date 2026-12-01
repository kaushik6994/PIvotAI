# Connect Gemini

Use a Google Gemini API key from Google AI Studio, a Gemini API base address, and a Gemini text model together. An OpenAI key or GPT model name cannot be used with Google's endpoint.

## Configuration

In the project-root `.env` beside `package.json`, set:

```dotenv
AI_API_KEY=your_private_gemini_key
AI_BASE_URL=https://generativelanguage.googleapis.com/v1beta
AI_MODEL=gemini-2.5-flash-lite
```

The model is an example. Confirm it is available for your project in Google AI Studio and that the project has usable quota. Keep one line per setting. Never put the actual key into a screenshot, chat, frontend code, or GitHub.

If you already use `https://generativelanguage.googleapis.com/v1beta/openai`, this update recognizes it and uses Google's native API automatically. Your existing key can stay in `.env`. Other providers continue to use their OpenAI-compatible endpoint.

Save `.env`, then restart the existing running development process with **Control+C → npm run dev** in the same terminal. Keep that terminal running. Starting a second copy causes a port conflict. In the app, open **Settings → Refresh configuration**. Confirm the provider says **Gemini (direct API)** and the intended model is shown, then select **Check AI connection**.

A successful connection check verifies one small model request. A model list response only confirms catalog access; it does not establish generation access, available free quota, or successful document processing.

## Apply the small patch to an existing installation

Keep a backup of your source folder if you have made your own code changes. Download `PIvotAI-Gemini-fix.zip` into your Mac's Downloads folder. Open a new VS Code terminal in the existing `PIvotAI-ai-setup-fix` project and run:

```bash
unzip -o "$HOME/Downloads/PIvotAI-Gemini-fix.zip" -d .
```

This archive has relative paths such as `backend/app/intelligence.py` and `frontend/src/App.tsx`. It updates source and documentation in place. It contains no `.env`, database, dependency folders, or package changes, so your private settings and documents are preserved and dependencies do not need reinstalling.

If `npm run dev` is already running in another terminal, its backend reload and frontend refresh will pick up the changed files. Wait a few seconds, refresh the browser, then open Settings and confirm **Gemini (direct API)**. Do not start a second development server. If the application was stopped, start it once with `npm run dev`.

## Understanding errors

| Message | Meaning and next step |
| --- | --- |
| Invalid Gemini model ID | Replace a GPT name, typo, or full URL in `AI_MODEL` with an exact Gemini model ID. |
| Native Gemini HTTP 404 | Google could not find the requested model/resource for this generation request. Check the model and project's generation access. The model catalog alone is insufficient proof. |
| Temporarily unavailable / HTTP 503 | Google could not serve this request. The app retries transient failures with backoff. If retries are exhausted, try again later and use the diagnostic ID to find the safe server log. A successful small connection check does not guarantee a document correction will succeed. |
| Rejected access | Check the Gemini key, its API restrictions, and project permissions. |
| Rate-limited / out of quota | Check the model's quota in Google AI Studio. Free quotas are limited and may not be available for every model or project. |
| Response incomplete / invalid structured response | The model did not return a complete usable JSON response. Try a smaller sample document and a supported text model. |
| Safety/content controls | Google blocked the content. The app keeps the original unchanged; review the text or edit manually. |

The correction endpoint returns HTTP 503 for exhausted transient upstream failures, and HTTP 502 for other provider failures such as 404. HTTP errors include a local diagnostic ID in the message and `X-AI-Diagnostic-ID` response header. A failed suggestion leaves the original document unchanged.

## Safe correction diagnostics and retries

Native Gemini requests have at most four attempts, with delays starting at approximately 1, 2, and 4 seconds plus jitter. Retries cover HTTP 429/500/502/503/504 and network failures. `Retry-After` is honored; waits over 20 seconds are left to the user. A 90-second retry window prevents starting further retries after that budget; network timeouts still apply per operation, so this is not a strict end-to-end time guarantee. Permanent client errors, malformed output, and failed factual validations are not retried. The configured model, prompt, and output limit remain identical across retries. This follows [Google's retry guidance](https://aistudio.google.com/docs/troubleshooting#retry-strategy).

The `backend.app.intelligence` logger emits `ai_request` JSON records at WARNING for failed attempts and INFO for successful structured responses. Fields include a random diagnostic ID, fixed operation name, provider/model, request bytes, document character and finding counts, output limit, attempt, elapsed time, HTTP status, and allowlisted provider error categories. It never records keys, request/response bodies, document text, finding text, titles, raw provider messages, or arbitrary exception details. A transport success still must pass the correction validators before a preview is returned.

On 2026-11-30, the actual saved correction request using `gemini-flash-lite-latest` failed twice with HTTP 503 / `UNAVAILABLE`, classified from Google's message as provider overload. It contained 16,797 document characters and one failed finding; the wire request was 19,345 bytes with a 12,000-token output ceiling. On 2026-12-01, the unchanged request with the revised retry policy received 503 three times, then HTTP 200 on attempt four. It passed the existing preview validators with one proposed change. No proposal was applied. This verifies recovery for that live request, not guaranteed future provider availability or the factual correctness of every model edit.

## Free-tier use and validation

Selecting Gemini does not create free quota or enable billing. Keep the Google project on its free tier if you want to avoid API purchases, and confirm the selected model has remaining free quota. Free-tier data-use terms can differ from paid services; use fictional or non-sensitive demo documents until you have checked the terms for your intended data.

The native adapter uses `generateContent` with structured JSON output, separate system instructions and document data, bounded requests, and private key headers. Gemini 2.5 Flash thinking is disabled for the configured text models to avoid exhausting a small connection probe's output allowance. Returned evidence and edits still pass the application's existing validation, and ingestion still requires a fresh passing review.

The automated tests exercise the native HTTP payload and response parser, connection checks, correction previews, saved edits, fresh evaluation, ingestion, and cited retrieval using controlled provider responses. Additional tests cover retry exhaustion/recovery, diagnostic redaction, server retry delays, and unchanged stored data after failed corrections. The separate live correction replay described above used the existing local configuration without changing `.env`, the database, documents, or rulebook. Browser acceptance, saved edits, and subsequent live evaluation were not part of that replay.
