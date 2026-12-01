"""Exercise the AI journey with controlled provider responses, never a live account."""

import json

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.app import intelligence
from backend.app.main import create_app


STANDARD = """# Staff writing standard
- All instructions must use plain language that a new colleague can understand.
- Every instruction must be written as a direct action for the reader.
"""
ORIGINAL = "It is incumbent upon the colleague to effectuate confirmation of access with the manager.\nThe approved workspace should be utilised for work."
REVISED = "Confirm access with your manager.\nUse the approved workspace for your work."


@pytest.fixture(autouse=True)
def isolated_environment(monkeypatch):
    monkeypatch.setenv("PIVOT_ENV", "development")
    monkeypatch.setenv("PIVOT_API_KEY", "")
    monkeypatch.setenv("PIVOT_MANAGER_KEY", "")
    monkeypatch.setenv("AI_API_KEY", "")
    monkeypatch.setenv("AI_MODEL", "gpt-4o-mini")
    monkeypatch.setenv("AI_BASE_URL", "https://api.openai.com/v1")


def activate_standard(client):
    preview = client.post("/api/policy/preview-text", json={"text": STANDARD})
    assert preview.status_code == 200, preview.text
    assert preview.json()["requires_ai"] is True
    active = client.post("/api/policy/activate", json={"draft_id": preview.json()["id"]})
    assert active.status_code == 200, active.text
    return active.json()


@pytest.mark.parametrize("wire_mode", ["openai-helper", "gemini-native"])
def test_controlled_ai_journey_requires_applied_edits_and_fresh_review(tmp_path, monkeypatch, wire_mode):
    """The model proposes; only saving, re-reviewing and ingesting publishes text."""
    monkeypatch.setenv("AI_API_KEY", "test-key-never-sent")
    calls = []

    def controlled_response(system, payload, **kwargs):
        calls.append(payload)
        if payload.get("operation") == "connection_check":
            return {"ready": True}
        if "candidate_document" in payload:
            assert payload["reference_rulebook"] == STANDARD.strip()
            candidate = payload["candidate_document"]
            passed = candidate == REVISED
            review = {
                "passed": passed,
                "evidence": "The instructions are clear direct actions." if passed else "Indirect phrasing and jargon obscure the requested actions.",
                "suggestion": "No changes needed." if passed else "Rewrite the existing instructions as short, direct actions without adding facts.",
                "quote": candidate.splitlines()[0],
            }
            if "criteria" in payload:
                return {"results": [{"rule_id": criterion["rule_id"], **review} for criterion in payload["criteria"]]}
            return review
        if "findings" in payload:
            assert payload["document"] == ORIGINAL
            assert all(finding["status"] == "fail" for finding in payload["findings"])
            return {"text": REVISED, "changes": ["Replaced jargon and passive phrasing with direct instructions."], "warnings": []}
        if "sources" in payload:
            assert all(source["excerpt"] == " ".join(REVISED.split()) for source in payload["sources"])
            return {"answer": "Use the approved workspace for your work. [1]", "citations": [1]}
        raise AssertionError(f"Unexpected controlled provider operation: {payload.keys()}")

    if wire_mode == "gemini-native":
        monkeypatch.setenv("AI_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai")
        monkeypatch.setenv("AI_MODEL", "gemini-2.5-flash-lite")
        real_client = httpx.Client

        def native_transport(request):
            assert str(request.url) == "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash-lite:generateContent"
            assert request.headers["x-goog-api-key"] == "test-key-never-sent"
            assert "authorization" not in request.headers
            body = json.loads(request.content)
            assert body["generationConfig"]["responseMimeType"] == "application/json"
            assert "systemInstruction" in body
            payload = json.loads(body["contents"][0]["parts"][0]["text"])
            result = controlled_response("", payload)
            return httpx.Response(200, json={"candidates": [{"finishReason": "STOP", "content": {"role": "model", "parts": [{"text": json.dumps(result)}]}}]})

        monkeypatch.setattr(intelligence.httpx, "Client", lambda **kwargs: real_client(transport=httpx.MockTransport(native_transport), **kwargs))
    else:
        monkeypatch.setattr(intelligence, "_chat_json", controlled_response)
    with TestClient(create_app(data_dir=tmp_path)) as client:
        if wire_mode == "gemini-native":
            settings = client.get("/api/settings").json()
            assert settings["ai_provider"] == "gemini"
            assert settings["ai_model"] == "gemini-2.5-flash-lite"
            assert "test-key-never-sent" not in json.dumps(settings)
        assert client.post("/api/settings/ai/check").json()["status"] == "connected"
        active = activate_standard(client)
        document = client.post("/api/documents", json={"title": "Working guide", "text": ORIGINAL}).json()
        path = f'/api/documents/{document["id"]}'
        first = client.post(path + "/evaluate")
        assert first.status_code == 200, first.text
        assert first.json()["score"] == 0
        assert first.json()["evaluation"]["status"] == "complete"
        assert first.json()["evaluation"]["counts"]["failed"] == len(active["rules"])
        assert client.post(path + "/ingest").status_code == 409

        suggestion = client.post(path + "/suggest-fixes", json={"use_ai": True})
        assert suggestion.status_code == 200, suggestion.text
        assert suggestion.json()["engine"] == "ai"
        assert suggestion.json()["text"] == REVISED
        assert client.get(path).json()["text"] == ORIGINAL
        assert client.get("/api/library").json()["document_count"] == 0

        saved = client.patch(path, json={"text": suggestion.json()["text"]})
        assert saved.status_code == 200, saved.text
        assert saved.json()["evaluation"] is None
        assert client.post(path + "/ingest").status_code == 409
        second = client.post(path + "/evaluate").json()
        assert second["evaluation"]["passed"] is True
        assert second["score"] == 100
        assert second["evaluation"]["counts"]["unverified"] == 0
        assert client.post(path + "/ingest").status_code == 200
        search = client.post("/api/search", json={"query": "workspace"}).json()
        assert search["engine"] == "ai"
        assert search["answer"] == "Use the approved workspace for your work. [1]"
        assert search["results"][0]["document_id"] == document["id"]
        assert client.get("/api/library").json()["document_count"] == 1
    # One call per operation here: connection, review, suggestion, review, answer.
    assert len(calls) == 5


def test_missing_key_is_incomplete_not_a_zero_percent_failure(tmp_path, monkeypatch):
    def forbidden_provider_call(*args, **kwargs):
        raise AssertionError("A review without credentials must not contact a provider")

    monkeypatch.setattr(intelligence, "_chat_json", forbidden_provider_call)
    with TestClient(create_app(data_dir=tmp_path)) as client:
        active = activate_standard(client)
        doc = client.post("/api/documents", json={"title": "Unassessed guide", "text": ORIGINAL}).json()
        review = client.post(f'/api/documents/{doc["id"]}/evaluate')
        assert review.status_code == 200, review.text
        current = review.json()
        assert current["score"] is None
        assert current["status"] == "awaiting_review"
        assert current["evaluation"]["status"] == "incomplete"
        assert current["evaluation"]["counts"] == {"passed": 0, "failed": 0, "unverified": len(active["rules"])}
        assert current["evaluation"]["passed"] is False
        assert client.post(f'/api/documents/{doc["id"]}/ingest').status_code == 409
        assert client.get("/api/library").json()["document_count"] == 0


def test_connection_diagnostic_is_manager_only_and_contains_no_key(tmp_path, monkeypatch):
    monkeypatch.setenv("PIVOT_API_KEY", "reviewer-test-access")
    monkeypatch.setenv("PIVOT_MANAGER_KEY", "manager-test-access")
    monkeypatch.setenv("AI_API_KEY", "private-provider-key-for-test")
    calls = []

    def ready(system, payload, **kwargs):
        calls.append(payload)
        return {"ready": True}

    monkeypatch.setattr(intelligence, "_chat_json", ready)
    with TestClient(create_app(data_dir=tmp_path)) as client:
        assert client.post("/api/settings/ai/check").status_code == 401
        assert client.post("/api/settings/ai/check", headers={"X-API-Key": "reviewer-test-access"}).status_code == 403
        result = client.post("/api/settings/ai/check", headers={"X-API-Key": "manager-test-access"})
        assert result.status_code == 200, result.text
        assert result.json()["status"] == "connected"
        assert "private-provider-key-for-test" not in result.text
        assert calls == [{"operation": "connection_check"}]


def test_connection_diagnostic_reports_missing_configuration_and_provider_quota(tmp_path, monkeypatch):
    with TestClient(create_app(data_dir=tmp_path)) as client:
        absent = client.post("/api/settings/ai/check")
        assert absent.status_code == 503
        assert "AI_API_KEY" in absent.json()["detail"]

        monkeypatch.setenv("AI_API_KEY", "private-test-key")

        def quota_error(*args, **kwargs):
            raise intelligence.AIError("The AI provider is rate-limited or out of quota. Check the provider account and try again later.")

        monkeypatch.setattr(intelligence, "_chat_json", quota_error)
        quota = client.post("/api/settings/ai/check")
        assert quota.status_code == 502
        assert "out of quota" in quota.json()["detail"]
        assert "private-test-key" not in quota.text
