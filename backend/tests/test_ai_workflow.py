"""AI setup and review uncertainty never masquerade as failed compliance."""
import json

import httpx
import pytest

from backend.app import evaluation, intelligence


def rule(identifier, **changes):
    return {"id": identifier, "name": identifier, "kind": "ai_review", "value": "Name a responsible owner.", "weight": 1, "critical": False, "enabled": True, **changes}


def decision(identifier, **changes):
    return {"rule_id": identifier, "passed": True, "evidence": "A team is named.", "suggestion": "", "quote": "Owner: Security", **changes}


def test_incomplete_review_has_no_compliance_score_and_cannot_ingest(monkeypatch):
    monkeypatch.delenv("AI_API_KEY", raising=False)
    policy = {"revision": 1, "threshold": 80, "rules": [rule("local", kind="required_text", value="Owner:", weight=99), rule("semantic")]}
    document = {"revision": 1, "text": "Owner: Security"}
    result = evaluation.evaluate_document(document, policy)
    assert result["score"] is None
    assert result["status"] == "incomplete"
    assert result["counts"] == {"passed": 1, "failed": 0, "unverified": 1}
    assert "confirmed gaps" in result["summary"]
    assert not result["passed"]
    assert not evaluation.is_eligible({**document, "evaluation": result}, policy)


def test_completed_review_retains_weighted_threshold(monkeypatch):
    monkeypatch.setenv("AI_API_KEY", "test-only-key")
    monkeypatch.setattr(intelligence, "_chat_json", lambda *a, **kw: {"results": [decision("owner"), decision("review", passed=False, evidence="Review date absent.", suggestion="Supply a verified date.", quote="")]})
    policy = {"revision": 1, "threshold": 80, "rules": [rule("owner", weight=9), rule("review")]}
    document = {"revision": 1, "text": "Owner: Security"}
    result = evaluation.evaluate_document(document, policy)
    assert result["score"] == 90
    assert result["status"] == "complete"
    assert result["counts"] == {"passed": 1, "failed": 1, "unverified": 0}
    assert result["passed"]
    assert evaluation.is_eligible({**document, "evaluation": result}, policy)


def test_twenty_five_checks_use_three_bounded_calls_with_separate_documents(monkeypatch):
    calls = []
    def respond(system, payload, **kwargs):
        calls.append(payload)
        assert kwargs["max_tokens"] == 8000
        return {"results": [decision(item["rule_id"]) for item in reversed(payload["criteria"])]}
    monkeypatch.setattr(intelligence, "_chat_json", respond)
    result = intelligence.review_rules("Owner: Security", [rule(f"r{i}") for i in range(25)], "The policy must name an owner.")
    assert len(calls) == 3
    assert [len(call["criteria"]) for call in calls] == [10, 10, 5]
    assert len(result) == 25 and all(value["passed"] for value in result.values())
    assert all(call["candidate_document"] == "Owner: Security" for call in calls)
    assert all(call["reference_rulebook"] == "The policy must name an owner." for call in calls)


@pytest.mark.parametrize("results", [
    [decision("a"), decision("a")],
    [decision("a"), decision("other")],
    [decision("a"), {"rule_id": 2}],
    "invalid",
])
def test_ambiguous_batch_ids_are_never_assigned_to_rules(monkeypatch, results):
    monkeypatch.setattr(intelligence, "_chat_json", lambda *a, **kw: {"results": results})
    reviewed = intelligence.review_rules("Owner: Security", [rule("a"), rule("b")])
    assert all("error" in review for review in reviewed.values())


def test_missing_result_preserves_other_valid_results_without_assuming_failure(monkeypatch):
    monkeypatch.setattr(intelligence, "_chat_json", lambda *a, **kw: {"results": [decision("a")]})
    reviewed = intelligence.review_rules("Owner: Security", [rule("a"), rule("b")])
    assert reviewed["a"]["passed"] is True
    assert "error" in reviewed["b"]
    assert "passed" not in reviewed["b"]


@pytest.mark.parametrize("invalid", [
    {"quote": "Owner: Legal"},
    {"quote": ""},
    {"passed": "true"},
    {"evidence": ""},
])
def test_invalid_pass_is_unverified_per_rule(monkeypatch, invalid):
    monkeypatch.setattr(intelligence, "_chat_json", lambda *a, **kw: {"results": [decision("a"), decision("b", **invalid)]})
    reviewed = intelligence.review_rules("Owner: Security", [rule("a"), rule("b")], "Owner: Legal")
    assert reviewed["a"]["passed"] is True
    assert "error" in reviewed["b"]


def test_provider_error_stops_remaining_batches_and_explains_blocker(monkeypatch):
    calls = []
    def respond(*args, **kwargs):
        calls.append(1)
        raise intelligence.AIError("The AI provider is rate-limited or out of quota. Check the provider account and try again later.")
    monkeypatch.setenv("AI_API_KEY", "test-only-key")
    monkeypatch.setattr(intelligence, "_chat_json", respond)
    policy = {"revision": 1, "threshold": 85, "rules": [rule(f"r{i}") for i in range(25)]}
    result = evaluation.evaluate_document({"revision": 1, "text": "Owner: Security"}, policy)
    assert len(calls) == 1
    assert result["score"] is None
    assert result["counts"]["unverified"] == 25
    assert all("quota" in finding["evidence"] for finding in result["results"])


def test_connection_check_uses_tiny_request_without_document_or_key_in_payload(monkeypatch):
    monkeypatch.setenv("AI_API_KEY", "test-only-secret")
    monkeypatch.setenv("AI_MODEL", "gpt-4o-mini")
    captured = {}
    def respond(system, payload, **kwargs):
        captured.update(payload=payload, **kwargs)
        return {"ready": True}
    monkeypatch.setattr(intelligence, "_chat_json", respond)
    response = intelligence.check_connection()
    assert response["status"] == "connected"
    assert response["model"] == "gpt-4o-mini"
    assert captured == {"payload": {"operation": "connection_check"}, "max_tokens": 32}
    assert "test-only-secret" not in json.dumps(response)


def test_connection_check_requires_key(monkeypatch):
    monkeypatch.delenv("AI_API_KEY", raising=False)
    with pytest.raises(intelligence.AIError, match="AI_API_KEY"):
        intelligence.check_connection()


@pytest.mark.parametrize("status,fragment", [(401, "rejected access"), (403, "rejected access"), (429, "quota")])
def test_connection_errors_are_actionable_without_exposing_provider_body(monkeypatch, status, fragment):
    monkeypatch.setenv("AI_API_KEY", "test-only-secret")
    monkeypatch.setenv("AI_BASE_URL", "https://api.openai.com/v1")
    monkeypatch.setattr(intelligence.time, "sleep", lambda seconds: None)
    real_client = httpx.Client
    monkeypatch.setattr(intelligence.httpx, "Client", lambda **kwargs: real_client(transport=httpx.MockTransport(lambda request: httpx.Response(status, json={"error": "private provider body test-only-secret"})), **kwargs))
    with pytest.raises(intelligence.AIError, match=fragment) as error:
        intelligence.check_connection()
    assert "private provider body" not in str(error.value)
    assert "test-only-secret" not in str(error.value)


def test_connection_requires_expected_json_response(monkeypatch):
    monkeypatch.setattr(intelligence, "_chat_json", lambda *a, **kw: {"ready": "true"})
    with pytest.raises(intelligence.AIError, match="expected format"):
        intelligence.check_connection()
