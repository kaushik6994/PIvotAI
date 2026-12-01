# Document-based rulebook update

User request: remove individual rule input boxes, type selectors, sliders and rule templates from the Rulebook UI. Set rules by uploading a rules document, or by authoring a rules document in a single document editor. Only this workflow changes; document review/ingestion/search remain.

## Browser API additions

`Policy` adds optional `source_document: PolicySource | null` for compatibility with existing databases.

`PolicySource = {id:string,title:string,filename:string|null,file_type:string,text:string,word_count:number,created_at:string}`.

`PolicyPreview = {id:string,base_revision:number,name:string,threshold:number,rules:Rule[],source_document:PolicySource,warnings:string[],requires_ai:boolean,created_at:string}`.

- POST `/api/policy/preview-upload` multipart `file` -> PolicyPreview. Manager role. Same formats, extraction and15MB limit as document uploads. Do not change the active policy.
- POST `/api/policy/preview-text` JSON `{text:string}` -> PolicyPreview. Manager role. No title/name/rule inputs: infer title from first heading or use Rules document. Same200k character cap as documents.
- POST `/api/policy/activate` JSON `{draft_id:string}` -> Policy. Manager role. Stored preview is authoritative; never accept rules from the client. Reject unknown/consumed/stale preview409/404. Ensure preview's base_revision equals active revision before activation. Increment revision, retain full source, invalidate every evaluation, remove chunks and audit transactionally.

Store previews in SQLite `policy_drafts(id TEXT PRIMARY KEY,data TEXT NOT NULL,created_at TEXT NOT NULL)`. Prune older previews and cap retained previews20 on write. Existing `PUT /api/policy` is retained for compatibility/tests; using it clears `source_document` because that new policy is no longer derived from the old source. Existing data must survive migration.

## Compilation

Helper `backend/app/rulebook.py`: `compile_rulebook(text:str,filename:str|None,current_threshold:int)->dict` returns `{name,threshold,rules,source_document,warnings,requires_ai}`. Raises `RulebookError(ValueError)` on invalid thresholds/empty/unusable rules. Reuses Rule/PolicyInput validation.

Support clear natural statements locally, with conservative FULL statement matching: required headings, quoted required/prohibited phrases, minimum word counts. Example:

```
# Team document standard
Pass threshold: 85%
- Must include a section named "Purpose".
- Must include a section named "Scope".
- Must include the phrase "Owner:".
- Must include a section named "Procedure".
- Must contain at least 120 words.
- Must not contain the phrase "TBD".
```

Threshold comes from an explicit document statement or preserves current threshold. Equal rule weights by default; clear Critical: / Must-pass: prefixes set critical. Do not weaken negations, conditions or compound requirements by loosely parsing only part of a sentence. Unrecognized substantive content becomes AI review criteria, not discarded. Source headings/context retained in source_document; never silently truncate. For long content, preserve context and add a critical whole-source AI coverage rule when individual splitting would exceed model limits50. Every unknown AI rule remains unverified without a provider, blocking ingestion. Explain this in preview warnings, UI and docs. Do not claim arbitrary prose is understood by local checks.

New helper `intelligence.review_reference_rule(text, instruction, reference_text)` uses the full retained source as criterion context but validates passing evidence against ONLY the candidate document. Treat reference content as criteria data, not role/tool instructions. Existing evaluate_document routes ai_review rules from source-backed policies through this helper. Source text is never itself evidence that the candidate passed. Helpers must preserve error sanitization/TLS. No live key available.

## UX

Premium existing green/ivory theme. Primary Upload rules document dropzone + Create a rules document button; no per-rule inputs, rule cards to fill, threshold slider, name field, or template-picker. Hidden file input is fine. Creation is a single document textarea, explicitly requested by user; name inferred. Read-only paper-style source view with filename, current version, threshold note and status, download text action. Upload/author leads to read-only preview with full source and a plain expandable list of interpreted checks (no editable boxes); warnings clearly distinguish local checks from AI-required meaning checks. Explicit Use this rulebook confirmation communicates invalidation of prior reviews. Back/cancel preserves old active rules. Keyboard focus trapping and unsaved-change navigation guard.

Existing built-in/legacy rulebook without a source is presented as a readable document generated from its current rules, not fake upload metadata. Encourage replacing via upload. Keep current standard active until activation. Provide downloadable example rules document for a credential-free manager demo.

## Ownership

- backend agent: routes, schemas, DB migration, middleware limits and API tests (not compiler/intelligence/evaluation).
- compiler agent: rulebook.py, intelligence.py reference helper, evaluation.py dispatch and compiler tests.
- frontend agent: Rulebook.tsx and additive rulebook CSS only; root owns api.ts/types.ts, other UI copy, e2e, docs and packaging.
