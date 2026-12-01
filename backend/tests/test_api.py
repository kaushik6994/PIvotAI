"""API behavior tests: the admission gate must protect the searchable corpus."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event

import pytest
from fastapi.testclient import TestClient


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


def rule(rule_id="required", *, kind="required_text", value="approved", weight=10,
         critical=False, enabled=True):
    return {
        "id": rule_id,
        "name": f"Check {rule_id}",
        "description": "A testable document requirement.",
        "kind": kind,
        "value": value,
        "weight": weight,
        "critical": critical,
        "enabled": enabled,
    }


def policy(client, *, rules=None, threshold=80, headers=None):
    response = client.put("/api/policy", json={
        "name": "Review standard",
        "threshold": threshold,
        "rules": rules if rules is not None else [rule()],
    }, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def document(client, text="Approved protocol: Zephyr systems retain audit records for ninety days."):
    response = client.post("/api/documents", json={"title": "Retention protocol", "text": text})
    assert response.status_code in (200, 201), response.text
    return response.json()


def evaluate(client, doc):
    response = client.post(f"/api/documents/{doc['id']}/evaluate")
    assert response.status_code == 200, response.text
    return response.json()


def ingest(client, doc):
    response = client.post(f"/api/documents/{doc['id']}/ingest")
    assert response.status_code == 200, response.text
    return response.json()


def search(client, query="Zephyr"):
    response = client.post("/api/search", json={"query": query})
    assert response.status_code == 200, response.text
    return response.json()


def test_new_document_cannot_bypass_evaluation(client):
    policy(client)
    doc = document(client)
    response = client.post(f"/api/documents/{doc['id']}/ingest")
    assert response.status_code == 409
    assert client.get("/api/library").json()["chunk_count"] == 0
    assert search(client)["results"] == []


def test_weighted_threshold_uses_enabled_rules(client):
    policy(client, threshold=80, rules=[
        rule("large", weight=80),
        rule("small", value="missing assertion", weight=20),
        rule("disabled", value="also absent", weight=100, enabled=False),
    ])
    doc = evaluate(client, document(client))
    assert doc["score"] == 80
    assert doc["evaluation"]["passed"] is True
    assert len(doc["evaluation"]["results"]) == 2
    assert ingest(client, doc)["status"] == "ingested"


def test_exact_threshold_does_not_fail_due_to_float_rounding(client):
    policy(client, threshold=29, rules=[
        rule("passing", weight=29), rule("failing", value="absent", weight=71),
    ])
    doc = evaluate(client, document(client))
    assert doc["score"] == 29
    assert doc["evaluation"]["passed"] is True
    assert ingest(client, doc)["status"] == "ingested"


def test_below_threshold_cannot_ingest(client):
    policy(client, threshold=81, rules=[
        rule("large", weight=80), rule("small", value="missing assertion", weight=20),
    ])
    doc = evaluate(client, document(client))
    assert doc["score"] == 80
    assert doc["evaluation"]["passed"] is False
    assert doc["status"] == "needs_changes"
    assert client.post(f"/api/documents/{doc['id']}/ingest").status_code == 409


def test_critical_failure_blocks_high_scoring_document(client):
    policy(client, threshold=80, rules=[
        rule("large", weight=99),
        rule("critical", value="owner verified", weight=1, critical=True),
    ])
    doc = evaluate(client, document(client))
    assert doc["score"] == 99
    assert doc["evaluation"]["passed"] is False
    critical = next(r for r in doc["evaluation"]["results"] if r["critical"])
    assert critical["status"] == "fail"
    assert critical["evidence"] and critical["suggestion"]
    assert client.post(f"/api/documents/{doc['id']}/ingest").status_code == 409


def test_unverified_ai_rule_blocks_ingestion_even_above_threshold(client):
    policy(client, threshold=80, rules=[
        rule("large", weight=99),
        rule("semantic", kind="ai_review", value="The document specifies a responsible owner.", weight=1),
    ])
    doc = evaluate(client, document(client))
    result = next(r for r in doc["evaluation"]["results"] if r["rule_id"] == "semantic")
    assert result["status"] == "unverified"
    assert doc["evaluation"]["passed"] is False
    assert client.post(f"/api/documents/{doc['id']}/ingest").status_code == 409


def test_ai_provider_failure_is_unverified_and_never_passed(client, monkeypatch):
    from backend.app import intelligence

    monkeypatch.setattr(intelligence, "ai_available", lambda: True)

    def unavailable(*args, **kwargs):
        raise intelligence.AIError("Provider could not complete the request.")

    monkeypatch.setattr(intelligence, "review_rule", unavailable)
    policy(client, threshold=80, rules=[
        rule("large", weight=99),
        rule("semantic", kind="ai_review", value="Verify ownership.", weight=1),
    ])
    doc = evaluate(client, document(client))
    assert doc["score"] is None
    assert doc["status"] == "awaiting_review"
    assert doc["evaluation"]["status"] == "incomplete"
    assert doc["evaluation"]["counts"] == {"passed": 1, "failed": 0, "unverified": 1}
    assert doc["evaluation"]["passed"] is False
    assert any(result["status"] == "unverified" for result in doc["evaluation"]["results"])
    assert client.post(f"/api/documents/{doc['id']}/ingest").status_code == 409


@pytest.mark.parametrize("text", [
    "# Purpose\n\n# Scope\nThis policy applies to every team.",
    "# Purpose\n[Add the purpose here]\n\n# Scope\nThis policy applies to every team.",
    "Purpose:\nTBD\nScope:\nThis policy applies to every team.",
])
def test_heading_or_placeholder_does_not_satisfy_required_section(client, text):
    policy(client, rules=[rule(kind="required_section", value="Purpose", critical=True)])
    doc = evaluate(client, document(client, text))
    assert doc["score"] == 0
    assert doc["evaluation"]["passed"] is False


def test_pathological_regex_is_bounded_and_cannot_approve_document(client):
    policy(client, rules=[rule(kind="pattern", value=r"^(a+)+$", critical=True)])
    doc = evaluate(client, document(client, "a" * 50000 + "!"))
    assert doc["evaluation"]["results"][0]["status"] == "unverified"
    assert doc["evaluation"]["passed"] is False
    assert client.post(f"/api/documents/{doc['id']}/ingest").status_code == 409


def test_ingestion_is_idempotent_and_search_has_source_attribution(client):
    policy(client)
    doc = evaluate(client, document(client))
    first = ingest(client, doc)
    first_library = client.get("/api/library").json()
    assert first_library["document_count"] == 1
    assert first_library["chunk_count"] > 0
    repeated = ingest(client, doc)
    assert repeated["ingested_at"] == first["ingested_at"]
    assert client.get("/api/library").json()["chunk_count"] == first_library["chunk_count"]
    results = search(client)
    assert results["engine"] == "retrieval"
    assert results["answer"] is None
    assert results["results"]
    assert results["results"][0]["document_id"] == doc["id"]
    assert results["results"][0]["title"] == doc["title"]
    assert "Zephyr" in results["results"][0]["excerpt"]
    assert search(client, "termnotpresentanywhere")["results"] == []


def test_editing_ingested_document_immediately_retires_old_chunks(client):
    policy(client)
    doc = ingest(client, evaluate(client, document(client)))
    assert search(client)["results"]
    response = client.patch(f"/api/documents/{doc['id']}", json={
        "text": "This revised draft has not been reviewed and no longer meets the requirement.",
    })
    assert response.status_code == 200, response.text
    revised = response.json()
    assert revised["revision"] == doc["revision"] + 1
    assert revised["evaluation"] is None
    assert revised["score"] is None
    assert revised["ingested_at"] is None
    assert revised["status"] == "draft"
    assert search(client)["results"] == []
    assert client.get("/api/library").json()["document_count"] == 0
    assert client.post(f"/api/documents/{doc['id']}/ingest").status_code == 409


def test_policy_change_invalidates_all_documents_until_reviewed_again(client):
    original_policy = policy(client)
    doc = ingest(client, evaluate(client, document(client)))
    changed_policy = policy(client, rules=[rule(value="owner verified", critical=True)])
    assert changed_policy["revision"] == original_policy["revision"] + 1
    changed_doc = client.get(f"/api/documents/{doc['id']}").json()
    assert changed_doc["evaluation"] is None
    assert changed_doc["status"] == "draft"
    assert client.get("/api/library").json()["chunk_count"] == 0
    assert search(client)["results"] == []
    assert client.post(f"/api/documents/{doc['id']}/ingest").status_code == 409
    reviewed = evaluate(client, changed_doc)
    assert reviewed["evaluation"]["policy_revision"] == changed_policy["revision"]
    assert reviewed["evaluation"]["passed"] is False


@pytest.mark.parametrize("changed", ["document", "policy"])
def test_inflight_review_cannot_restore_approval_after_a_concurrent_change(client, monkeypatch, changed):
    from backend.app import main

    policy(client)
    doc = document(client)
    started, release = Event(), Event()
    original = main.evaluate_document

    def slow_review(*args, **kwargs):
        started.set()
        assert release.wait(5), "Evaluation held a write lock or blocked the API during concurrent edits."
        return original(*args, **kwargs)

    monkeypatch.setattr(main, "evaluate_document", slow_review)
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(client.post, f"/api/documents/{doc['id']}/evaluate")
        assert started.wait(5), "The evaluation did not start."
        try:
            if changed == "document":
                response = client.patch(f"/api/documents/{doc['id']}", json={"text": "Revised draft awaiting approval."})
                assert response.status_code == 200, response.text
            else:
                policy(client, rules=[rule(value="new requirement")])
        finally:
            release.set()
        result = pending.result(timeout=10)
    assert result.status_code == 409, result.text
    current = client.get(f"/api/documents/{doc['id']}").json()
    assert current["evaluation"] is None
    assert current["status"] == "draft"
    assert client.post(f"/api/documents/{doc['id']}/ingest").status_code == 409


def test_deletion_removes_document_and_search_entries(client):
    policy(client)
    doc = ingest(client, evaluate(client, document(client)))
    response = client.delete(f"/api/documents/{doc['id']}")
    assert response.status_code == 204
    assert client.get(f"/api/documents/{doc['id']}").status_code == 404
    assert search(client)["results"] == []
    assert client.get("/api/library").json()["chunk_count"] == 0
    activities = client.get("/api/activity").json()
    assert any("delet" in entry["action"].lower() for entry in activities)


def test_data_and_index_survive_app_restart(tmp_path):
    from backend.app.main import create_app

    with TestClient(create_app(data_dir=tmp_path)) as first:
        saved_policy = policy(first)
        saved_doc = ingest(first, evaluate(first, document(first)))
    with TestClient(create_app(data_dir=tmp_path)) as second:
        assert second.get("/api/policy").json()["revision"] == saved_policy["revision"]
        doc = second.get(f"/api/documents/{saved_doc['id']}").json()
        assert doc["status"] == "ingested"
        assert doc["text"] == saved_doc["text"]
        assert search(second)["results"][0]["document_id"] == saved_doc["id"]


def test_local_suggestions_are_nonmutating_and_do_not_invent_missing_facts(client):
    policy(client, rules=[
        rule("prohibited", kind="forbidden_text", value="confidential-password"),
        rule("missing", value="owner: Priya", critical=True),
    ])
    doc = evaluate(client, document(client, "Draft policy includes confidential-password and needs a named owner."))
    response = client.post(f"/api/documents/{doc['id']}/suggest-fixes", json={"use_ai": False})
    assert response.status_code == 200, response.text
    suggestion = response.json()
    assert suggestion["engine"] == "rules"
    assert "confidential-password" not in suggestion["text"]
    assert "owner: Priya" not in suggestion["text"]
    unchanged = client.get(f"/api/documents/{doc['id']}").json()
    assert unchanged["text"] == doc["text"]
    assert unchanged["revision"] == doc["revision"]
    applied = client.patch(f"/api/documents/{doc['id']}", json={"text": suggestion["text"]}).json()
    reviewed = evaluate(client, applied)
    assert reviewed["evaluation"]["passed"] is False


@pytest.mark.parametrize("rules,threshold", [
    ([], 80),
    ([rule(enabled=False)], 80),
    ([rule(weight=0)], 80),
    ([rule(kind="pattern", value="[invalid")], 80),
    ([rule(kind="min_words", value="many")], 80),
    ([rule(value="")], 80),
    ([rule()], 101),
    ([rule()], 0),
    ([rule("duplicate"), rule("duplicate")], 80),
])
def test_invalid_policies_are_rejected_without_mutating_current_policy(client, rules, threshold):
    before = client.get("/api/policy").json()
    response = client.put("/api/policy", json={"name": "Invalid", "threshold": threshold, "rules": rules})
    assert response.status_code in (400, 422), response.text
    assert client.get("/api/policy").json() == before


def test_upload_extracts_text_and_rejects_bad_formats(client):
    response = client.post("/api/documents/upload", files={
        "file": ("report.txt", b"Approved Zephyr report with text to review.", "text/plain"),
    })
    assert response.status_code in (200, 201), response.text
    assert "Zephyr" in response.json()["text"]
    assert response.json()["filename"] == "report.txt"
    for filename, content in (("program.exe", b"not an application"), ("empty.txt", b""), ("broken.pdf", b"not a PDF")):
        rejected = client.post("/api/documents/upload", files={"file": (filename, content)})
        assert rejected.status_code in (400, 413, 415, 422), rejected.text


def test_oversized_upload_is_rejected_without_creating_document(client):
    before = client.get("/api/documents").json()
    response = client.post("/api/documents/upload", files={
        "file": ("too-large.txt", b"a" * (15 * 1024 * 1024 + 1), "text/plain"),
    })
    assert response.status_code == 413, response.text
    assert client.get("/api/documents").json() == before


def test_search_treats_fts_operators_as_input_without_crashing(client):
    policy(client)
    doc = ingest(client, evaluate(client, document(client)))
    for query in ('" OR *', "NEAR(Zephyr)", "Zephyr OR", "' OR 1=1 --"):
        result = search(client, query)
        assert all(source["document_id"] == doc["id"] for source in result["results"])


def test_failed_validation_does_not_create_document(client):
    for payload in ({"title": "", "text": "Valid text"},
                    {"title": "Empty", "text": "   "},
                    {"title": "Large", "text": "x" * 200001}):
        response = client.post("/api/documents", json=payload)
        assert response.status_code in (400, 413, 422), response.text
    assert client.get("/api/documents").json() == []


def test_demo_is_explicit_labelled_and_idempotent(client):
    assert client.get("/api/documents").json() == []
    first = client.post("/api/demo")
    assert first.status_code in (200, 201), first.text
    assert first.json()["is_sample"] is True
    assert first.json()["evaluation"] is not None
    again = client.post("/api/demo").json()
    assert again["id"] == first.json()["id"]
    assert len(client.get("/api/documents").json()) == 1


def test_reviewer_can_read_but_only_manager_can_edit_policy(tmp_path, monkeypatch):
    from backend.app.main import create_app

    monkeypatch.setenv("PIVOT_API_KEY", "reviewer-test-key-0123456789abcdef")
    monkeypatch.setenv("PIVOT_MANAGER_KEY", "manager-test-key-0123456789abcdef")
    reviewer = {"X-API-Key": "reviewer-test-key-0123456789abcdef"}
    manager = {"X-API-Key": "manager-test-key-0123456789abcdef"}
    with TestClient(create_app(data_dir=tmp_path)) as protected:
        assert protected.get("/api/health").status_code == 200
        settings = protected.get("/api/settings").json()
        assert settings["auth_required"] is True
        assert settings["manager_key_required"] is True
        assert "test-key" not in str(settings)
        assert protected.get("/api/documents").status_code == 401
        assert protected.get("/api/documents", headers={"X-API-Key": "wrong"}).status_code == 401
        assert protected.get("/api/policy", headers=reviewer).status_code == 200
        payload = {"name": "Managed", "threshold": 80, "rules": [rule()]}
        assert protected.put("/api/policy", json=payload, headers=reviewer).status_code == 403
        assert protected.put("/api/policy", json=payload, headers=manager).status_code == 200


@pytest.mark.parametrize("reviewer,manager", [("", ""), ("a" * 32, ""), ("a" * 32, "a" * 32)])
def test_production_refuses_incomplete_or_identical_keys(tmp_path, monkeypatch, reviewer, manager):
    from backend.app.main import create_app

    monkeypatch.setenv("PIVOT_ENV", "production")
    monkeypatch.setenv("PIVOT_API_KEY", reviewer)
    monkeypatch.setenv("PIVOT_MANAGER_KEY", manager)
    with pytest.raises((ValueError, RuntimeError)):
        with TestClient(create_app(data_dir=tmp_path)):
            pass


def test_unknown_api_route_is_not_a_successful_spa_response(client):
    response = client.get("/api/does-not-exist")
    assert response.status_code == 404


def test_relative_data_directory_is_resolved_from_repository_root(monkeypatch):
    from backend.app.config import load_settings

    monkeypatch.setenv("PIVOT_DATA_DIR", "data")
    settings = load_settings()
    expected_root = Path(__file__).resolve().parents[2]
    assert settings.data_dir == expected_root / "data"


def test_streamed_request_without_content_length_is_size_limited(client):
    def chunks():
        for _ in range(16):
            yield b"x" * 100_000

    response = client.post("/api/documents", content=chunks(), headers={"Content-Type": "application/json"})
    assert "content-length" not in response.request.headers
    assert response.status_code == 413
    assert client.get("/api/documents").json() == []


@pytest.mark.parametrize("changed", ["document", "policy"])
def test_suggestions_reject_concurrent_revision_changes(client, monkeypatch, changed):
    from backend.app import main

    policy(client)
    doc = evaluate(client, document(client))
    started, release = Event(), Event()
    monkeypatch.setattr(main, "ai_available", lambda: True)

    def slow_suggestions(text, findings):
        started.set()
        assert release.wait(5)
        return {"text": text, "changes": [], "warnings": []}

    monkeypatch.setattr(main, "suggest_fixes", slow_suggestions)
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(client.post, f"/api/documents/{doc['id']}/suggest-fixes", json={"use_ai": True})
        assert started.wait(5)
        try:
            if changed == "document":
                assert client.patch(f"/api/documents/{doc['id']}", json={"text": "A new version with confirmed content."}).status_code == 200
            else:
                policy(client, rules=[rule(value="a new requirement")])
        finally:
            release.set()
        assert pending.result(timeout=10).status_code == 409


@pytest.mark.parametrize("provider_fails", [False, True])
def test_search_does_not_return_retired_sources_after_slow_ai_call(client, monkeypatch, provider_fails):
    from backend.app import main

    policy(client)
    doc = ingest(client, evaluate(client, document(client)))
    started, release = Event(), Event()
    monkeypatch.setattr(main, "ai_available", lambda: True)

    def slow_answer(query, results):
        started.set()
        assert release.wait(5)
        if provider_fails:
            raise main.AIError("The provider failed.")
        return "Zephyr retains audit records for ninety days. [1]"

    monkeypatch.setattr(main, "answer_question", slow_answer)
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(client.post, "/api/search", json={"query": "Zephyr"})
        assert started.wait(5)
        try:
            assert client.delete(f"/api/documents/{doc['id']}").status_code == 204
        finally:
            release.set()
        assert pending.result(timeout=10).status_code == 409


def test_local_only_api_rejects_external_or_malformed_origin(client):
    for origin in ("https://untrusted.example", "http://[invalid", "null"):
        assert client.get("/api/documents", headers={"Origin": origin}).status_code == 403
    assert client.get("/api/documents", headers={"Origin": "http://localhost:5173"}).status_code == 200
    assert client.get("/api/documents", headers={"Host": "untrusted.example"}).status_code == 403


def test_non_ascii_access_header_is_rejected_without_server_error(tmp_path, monkeypatch):
    from backend.app.main import create_app

    monkeypatch.setenv("PIVOT_API_KEY", "reviewer-test-key-0123456789abcdef")
    with TestClient(create_app(data_dir=tmp_path)) as protected:
        response = protected.get("/api/documents", headers=[(b"X-API-Key", b"\xff\xfe")])
        assert response.status_code == 401


def test_empty_plain_text_section_cannot_borrow_content_from_next_section(client):
    policy(client, rules=[rule(kind="required_section", value="Purpose", critical=True)])
    doc = evaluate(client, document(client, "Purpose\n\nScope\nThis policy applies to every team in the company."))
    assert doc["evaluation"]["passed"] is False


def test_repeated_heading_can_find_later_populated_section(client):
    policy(client, rules=[rule(kind="required_section", value="Purpose", critical=True)])
    doc = evaluate(client, document(client, "Purpose\nScope\n\n# Purpose\nThis procedure explains how to retain records responsibly."))
    assert doc["evaluation"]["passed"] is True


def test_unauthenticated_remote_client_cannot_spoof_localhost_header(tmp_path):
    from backend.app.main import create_app

    with TestClient(create_app(data_dir=tmp_path), client=("203.0.113.10", 12345)) as remote:
        assert remote.get("/api/documents", headers={"Host": "localhost"}).status_code == 403

