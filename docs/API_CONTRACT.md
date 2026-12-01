# PIvotAI implementation contract

The browser is React + TypeScript + Vite. The API is Python FastAPI, SQLite and FTS5. All routes below are under `/api`. Dates are UTC ISO strings. JSON errors have `detail` (string). API data is real and persisted. No synthetic metrics. No sample documents are created until the user requests `/demo`.

## Models

Rule: `{id:string,name:string,description:string,kind:'required_text'|'forbidden_text'|'min_words'|'required_section'|'pattern'|'ai_review',value:string,weight:number,critical:boolean,enabled:boolean}`. Values are case-insensitive literal phrases for text checks, heading for sections, positive integer for min_words, regex for pattern, and review instruction for ai_review. Pattern requires a match. Regex evaluation must be bounded and safe. Critical checks must pass regardless of total score. Unverified AI checks block ingestion.

Policy: `{name:string,threshold:number,revision:number,rules:Rule[],updated_at:string,source_document?:PolicySource|null}`. Score is the sum of passed active rule weights / all active rule weights * 100. At least one active rule, valid regex, nonempty relevant values, weights 1..100, threshold 1..100. Rules are audited. Activating a new source document invalidates evaluations and removes previously ingested chunks until documents pass again. The UI clearly communicates this before activation.

PolicySource: `{id:string,title:string,filename:string|null,file_type:string,text:string,word_count:number,created_at:string}`. The complete normalized text of an uploaded or authored standard is retained. Legacy policies without a source remain supported.

PolicyPreview: `{id:string,base_revision:number,name:string,threshold:number,rules:Rule[],source_document:PolicySource,warnings:string[],requires_ai:boolean,created_at:string}`. Stored on the server for at most 24 hours, with at most 20 retained previews. The active policy is unchanged until explicit activation.

RuleResult: `{rule_id:string,name:string,kind:Rule.kind,weight:number,critical:boolean,status:'pass'|'fail'|'unverified',evidence:string,suggestion:string,matched_excerpt:string|null}`.

Evaluation: `{id:string,document_revision:number,policy_revision:number,score:number|null,status:'complete'|'incomplete',counts:{passed:number,failed:number,unverified:number},threshold:number,passed:boolean,summary:string,results:RuleResult[],evaluated_at:string,engine:'rules'|'ai-assisted'}`. Any unverified check makes the score null, status incomplete, and passed false. Legacy stored evaluations are also displayed as incomplete when their results contain unverified checks.

Document: `{id:string,title:string,filename:string|null,file_type:string,status:'draft'|'awaiting_review'|'needs_changes'|'ready'|'ingested',score:number|null,text:string,word_count:number,created_at:string,updated_at:string,revision:number,policy_revision:number|null,evaluation:Evaluation|null,ingested_at:string|null,is_sample:boolean}`.

Activity: `{id:string,action:string,document_id:string|null,title:string,detail:string,created_at:string}`.

Suggestion: `{text:string,changes:string[],engine:'rules'|'ai',warnings:string[]}`. Suggestions never mutate original. Safe deterministic fixes may remove prohibited phrases or redact sensitive patterns; missing facts must be surfaced, not invented. Rule-generated templates/placeholders must NOT be scored as compliant content. AI repairs also must not invent facts. User edits then PATCH and evaluates again.

SearchResult: `{id:string,document_id:string,title:string,excerpt:string,score:number,chunk_index:number}`.

Settings: `{ai_enabled:boolean,ai_model:string|null,ai_provider:'gemini'|'openai-compatible',auth_required:boolean,manager_key_required:boolean,max_upload_mb:number,supported_formats:string[],storage:string,mode:'development'|'production'}`. The provider is a transport label, not proof of a successful connection.

## Routes

- `GET /health` -> `{status:'ok',version:string}` public.
- `GET /settings` -> Settings public (never expose keys or provider URL).
- `POST /settings/ai/check` -> `{status:'connected',provider:'gemini'|'openai-compatible',model:string,message:string}`. Manager-only; makes a small provider request without document data. A configured key alone is not a connection test. Sanitized errors use `detail`, with 503 for missing configuration and 502 for provider failures. Never accepts, returns, or logs an AI key. The detail may identify an upstream 404 even though the app responds with 502; the two status codes refer to different HTTP requests.
- `GET /policy` -> Policy.
- `PUT /policy` body `{name,threshold,rules}` -> Policy. Compatibility API only; clears source_document. The browser uses document-based preparation and activation instead. Manager only if a manager key is configured.
- `POST /policy/preview-upload` multipart `file` -> PolicyPreview. Same supported formats and extraction limits as document uploads. Manager-only; compiles complete statements into local checks and retains freeform/contextual requirements as AI checks.
- `POST /policy/preview-text` body `{text:string}` -> PolicyPreview. Manager-only. Title inferred from document; no individual rule fields.
- `POST /policy/activate` body `{draft_id:string}` -> Policy. Manager-only. Validates stored draft and base revision; atomically updates the standard, invalidates reviews, removes chunks, consumes the preview, and records an audit event. Rejects expired, stale, consumed, or client-tampered previews.
- `GET /documents` -> Document[] newest first.
- `POST /documents` body `{title,text}` -> Document.
- `POST /documents/upload` multipart `file` -> Document. Size capped at 15MB and extracted text 200,000 characters. Supported PDF, DOCX, TXT, MD, CSV, JSON, HTML, PPTX, XLSX. Reject unsupported, empty, encrypted/scanned/unextractable formats with clear user errors. Never execute content.
- `GET /documents/{id}` -> Document.
- `PATCH /documents/{id}` body `{title?:string,text:string}` -> Document. Increment revision, invalidate evaluation, remove chunks, clear ingestion.
- `DELETE /documents/{id}` -> 204, delete chunks too.
- `POST /documents/{id}/evaluate` -> Document (new evaluation).
- `POST /documents/{id}/suggest-fixes` body `{use_ai?:boolean}` -> Suggestion. If AI configured and requested use AI; provider failure returns actionable error, never silently call rule-only output AI. Otherwise safe local suggestions.
- `POST /documents/{id}/ingest` -> Document. Independently enforce latest evaluation, revisions, score, critical rules and unverified failures. Reject stale/unreviewed or failed documents with 409. Chunk once transactionally, repeated ingestion idempotent.
- `POST /demo` -> Document. Create a realistic clearly-labelled sample policy/SOP with fixable gaps. Return existing sample if one exists. No fabricated usage metrics. Evaluate sample immediately using current policy.
- `GET /library` -> `{document_count:number,chunk_count:number,documents:Document[]}` only currently ingested docs.
- `POST /search` body `{query:string,limit?:number}` -> `{results:SearchResult[],answer:string|null,engine:'retrieval'|'ai',message:string}`. SQLite FTS5 lexical retrieval over eligible chunks. Optional model RAG answer strictly grounded in retrieved excerpts with numbered citations. Return no answer if no matching evidence. Disclose lexical search in UI/settings.
- `GET /activity` -> Activity[] latest 100.

## Configuration and security

Load repository root `.env` without overwriting inherited variables. `PIVOT_ENV=development|production`, `PIVOT_DATA_DIR=./data`, `PIVOT_API_KEY` (reviewer key), `PIVOT_MANAGER_KEY` (manager key), `AI_API_KEY`, `AI_BASE_URL=https://api.openai.com/v1`, `AI_MODEL=gpt-4o-mini`. Use `X-API-Key` header; manager key can access all routes. In development with neither key configured allow local access. In production require both distinct keys at startup. In development with keys configured require authentication for data routes. Settings/health remain public. Keys never returned/logged. Browser stores only session-scoped key; auth prompt lives in frontend. Use server keys for AI. Preserve HTTP proxy and CA verification. API errors must not expose secret values. No cross-origin wildcard. Vite proxies same-origin /api. Production serves frontend/dist with SPA fallback. Protect /api unknown routes from SPA fallback. Raw uploaded files are not retained; extracted normalized text is retained. Each mutation is audited. Document text is untrusted data in AI prompts; model cannot call ingestion or tools. Do not treat an AI rewrite as authoritative evidence of compliance.

## Ownership

- Frontend agent owns `frontend/src` except `types.ts` and `api.ts`, and may add assets in frontend/public.
- Backend agent owns backend core, routes, DB, evaluators, requirements, tests; coordinates parser/AI helper imports.
- Extraction/AI agent owns backend/app/extraction.py and backend/app/intelligence.py only.
- Root owns tooling, shared frontend API/types, documentation, deployment, integration and final fixes.
