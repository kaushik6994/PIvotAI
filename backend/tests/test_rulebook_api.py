"""A rules document becomes authoritative only after safe, current activation."""
from datetime import datetime, timedelta, timezone
from io import BytesIO
import json
import sqlite3

import pytest
from fastapi.testclient import TestClient


RULES = '''# Team document standard
Pass threshold: 85%
- Must include a section named "Purpose".
- Must include the phrase "Owner:".
- Must contain at least 12 words.
- Must not contain the phrase "TBD".
'''
COMPLIANT = "# Purpose\nThis guide explains how every team member should prepare for project work.\n\nOwner: Operations"


@pytest.fixture(autouse=True)
def isolated_environment(monkeypatch):
    monkeypatch.setenv("PIVOT_ENV", "development")
    for name in ("PIVOT_API_KEY", "PIVOT_MANAGER_KEY", "AI_API_KEY"):
        monkeypatch.setenv(name, "")


@pytest.fixture
def client(tmp_path):
    from backend.app.main import create_app
    with TestClient(create_app(data_dir=tmp_path)) as current:
        yield current


def preview(client, text=RULES):
    response = client.post("/api/policy/preview-text", json={"text": text})
    assert response.status_code == 200, response.text
    return response.json()


def activate(client, draft):
    response = client.post("/api/policy/activate", json={"draft_id": draft["id"]})
    assert response.status_code == 200, response.text
    return response.json()


def test_preview_leaves_active_standard_and_documents_unchanged(client):
    original = client.get("/api/policy").json()
    draft = preview(client)
    assert client.get("/api/policy").json() == original
    assert client.get("/api/documents").json() == []
    assert draft["base_revision"] == original["revision"]
    assert draft["threshold"] == 85
    assert len(draft["rules"]) == 4
    assert draft["requires_ai"] is False
    assert draft["source_document"]["text"] == RULES.strip()
    assert draft["source_document"]["filename"] is None


def test_author_document_activate_and_evaluate_against_its_rules(client):
    draft = preview(client)
    active = activate(client, draft)
    assert active["source_document"] == draft["source_document"]
    assert active["revision"] == draft["base_revision"] + 1
    document = client.post("/api/documents", json={"title": "Project guide", "text": COMPLIANT}).json()
    reviewed = client.post(f'/api/documents/{document["id"]}/evaluate').json()
    assert reviewed["score"] == 100
    assert reviewed["evaluation"]["passed"] is True
    assert client.post(f'/api/documents/{document["id"]}/ingest').status_code == 200
    assert client.post("/api/search", json={"query": "Operations"}).json()["results"]


def test_activation_invalidates_old_reviews_and_search_chunks(client):
    activate(client, preview(client))
    document = client.post("/api/documents", json={"title": "Project guide", "text": COMPLIANT}).json()
    assert client.post(f'/api/documents/{document["id"]}/evaluate').status_code == 200
    assert client.post(f'/api/documents/{document["id"]}/ingest').status_code == 200
    assert client.get("/api/library").json()["chunk_count"] > 0
    draft = preview(client, '# New standard\nMust include the phrase "verified".')
    assert client.get("/api/library").json()["document_count"] == 1
    active = activate(client, draft)
    current = client.get(f'/api/documents/{document["id"]}').json()
    assert current["text"] == COMPLIANT
    assert current["evaluation"] is None
    assert current["status"] == "draft"
    assert client.get("/api/library").json()["chunk_count"] == 0
    assert client.post("/api/search", json={"query": "Operations"}).json()["results"] == []
    assert client.post(f'/api/documents/{document["id"]}/ingest').status_code == 409
    events = client.get("/api/activity").json()
    assert events[0]["title"] == "Rules document activated"
    assert str(active["revision"]) in events[0]["detail"]


def test_unknown_and_consumed_previews_cannot_be_activated(client):
    assert client.post("/api/policy/activate", json={"draft_id": "missing"}).status_code == 404
    draft = preview(client)
    activate(client, draft)
    assert client.post("/api/policy/activate", json={"draft_id": draft["id"]}).status_code == 404


def test_stale_preview_does_not_overwrite_newer_rules(client):
    older = preview(client)
    newer = preview(client, '# Newer standard\nMust include the phrase "approved".')
    active = activate(client, newer)
    response = client.post("/api/policy/activate", json={"draft_id": older["id"]})
    assert response.status_code == 409
    assert client.get("/api/policy").json() == active


def test_client_cannot_replace_stored_rules_or_threshold_on_activation(client):
    draft = preview(client)
    response = client.post("/api/policy/activate", json={"draft_id": draft["id"], "threshold": 1, "rules": []})
    assert response.status_code == 422
    active = activate(client, draft)
    assert active["threshold"] == 85
    assert active["rules"] == draft["rules"]


@pytest.mark.parametrize("payload", [{"text": ""}, {"text": "  \n"}, {"text": "x" * 200001}, {"text": RULES, "threshold": 1}])
def test_invalid_authoring_payload_does_not_change_active_policy(client, payload):
    original = client.get("/api/policy").json()
    assert client.post("/api/policy/preview-text", json=payload).status_code == 422
    assert client.get("/api/policy").json() == original


def test_unrecognized_requirements_are_not_silently_approved_without_ai(client):
    draft = preview(client, "# Research policy\nEvery conclusion must be supported by evidence from the experiment.")
    assert draft["requires_ai"] is True
    activate(client, draft)
    document = client.post("/api/documents", json={"title": "Research", "text": "Our experiment was a complete success."}).json()
    review = client.post(f'/api/documents/{document["id"]}/evaluate').json()
    assert any(finding["status"] == "unverified" for finding in review["evaluation"]["results"])
    assert client.post(f'/api/documents/{document["id"]}/ingest').status_code == 409


def pdf_bytes(text):
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
    writer = PdfWriter()
    page = writer.add_blank_page(width=612, height=792)
    font = DictionaryObject({NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"), NameObject("/BaseFont"): NameObject("/Helvetica")})
    page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})})
    content = DecodedStreamObject()
    lines = []
    for index, line in enumerate(text.splitlines()):
        escaped = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        lines.append(f"BT /F1 12 Tf 40 {750-index*20} Td ({escaped}) Tj ET")
    content.set_data("\n".join(lines).encode())
    page[NameObject("/Contents")] = writer._add_object(content)
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


@pytest.mark.parametrize("kind", ["txt", "pdf", "docx"])
def test_real_supported_upload_extracts_source_and_activates(client, kind):
    if kind == "docx":
        from docx import Document
        file = Document()
        for line in RULES.splitlines():
            file.add_paragraph(line)
        output = BytesIO()
        file.save(output)
        data = output.getvalue()
    elif kind == "pdf":
        data = pdf_bytes(RULES)
    else:
        data = RULES.encode()
    response = client.post("/api/policy/preview-upload", files={"file": (f"standard.{kind}", data)})
    assert response.status_code == 200, response.text
    draft = response.json()
    assert draft["source_document"]["filename"] == f"standard.{kind}"
    assert "Purpose" in draft["source_document"]["text"]
    assert len(draft["rules"]) == 4
    assert draft["requires_ai"] is False
    assert activate(client, draft)["source_document"]["file_type"] == kind


def test_invalid_file_and_overlarge_extraction_leave_policy_unchanged(client):
    original = client.get("/api/policy").json()
    invalid = client.post("/api/policy/preview-upload", files={"file": ("rules.exe", b"not a rules document")})
    assert invalid.status_code == 422
    # The upload route must admit bodies over the JSON limit, then apply the
    # extraction text cap rather than mistakenly rejecting at 1.5 MB.
    oversized_text = client.post("/api/policy/preview-upload", files={"file": ("rules.txt", b"x" * 2_000_000)})
    assert oversized_text.status_code == 422
    assert client.get("/api/policy").json() == original


def test_chunked_rulebook_upload_cannot_bypass_size_limit(client, monkeypatch):
    from backend.app import middleware
    monkeypatch.setattr(middleware, "MAX_UPLOAD_BYTES", 32)
    response = client.post("/api/policy/preview-upload", content=iter([b"x" * 64000, b"y" * 33]), headers={"content-type": "multipart/form-data; boundary=x"})
    assert response.status_code == 413


def test_rulebook_routes_require_manager_key(tmp_path, monkeypatch):
    from backend.app.main import create_app
    monkeypatch.setenv("PIVOT_API_KEY", "reviewer-test-key")
    monkeypatch.setenv("PIVOT_MANAGER_KEY", "manager-test-key")
    with TestClient(create_app(data_dir=tmp_path)) as client:
        manager = {"X-API-Key": "manager-test-key"}
        reviewer = {"X-API-Key": "reviewer-test-key"}
        assert client.post("/api/policy/preview-text", json={"text": RULES}).status_code == 401
        assert client.post("/api/policy/preview-text", json={"text": RULES}, headers=reviewer).status_code == 403
        assert client.post("/api/policy/preview-upload", files={"file": ("rules.txt", RULES.encode())}, headers=reviewer).status_code == 403
        draft = client.post("/api/policy/preview-text", json={"text": RULES}, headers=manager).json()
        assert client.post("/api/policy/activate", json={"draft_id": draft["id"]}, headers=reviewer).status_code == 403
        assert client.post("/api/policy/activate", json={"draft_id": draft["id"]}, headers=manager).status_code == 200


def test_draft_retention_is_bounded_and_expiration_enforced(client):
    initial = preview(client)
    with client.app.state.database.session(write=True) as con:
        con.execute("UPDATE policy_drafts SET created_at=? WHERE id=?", ((datetime.now(timezone.utc)-timedelta(days=2)).isoformat(), initial["id"]))
    assert client.post("/api/policy/activate", json={"draft_id": initial["id"]}).status_code == 409
    drafts = [preview(client) for _ in range(22)]
    with client.app.state.database.session() as con:
        assert con.execute("SELECT count(*) FROM policy_drafts").fetchone()[0] == 20
    assert client.post("/api/policy/activate", json={"draft_id": drafts[0]["id"]}).status_code == 404
    assert client.post("/api/policy/activate", json={"draft_id": initial["id"]}).status_code == 404
    activate(client, drafts[-1])


def test_existing_database_migrates_without_losing_policy_or_documents(tmp_path):
    from backend.app.main import create_app
    with TestClient(create_app(data_dir=tmp_path)) as first:
        original = first.get("/api/policy").json()
        document = first.post("/api/documents", json={"title": "Existing document", "text": COMPLIANT}).json()
    with sqlite3.connect(tmp_path / "pivotai.sqlite3") as con:
        con.execute("DROP TABLE policy_drafts")
    with TestClient(create_app(data_dir=tmp_path)) as upgraded:
        assert upgraded.get("/api/policy").json() == original
        assert upgraded.get(f'/api/documents/{document["id"]}').json()["text"] == COMPLIANT
        draft = preview(upgraded)
    with TestClient(create_app(data_dir=tmp_path)) as restarted:
        active = activate(restarted, draft)
    with TestClient(create_app(data_dir=tmp_path)) as final:
        assert final.get("/api/policy").json() == active
        assert final.get(f'/api/documents/{document["id"]}').json()["text"] == COMPLIANT


def test_legacy_policy_update_clears_old_source_and_stales_preview(client):
    active = activate(client, preview(client))
    pending = preview(client)
    response = client.put("/api/policy", json={key: active[key] for key in ["name", "threshold", "rules"]})
    assert response.status_code == 200
    assert response.json()["source_document"] is None
    assert client.post("/api/policy/activate", json={"draft_id": pending["id"]}).status_code == 409
