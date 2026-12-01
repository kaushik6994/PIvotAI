# PIvotAI

**Good documents. Trusted answers.**

A complete local web application for reviewing documents against your own rules before they enter a searchable knowledge base. Built for company policies, research and student projects, client reports, and your own document standards.

![PIvotAI workspace](docs/screenshots/workspace.png)

## Run in VS Code

Install **Node.js 22.12 or newer** and **Python 3.11 or newer**, then open this repository folder in VS Code.

```bash
npm ci
npm run setup
npm run dev
```

Open the local address printed by Vite (port **5173**). The API runs on port **8000**. Keep that terminal running; press Ctrl+C to stop both services. No database account, Docker, or AI key is needed for the local rules-and-search workflow.

`npm run setup` creates a Python virtual environment and installs the backend requirements. On Windows, install Python with its `py` launcher. On Linux/macOS, ensure `python3` is available. If Linux reports that `venv` is unavailable, install your distribution's `python3-venv` package.

JavaScript packages are locked in `package-lock.json`; Python dependencies, including their transitive dependencies, are pinned in `backend/requirements.lock.txt`. The shorter `backend/requirements.txt` lists direct requirements for maintenance.

For meaning-based review of uploaded rulebooks, configure OpenAI using [the step-by-step setup guide](docs/OPENAI_SETUP.md). Copy `.env.example` to `.env` if `.env` does not already exist. Configuration is loaded when the API starts, so restart after changes. Do not commit `.env`.

VS Code tasks are included for development, build, and tests. Select the `.venv` interpreter for Python debugging. Run `npm run dev:web` separately if you launch the API with the included debugger.

## Try the complete workflow

1. Choose **Try a sample** in the workspace, or upload your own document.
2. Review the score and the evidence for each rule. A score is compliance with the configured checks, **not a guarantee of truth, legality, or document quality**.
3. Edit the document or request suggested fixes. Suggestions are a preview: applying them does not approve the document. Missing facts must be supplied by you.
4. Save and run another review. Every enabled must-pass rule must pass, and the weighted score must meet the threshold.
5. Add the approved document to the knowledge base. Search then returns matching source passages. With AI configured, answers are generated from those retrieved passages with numbered citations.
6. Open **Rulebook** and upload your rules as a PDF, Word document, or another supported file. You can also choose **Create a rules document** and write or paste the standard in one document editor. Preview the full document, then choose **Use this rulebook → Activate rulebook**. Activating a new rules document invalidates existing reviews and removes documents from search until reviewed and ingested again.

The sample is created only when requested, is clearly labelled, and goes through the real evaluation pipeline. Dashboard numbers always come from the database.

![Document-based Rulebook: upload a file or write a rules document](docs/screenshots/rulebook.png)

![Document review with detailed findings and an editable document](docs/screenshots/review.png)

## What is included

- React + TypeScript interface, responsive layouts, local fonts, keyboard-accessible controls, and clear loading/error/empty states.
- A document-based rulebook: upload your standard or author it in one editor, with no individual rule fields, dropdowns, weights, or threshold sliders to fill out.
- Source-backed checks for required/prohibited phrases, required sections, minimum length, and optional AI interpretation. Existing legacy rulebooks continue to work.
- Server-enforced approval gate with document/policy revisions and critical checks. Calling the ingestion API directly cannot bypass failed or stale reviews.
- Document editor, fix previews, re-evaluation, deletion, and text export.
- Persistent SQLite database, transactionally maintained FTS5 search index, source citations, and an activity trail.
- Reviewer/manager access keys, production configuration checks, upload limits, archive safeguards, and same-origin API use.
- Docker deployment, VS Code tasks, Python tests, and browser tests.

### Supported files

PDF, DOCX, PPTX, XLSX, TXT, Markdown, CSV, JSON, and HTML. Maximum upload: **15 MB**; maximum extracted text: **200,000 characters**. Password-protected files, old binary `.doc`/`.xls`/`.ppt`, image-only PDFs, and arbitrary file types are not supported. Run OCR on scans before uploading. Extraction normalizes content to text; editing and downloading do not preserve original page layout, spreadsheet formatting, images, or Word styling. Raw uploaded files are discarded after extraction.

### Scoring and retrieval

The uploaded rules document becomes the active source of requirements. A clear line such as `Pass threshold: 90%` sets the threshold; otherwise the current threshold is preserved. New document-derived checks use equal weights. Use an explicit `Critical:` prefix for a requirement that must pass regardless of total score. The preview shows how requirements will be applied before activation.

Simple, unambiguous requirements can be checked locally. Freeform, conditional, or meaning-based requirements remain AI checks; they are **not silently omitted or treated as passing** without an AI provider. Both the candidate document and the relevant full rulebook context are sent to the configured provider for these checks. See [the document-rulebook guide](docs/RULEBOOK.md) and the downloadable example in the app for a demo that works without credentials.

```text
score = 100 × sum(weights of passing enabled rules) / sum(weights of all enabled rules)
```

The score is only published when every check has been assessed. If any check is unverified, the review is incomplete, its score is `null`, and it is excluded from the dashboard average. Unverified checks are separate from document gaps. Ingestion requires the current evaluation, sufficient score, all critical rules passing, and no unverified checks. Required-section checks inspect structure and content; literal checks inspect text. They cannot establish the correctness of a scientific claim or validate an external source. Use precise rules and human review for consequential documents.

Retrieval uses **SQLite FTS5 keyword search with BM25 ranking**, not semantic vector embeddings. This is a useful zero-service retrieval backend for local and small-team deployments. AI generation over these retrieved chunks forms the optional RAG workflow. Queries using unrelated synonyms may need rewording. A vector/hybrid search adapter is a sensible future extension for larger collections.

## Enable AI

The app supports Google's native Gemini API and providers that support the OpenAI chat-completions API. For Gemini, including an eligible free-tier project, follow [Gemini setup](docs/GEMINI_SETUP.md). Free availability and usage limits depend on the provider, model, and project.

For OpenAI-compatible providers, set these in `.env`:

```dotenv
AI_API_KEY=your-provider-key
AI_BASE_URL=https://api.openai.com/v1
AI_MODEL=gpt-4o-mini
```

Restart the API, then open **Settings → Check AI connection**. A configured key alone does not prove that the account has access or credit. The connection check sends a small test request with no document content; it reports authentication, quota, network, and response problems. OpenAI API billing is separate from a ChatGPT subscription. See [OpenAI setup and troubleshooting](docs/OPENAI_SETUP.md).

For Google, both `https://generativelanguage.googleapis.com/v1beta` and the earlier `/v1beta/openai` address select the native Gemini adapter. The server calls `generateContent`, sends the key only in a private request header, and validates JSON output before using it. Settings identifies this provider as **Gemini (direct API)** so you can confirm the running server has loaded the update. The app does not automatically switch models or enable billing.

AI adds semantic rule assessments, proposed text revisions, and grounded answers over search results. Semantic checks are sent in bounded batches with the complete source rulebook; returned decisions must match the requested checks, and passing quotes must occur in the candidate document. Model availability depends on your provider account. Document text and relevant retrieved excerpts are sent to that provider when those features run. Provider charges and data-retention policies apply. Keep credentials server-side; the browser never receives the AI key.

Without a key, deterministic checks, manual editing, safe local suggestions, ingestion of documents passing those checks, and source search work. AI rules remain unverified and block ingestion; they are never silently treated as passing. Local fixes do not invent owners, dates, references, or missing content. Provider failures leave reviews incomplete and show a useful reason, rather than assigning a misleading failure score.

## Commands

| Command | Purpose |
| --- | --- |
| `npm ci` | Install the pinned JavaScript dependencies |
| `npm run setup` | Create `.venv` and install Python dependencies |
| `npm run dev` | Start frontend and API with reload |
| `npm run typecheck` | Check TypeScript |
| `npm run build` | Type-check and build the frontend |
| `npm start` | Serve the built app and API together on port 8000 |
| `npm test` | Run the Python tests |
| `npm run test:e2e` | Run browser workflow tests; see below |

For browser tests, run `npx playwright install chromium` once. You can instead set `PLAYWRIGHT_CHROMIUM_EXECUTABLE` to an installed Chromium binary. The test configuration starts isolated API and web servers automatically and does not use your development database.

See [validation results](docs/VALIDATION.md) for the checks completed during development and their limits.

## Data and deployment

The database lives in `data/pivotai.sqlite3` by default, with SQLite WAL files alongside it. Set `PIVOT_DATA_DIR` to a persistent directory to change this. Restarting preserves data. Deleting a document removes its stored text and search chunks. The activity log retains the event and document title; see [deployment and privacy notes](docs/DEPLOYMENT.md) for retention and backup guidance.

For a single-host deployment:

1. Copy `.env.example` to `.env`.
2. Generate **two different random keys**, each at least 32 characters, and set `PIVOT_API_KEY` and `PIVOT_MANAGER_KEY`. For example, run `python3 -c "import secrets; print(secrets.token_urlsafe(32))"` twice in your own terminal.
3. Run `docker compose up --build -d`.
4. Access port 8000 locally and sign in with a reviewer or manager key. Put an HTTPS reverse proxy in front before making it public.

Docker runs as a non-root user, persists data in a named volume, and requires authentication. This is a **single-workspace, single-instance baseline**, not a multi-tenant enterprise service. Shared keys do not provide individual user attribution, SSO, invitations, or per-document permissions. Read [deployment guidance](docs/DEPLOYMENT.md) before hosting sensitive company documents.

## Repository layout

```text
frontend/src/        React views, shared API client, styles
backend/app/         FastAPI, rules, extraction, SQLite, optional AI
backend/tests/       API, security, extraction and AI contract tests
tests/              Browser workflow tests
scripts/            Cross-platform development and test launchers
docs/               API contract and deployment notes
.vscode/            VS Code tasks and debugger configuration
```

## Upload to GitHub

The repository is configured for `kaushik6994/PIvotAI`. Review your files and check that `.env`, `.venv`, `node_modules`, and `data` are ignored. Then commit and push from VS Code Source Control, or use:

```bash
git add .
git commit -m "Build PIvotAI document quality workspace"
git branch -M main
git push -u origin main
```

These commands are for the initial empty repository. If you have since added remote commits, fetch and reconcile them before pushing. Never force-push to discard existing work.
