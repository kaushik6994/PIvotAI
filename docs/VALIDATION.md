# Validation results

The original baseline below was validated in the development workspace with Node.js 24.19.0, Python 3.12.14, and Chromium. These checks demonstrate the included local and single-container workflows; the separate local Gemini correction verification is recorded at the end of this document.

| Check | Result |
| --- | --- |
| Frozen JavaScript installation + Python setup + production build | Passed, including repeating the saved install script |
| Backend test suite | 247 passed after adding native Gemini support |
| Browser workflows | 9 passed: sample correction and retrieval; real upload/rejection/deletion; rules-document upload/activation invalidating search; authoring a rules document; freeform requirements staying unverified without AI; mobile navigation and document creation; incomplete review leading to AI setup; configured/connected/quota-error connection states; Gemini provider display and connection result |
| TypeScript and Vite production build | Passed |
| Python dependency consistency | No broken requirements |
| npm dependency audit | No known vulnerabilities reported |
| Python dependency audit | No known vulnerabilities reported after updating pytest and python-dotenv |
| Docker image build and Compose validation | Passed with TLS verification enabled |
| Hardened production container | Verified non-root execution, read-only root filesystem, static assets, and security headers |
| Production authentication | Verified unauthenticated rejection and manager-only rule changes |
| Production document workflow | Verified correction, evaluation, gated ingestion, and retrieval |
| Persistence | Verified document data and search after container restart |

Backend coverage includes weighted/critical rules, exact thresholds, stale evaluations, concurrent edits during AI operations, role keys, malformed requests, bounded uploads and regex matching, supported extractors, compressed/Office XML attack cases, provider response validation, citation checks, and safe fix previews.

Document-rulebook coverage includes real TXT/PDF/DOCX extraction, source retention, preview expiration and size limits, manager-only activation, stale/tampered preview rejection, preservation of existing database data, whole-document context, conditional and negative requirements, threshold parsing, and rejecting rulebook quotes as proof of candidate compliance. Docker checks listed above are from the original baseline; this focused update was validated with the backend/browser suites and production web build. Deployment files and dependencies did not change.

The AI setup update also covers pagination/running-header filtering, wrapped PDF paragraphs, preserving repeated descriptive and numeric requirements, bounded review batches, missing/duplicate/mismatched provider result IDs, unverified reviews having no final score, manager-only connection diagnostics, and the complete failed-review → proposed rewrite → saved edit → fresh passing review → ingestion → cited-answer sequence using controlled provider responses. The updated Settings page was also checked at a 390-pixel mobile width with no page overflow. One existing Starlette TestClient deprecation warning remains; it does not fail the suite.

Native Gemini tests additionally verify the actual `generateContent` URL and JSON payload through mocked HTTP transport, private key headers, automatic support for the previous Google `/v1beta/openai` configuration, model and URL validation, TLS/proxy preservation, bounded retries and output, blocked/truncated/malformed responses, and unchanged OpenAI-compatible requests for other providers. The complete document-review, rewrite, ingestion, and cited-answer journey is exercised through the native transport. These controlled tests do not establish that a particular Google account has generation access or free quota.

AI tests use controlled provider responses and HTTP transport mocks. The original baseline did not test live semantic reviews, AI rewrites, or generated answers because no AI credential was supplied in that workspace. A subsequent live correction replay is described below; it does not establish live review or question-answering behavior. Structural checks cannot verify external facts or citation accuracy, and model output still requires human judgment.

Screenshots in `docs/screenshots` show the actual running application with its explicitly labelled sample. The mobile regression includes a populated document table; it scrolls inside its container without widening the page. Audits describe the advisories available at the time of testing and should be repeated when dependencies change.

No external deployment, GitHub push, managed cloud publication, or restoration into a fresh cloud task is claimed by these results.

## Gemini correction verification — 2026-12-01

Executed in the existing Mac project with its installed Python 3.14 environment:

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest backend/tests -q -p no:cacheprovider
```

Result: **272 passed**, with one existing Starlette/httpx deprecation warning. New cases cover exact rolling-alias transport, retry recovery/exhaustion, permanent errors, Retry-After, timeout/retry-window limits, malformed/oversized error bodies, invalid Unicode, privacy-safe diagnostics, error HTTP status mapping, and unchanged stored data and approval gates after failures.

The actual saved correction was replayed through `suggest_fixes` and Google's native API using the existing `gemini-flash-lite-latest` configuration. The 19,345-byte request retained its 12,000-token output ceiling and full 16,797-character source. Three attempts returned HTTP 503 / `UNAVAILABLE` with provider-overload classification; the fourth returned HTTP 200. The response passed the existing correction validators and produced a preview with one change. Before the retry fix, the same request had exhausted both original attempts with 503. See [safe diagnostics and retries](GEMINI_SETUP.md#safe-correction-diagnostics-and-retries).

The replay read SQLite in read-only mode and never accepted or saved the proposal. SHA-256 comparison of `.env` and a logical database dump confirmed unchanged settings, documents, rulebook, and other stored records after the tests and replay. Neither document text nor keys were logged. Tests used temporary databases and fake credentials.

Not verified in this focused update: the browser click flow, applying the live preview, fresh live evaluation/ingestion, all possible factual inventions in model prose, or future Google availability. The preserved validators and mandatory human review remain necessary. No frontend build, dependency audit, or deployment checks were repeated for this backend-only change.
