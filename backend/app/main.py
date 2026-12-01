from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from hmac import compare_digest
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response

from .config import ROOT, load_settings
from .database import Database, all_documents, audit, encode, get_document, get_policy, invalidate, new_id, now, put_document
from .evaluation import chunk_text, evaluate_document, is_eligible, local_suggestions, word_count
from .extraction import ExtractionError, MAX_UPLOAD_BYTES, SUPPORTED_FORMATS, extract_document
from .intelligence import AIError, ai_available, ai_model, ai_provider, answer_question, check_connection, suggest_fixes
from .models import DocumentInput, DocumentUpdate, PolicyInput, RulebookActivationInput, RulebookTextInput, SearchInput, SuggestInput
from .middleware import RequestBodyLimitMiddleware
from .rulebook import RulebookError, compile_rulebook

VERSION = "1.0.1"
STOP_WORDS = frozenset("a an and are as at be by can do does for from how i in is it me of on or our should that the their this to was we what when where which who why with you your".split())

SAMPLE_TEXT = """# Employee onboarding guide

Owner: People Operations

## Purpose
This sample guide helps new team members understand how to prepare for their first week and find the support they need. It gives managers a consistent process for welcoming colleagues and recording completion of essential onboarding activities.

## Scope
This guide applies to employees joining the product, operations, and client delivery teams. Contractors should confirm their onboarding requirements with their project manager before requesting system access.

## Procedure
1. Before the start date, the manager confirms the employee's role, reporting line, and first-week schedule.
2. People Operations shares the welcome pack and explains the documents needed for onboarding. Personal documents must be submitted through the approved secure channel.
3. On the first day, the manager introduces the team and assigns a buddy who can answer practical questions.
4. The employee completes required training and confirms that their workspace and approved tools are available.
5. At the end of the first week, the manager and employee meet to review progress and clarify any outstanding questions.

## Review
People Operations reviews this guide every quarter. This is a sample document for exploring the workspace; confirm all details before using it as an actual company policy.

Editorial note: TBD
"""


def _new_document(title: str, text: str, filename: str | None = None, file_type: str = "text", is_sample: bool = False) -> dict:
    timestamp = now()
    return {"id": new_id(), "title": title, "filename": filename, "file_type": file_type, "status": "draft", "score": None, "text": text, "word_count": word_count(text), "created_at": timestamp, "updated_at": timestamp, "revision": 1, "policy_revision": None, "evaluation": None, "ingested_at": None, "is_sample": is_sample}


def _require_document(con, document_id: str) -> dict:
    doc = get_document(con, document_id)
    if doc is None:
        raise HTTPException(404, "Document not found.")
    return doc


def create_app(data_dir: str | Path | None = None) -> FastAPI:
    settings = load_settings(data_dir)
    database = Database(settings.data_dir)

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        database.initialize()
        yield

    app = FastAPI(title="PIvotAI", version=VERSION, lifespan=lifespan, docs_url="/api/docs" if settings.mode == "development" else None, redoc_url=None, openapi_url="/api/openapi.json" if settings.mode == "development" else None)
    app.state.database = database
    app.state.settings = settings

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        if request.url.path.startswith("/api/"):
            if not settings.auth_required:
                allowed_hosts = {"localhost", "127.0.0.1", "::1", "testserver"}
                try:
                    host = request.url.hostname
                except ValueError:
                    host = None
                client_host = request.client.host if request.client else None
                if host not in allowed_hosts or client_host not in {"localhost", "127.0.0.1", "::1", "testclient"}:
                    return JSONResponse({"detail": "Unauthenticated mode is local-only. Configure access keys before exposing this service."}, status_code=403)
                origin = request.headers.get("origin")
                if origin:
                    try:
                        origin_host = urlsplit(origin).hostname
                    except ValueError:
                        origin_host = None
                    if origin_host not in allowed_hosts:
                        return JSONResponse({"detail": "Cross-origin access is not allowed."}, status_code=403)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        if settings.mode == "production":
            response.headers["Content-Security-Policy"] = "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
        return response

    app.add_middleware(RequestBodyLimitMiddleware)

    def authorize(request: Request) -> str:
        if not settings.auth_required:
            return "manager"
        supplied = request.headers.get("x-api-key", "")
        if supplied and settings.manager_key and compare_digest(supplied.encode("utf-8"), settings.manager_key.encode("utf-8")):
            return "manager"
        if supplied and settings.reviewer_key and compare_digest(supplied.encode("utf-8"), settings.reviewer_key.encode("utf-8")):
            return "reviewer"
        raise HTTPException(401, "Enter a valid workspace access key.")

    def manager(role: str = Depends(authorize)) -> None:
        if settings.manager_key and role != "manager":
            raise HTTPException(403, "A manager access key is required for this action.")

    @app.get("/api/health")
    def health():
        return {"status": "ok", "version": VERSION}

    @app.get("/api/settings")
    def public_settings():
        return {"ai_enabled": ai_available(), "ai_model": ai_model(), "ai_provider": ai_provider(), "auth_required": settings.auth_required, "manager_key_required": bool(settings.manager_key), "max_upload_mb": 15, "supported_formats": SUPPORTED_FORMATS, "storage": "SQLite + FTS5", "mode": settings.mode}

    api = APIRouter(prefix="/api", dependencies=[Depends(authorize)])

    @api.post("/settings/ai/check", dependencies=[Depends(manager)])
    def check_ai_connection():
        try:
            return check_connection()
        except AIError as exc:
            raise HTTPException(502 if ai_available() else 503, str(exc)) from None

    @api.get("/policy")
    def policy():
        with database.session() as con:
            return get_policy(con)

    @api.put("/policy", dependencies=[Depends(manager)])
    def update_policy(payload: PolicyInput):
        with database.session(write=True) as con:
            current = get_policy(con)
            revised = {**payload.model_dump(), "revision": current["revision"] + 1, "updated_at": now(), "source_document": None}
            con.execute("UPDATE policy SET data=? WHERE id=1", (encode(revised),))
            documents = all_documents(con)
            for doc in documents:
                put_document(con, invalidate(doc))
            con.execute("DELETE FROM chunks")
            audit(con, "policy_updated", "Rulebook updated", f'Policy revision {revised["revision"]}; {len(documents)} document(s) require a new review. Previously ingested content was removed from search.')
            return revised

    def create_rulebook_preview(text: str, filename: str | None = None) -> dict:
        with database.session() as con:
            current = get_policy(con)
        try:
            compiled = compile_rulebook(text, filename, current["threshold"])
        except RulebookError as exc:
            raise HTTPException(422, str(exc)) from None
        preview = {**compiled, "id": new_id(), "base_revision": current["revision"], "created_at": now()}
        cutoff = (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat()
        with database.session(write=True) as con:
            con.execute("DELETE FROM policy_drafts WHERE created_at < ?", (cutoff,))
            con.execute("INSERT INTO policy_drafts(id,data,created_at) VALUES(?,?,?)", (preview["id"], encode(preview), preview["created_at"]))
            con.execute("DELETE FROM policy_drafts WHERE id IN (SELECT id FROM policy_drafts ORDER BY created_at DESC, rowid DESC LIMIT -1 OFFSET 20)")
        return preview

    @api.post("/policy/preview-text", dependencies=[Depends(manager)])
    def preview_rulebook_text(payload: RulebookTextInput):
        return create_rulebook_preview(payload.text)

    @api.post("/policy/preview-upload", dependencies=[Depends(manager)])
    def preview_rulebook_upload(file: UploadFile = File(...)):
        filename = re.split(r"[/\\]", file.filename or "rules-document")[-1][:200]
        data = file.file.read(MAX_UPLOAD_BYTES + 1)
        if len(data) > MAX_UPLOAD_BYTES:
            raise HTTPException(413, "The file exceeds the 15 MB upload limit.")
        try:
            text = extract_document(filename, data)
        except ExtractionError as exc:
            raise HTTPException(422, str(exc)) from None
        return create_rulebook_preview(text, filename)

    @api.post("/policy/activate", dependencies=[Depends(manager)])
    def activate_rulebook(payload: RulebookActivationInput):
        with database.session(write=True) as con:
            row = con.execute("SELECT data,created_at FROM policy_drafts WHERE id=?", (payload.draft_id,)).fetchone()
            if row is None:
                raise HTTPException(404, "This rulebook preview no longer exists. Upload or create the rules document again.")
            cutoff = (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat()
            if row["created_at"] < cutoff:
                raise HTTPException(409, "This rulebook preview has expired. Preview the document again before applying it.")
            preview = json.loads(row["data"])
            current = get_policy(con)
            if preview["base_revision"] != current["revision"]:
                raise HTTPException(409, "The active rulebook changed after this preview was created. Preview your document again before replacing it.")
            revised = {
                "name": preview["name"], "threshold": preview["threshold"], "rules": preview["rules"],
                "source_document": preview["source_document"], "revision": current["revision"] + 1,
                "updated_at": now(),
            }
            con.execute("UPDATE policy SET data=? WHERE id=1", (encode(revised),))
            documents = all_documents(con)
            for doc in documents:
                put_document(con, invalidate(doc))
            con.execute("DELETE FROM chunks")
            con.execute("DELETE FROM policy_drafts WHERE id=?", (payload.draft_id,))
            audit(con, "policy_updated", "Rules document activated", f'{revised["name"]} · policy revision {revised["revision"]}; {len(documents)} document(s) require a new review. Previously ingested content was removed from search.')
            return revised

    @api.get("/documents")
    def documents():
        with database.session() as con:
            return all_documents(con)

    @api.post("/documents", status_code=201)
    def create_document(payload: DocumentInput):
        doc = _new_document(payload.title, payload.text)
        with database.session(write=True) as con:
            put_document(con, doc)
            audit(con, "document_created", "Document created", doc["title"], doc["id"])
        return doc

    @api.post("/documents/upload", status_code=201)
    def upload_document(file: UploadFile = File(...)):
        filename = re.split(r"[/\\]", file.filename or "document")[-1][:200]
        data = file.file.read(MAX_UPLOAD_BYTES + 1)
        if len(data) > MAX_UPLOAD_BYTES:
            raise HTTPException(413, "The file exceeds the 15 MB upload limit.")
        try:
            text = extract_document(filename, data)
        except ExtractionError as exc:
            raise HTTPException(422, str(exc)) from None
        doc = _new_document(Path(filename).stem or "Untitled document", text, filename, Path(filename).suffix.lower().lstrip("."))
        with database.session(write=True) as con:
            put_document(con, doc)
            audit(con, "document_uploaded", "Document uploaded", f'{filename} · {doc["word_count"]:,} words extracted. Original file was not retained.', doc["id"])
        return doc

    @api.get("/documents/{document_id}")
    def document(document_id: str):
        with database.session() as con:
            return _require_document(con, document_id)

    @api.patch("/documents/{document_id}")
    def update_document(document_id: str, payload: DocumentUpdate):
        with database.session(write=True) as con:
            doc = _require_document(con, document_id)
            revised = {**invalidate(doc), "title": payload.title or doc["title"], "text": payload.text, "word_count": word_count(payload.text), "revision": doc["revision"] + 1}
            con.execute("DELETE FROM chunks WHERE document_id=?", (document_id,))
            put_document(con, revised)
            audit(con, "document_updated", "Document edited", f'{revised["title"]} · revision {revised["revision"]}; a new review is required.', document_id)
            return revised

    @api.delete("/documents/{document_id}", status_code=204)
    def delete_document(document_id: str):
        with database.session(write=True) as con:
            doc = _require_document(con, document_id)
            con.execute("DELETE FROM documents WHERE id=?", (document_id,))
            audit(con, "document_deleted", "Document deleted", doc["title"], document_id)
        return Response(status_code=204)

    def run_evaluation(document_id: str) -> dict:
        with database.session() as con:
            doc = _require_document(con, document_id)
            active_policy = get_policy(con)
        evaluation = evaluate_document(doc, active_policy)
        with database.session(write=True) as con:
            current_doc = _require_document(con, document_id)
            current_policy = get_policy(con)
            if current_doc["revision"] != doc["revision"] or current_policy["revision"] != active_policy["revision"]:
                raise HTTPException(409, "The document or rules changed during this review. Evaluate the latest version again.")
            incomplete = any(result["status"] == "unverified" for result in evaluation["results"])
            revised = {**current_doc, "evaluation": evaluation, "score": evaluation["score"], "policy_revision": active_policy["revision"], "status": "awaiting_review" if incomplete else "ready" if evaluation["passed"] else "needs_changes", "updated_at": now()}
            if current_doc["status"] == "ingested" and evaluation["passed"]:
                revised["status"] = "ingested"
            elif not evaluation["passed"]:
                con.execute("DELETE FROM chunks WHERE document_id=?", (document_id,))
                revised["ingested_at"] = None
            put_document(con, revised)
            outcome = "Review incomplete; checks remain unverified." if incomplete else f'{evaluation["score"]:g}% · {"requirements met" if evaluation["passed"] else "changes needed"}.'
            audit(con, "document_evaluated", "Quality review incomplete" if incomplete else "Quality review completed", f'{doc["title"]} · {outcome}', document_id)
            return revised

    @api.post("/documents/{document_id}/evaluate")
    def evaluate(document_id: str):
        return run_evaluation(document_id)

    @api.post("/documents/{document_id}/suggest-fixes")
    def suggest(document_id: str, payload: SuggestInput = SuggestInput()):
        with database.session() as con:
            doc = _require_document(con, document_id)
            active_policy = get_policy(con)
        evaluation = doc.get("evaluation")
        if not evaluation or evaluation["document_revision"] != doc["revision"] or evaluation["policy_revision"] != active_policy["revision"]:
            raise HTTPException(409, "Run a quality review before requesting fixes.")
        failed_findings = [f for f in evaluation["results"] if f["status"] == "fail"]
        if not failed_findings and any(f["status"] == "unverified" for f in evaluation["results"]):
            raise HTTPException(409, "The review is incomplete. Resolve the unverified checks and review again before requesting fixes; an unavailable AI service is not a document defect.")
        if payload.use_ai and ai_available():
            try:
                fixes = suggest_fixes(doc["text"], failed_findings)
            except AIError as exc:
                headers = {"X-AI-Diagnostic-ID": exc.diagnostic_id} if exc.diagnostic_id else None
                raise HTTPException(
                    503 if exc.retryable else 502,
                    f"{exc} Your document has not changed.",
                    headers=headers,
                ) from None
            result = {**fixes, "engine": "ai"}
        else:
            result = local_suggestions(doc, active_policy)
        with database.session(write=True) as con:
            current_doc = _require_document(con, document_id)
            current_policy = get_policy(con)
            if current_doc["revision"] != doc["revision"] or current_policy["revision"] != active_policy["revision"]:
                raise HTTPException(409, "The document or rules changed while suggestions were prepared. Review the latest version and request fixes again.")
            audit(con, "suggestions_created", "Fix suggestions prepared", f'{doc["title"]} · {result["engine"]} suggestions await your review; original unchanged.', document_id)
        return result

    @api.post("/documents/{document_id}/ingest")
    def ingest(document_id: str):
        with database.session(write=True) as con:
            doc = _require_document(con, document_id)
            active_policy = get_policy(con)
            if not is_eligible(doc, active_policy):
                raise HTTPException(409, "This document has not passed the latest rules. Review it again, meet the threshold, and resolve all critical or unverified checks.")
            if doc["status"] == "ingested":
                return doc
            con.execute("DELETE FROM chunks WHERE document_id=?", (document_id,))
            chunks = chunk_text(doc["text"])
            for index, text in enumerate(chunks):
                con.execute("INSERT INTO chunks(id,document_id,chunk_index,title,text) VALUES(?,?,?,?,?)", (new_id(), document_id, index, doc["title"], text))
            revised = {**doc, "status": "ingested", "ingested_at": now(), "updated_at": now()}
            put_document(con, revised)
            audit(con, "document_ingested", "Added to knowledge base", f'{doc["title"]} · {len(chunks)} searchable passage(s), policy revision {active_policy["revision"]}.', document_id)
            return revised

    @api.post("/demo")
    def demo():
        with database.session(write=True) as con:
            sample = next((doc for doc in all_documents(con) if doc["is_sample"]), None)
            if sample is None:
                sample = _new_document("Employee onboarding guide · sample", SAMPLE_TEXT, "onboarding-sample.md", "md", is_sample=True)
                put_document(con, sample)
                audit(con, "sample_created", "Sample document created", "A sample guide is available for exploring the review and correction workflow.", sample["id"])
        if sample["evaluation"] is None:
            return run_evaluation(sample["id"])
        return sample

    @api.get("/library")
    def library():
        with database.session() as con:
            docs = all_documents(con, "ingested")
            count = con.execute("SELECT count(*) FROM chunks").fetchone()[0]
            return {"document_count": len(docs), "chunk_count": count, "documents": docs}

    @api.post("/search")
    def search(payload: SearchInput):
        tokens = list(dict.fromkeys(token.casefold() for token in re.findall(r"\w+", payload.query, flags=re.UNICODE) if token.casefold() not in STOP_WORDS))[:20]
        results = []
        if tokens:
            expression = " OR ".join('"' + token.replace('"', '""') + '"' for token in tokens)
            with database.session() as con:
                rows = con.execute("""SELECT c.id,c.document_id,c.title,c.text,c.chunk_index,bm25(chunks_fts,0,0,2,1) AS rank
                    FROM chunks_fts JOIN chunks c ON c.id=chunks_fts.id
                    JOIN documents d ON d.id=c.document_id
                    WHERE chunks_fts MATCH ? AND d.status='ingested'
                    ORDER BY rank LIMIT ?""", (expression, payload.limit)).fetchall()
                results = [{"id": row["id"], "document_id": row["document_id"], "title": row["title"], "excerpt": row["text"], "score": round(-row["rank"], 8), "chunk_index": row["chunk_index"]} for row in rows]
        if not results:
            return {"results": [], "answer": None, "engine": "retrieval", "message": "No matching passages were found in approved documents. Try more specific keywords or add a document that passes review."}
        if ai_available():
            try:
                answer = answer_question(payload.query, results)
            except AIError:
                answer = None
            with database.session() as con:
                # An AI call can take long enough for someone to edit a source
                # or change the rulebook. Do not publish an answer from retired
                # chunks after that operation has completed.
                placeholders = ",".join("?" for _ in results)
                remaining = con.execute(f"SELECT count(*) FROM chunks c JOIN documents d ON d.id=c.document_id WHERE c.id IN ({placeholders}) AND d.status='ingested'", tuple(result["id"] for result in results)).fetchone()[0]
                if remaining != len(results):
                    raise HTTPException(409, "A source document or the rulebook changed while the answer was generated. Search again to use the current approved knowledge base.")
            if answer is None:
                return {"results": results, "answer": None, "engine": "retrieval", "message": "Matching source passages are available, but the AI provider could not generate an answer. Check its configuration and retry."}
            return {"results": results, "answer": answer, "engine": "ai", "message": "AI answer grounded in the numbered source passages. Review citations before relying on it."}
        return {"results": results, "answer": None, "engine": "retrieval", "message": "Keyword retrieval using SQLite FTS5. Configure an AI provider to generate grounded answers with citations."}

    @api.get("/activity")
    def activity():
        with database.session() as con:
            return [json.loads(row["data"]) for row in con.execute("SELECT data FROM activity ORDER BY sequence DESC LIMIT 100")]

    app.include_router(api)
    frontend = ROOT / "frontend" / "dist"

    @app.get("/{path:path}", include_in_schema=False)
    def frontend_files(path: str):
        if path == "api" or path.startswith("api/"):
            raise HTTPException(404, "API route not found.")
        requested = (frontend / path).resolve()
        if not requested.is_relative_to(frontend.resolve()):
            raise HTTPException(404, "File not found.")
        if requested.is_file():
            return FileResponse(requested)
        index = frontend / "index.html"
        if index.is_file():
            return FileResponse(index)
        raise HTTPException(404, "Frontend build not found. Use the development server or run npm run build.")

    return app


app = create_app()
