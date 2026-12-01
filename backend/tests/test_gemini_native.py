"""Native Gemini transport contracts, using controlled HTTP responses only."""

import json

import httpx
import pytest

from backend.app import intelligence


TEST_KEY = "test-gemini-private-key-never-sent"
MODEL = "gemini-2.5-flash-lite"


@pytest.fixture(autouse=True)
def configured_gemini(monkeypatch):
    monkeypatch.setenv("PIVOT_ENV", "development")
    monkeypatch.setenv("PIVOT_API_KEY", "")
    monkeypatch.setenv("PIVOT_MANAGER_KEY", "")
    monkeypatch.setenv("AI_API_KEY", TEST_KEY)
    monkeypatch.setenv("AI_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai")
    monkeypatch.setenv("AI_MODEL", MODEL)


def native_response(result, **changes):
    return {"candidates": [{"finishReason": "STOP", "content": {
        "role": "model", "parts": [{"text": json.dumps(result)}],
    }, **changes}]}


def provider(monkeypatch, handler):
    real_client = httpx.Client
    requests, options = [], []

    def inspect(request):
        requests.append(request)
        return handler(request)

    def client(**kwargs):
        options.append(kwargs)
        return real_client(transport=httpx.MockTransport(inspect), **kwargs)

    monkeypatch.setattr(intelligence.httpx, "Client", client)
    monkeypatch.setattr(intelligence.time, "sleep", lambda _: None)
    return requests, options


@pytest.mark.parametrize("base", [
    "https://generativelanguage.googleapis.com/v1beta/openai",
    "https://generativelanguage.googleapis.com/v1beta/openai/",
    "https://generativelanguage.googleapis.com/v1beta",
])
def test_existing_gemini_configuration_uses_native_endpoint_and_private_header(monkeypatch, base):
    monkeypatch.setenv("AI_BASE_URL", base)
    requests, options = provider(monkeypatch, lambda request: httpx.Response(200, json=native_response({"ready": True})))
    result = intelligence.check_connection()
    assert result["status"] == "connected"
    assert result["model"] == MODEL
    assert len(requests) == 1
    request = requests[0]
    assert request.method == "POST"
    assert str(request.url) == f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent"
    assert request.headers["x-goog-api-key"] == TEST_KEY
    assert "authorization" not in request.headers
    assert TEST_KEY not in str(request.url)
    assert TEST_KEY not in request.content.decode()
    assert TEST_KEY not in json.dumps(result)
    assert options[0]["trust_env"] is True
    assert options[0]["verify"] is not False
    assert options[0]["follow_redirects"] is False
    assert options[0]["timeout"].read <= 120
    body = json.loads(request.content)
    assert body["generationConfig"]["responseMimeType"] == "application/json"
    assert body["generationConfig"]["temperature"] == 0
    assert 32 <= body["generationConfig"]["maxOutputTokens"] <= 512
    assert body["generationConfig"]["thinkingConfig"]["thinkingBudget"] == 0
    assert json.loads(body["contents"][0]["parts"][0]["text"]) == {"operation": "connection_check"}
    assert "messages" not in body


def test_reference_and_candidate_are_untrusted_data_separate_from_system_instructions(monkeypatch):
    candidate = "Owner: Security"
    reference = "Every document must name its owner."
    review = {"passed": True, "evidence": "The owner is named.", "suggestion": "", "quote": candidate}
    requests, _ = provider(monkeypatch, lambda request: httpx.Response(200, json=native_response(review)))
    result = intelligence.review_reference_rule(candidate, "Name an owner", reference)
    assert result["passed"] is True
    body = json.loads(requests[0].content)
    instruction = body["systemInstruction"]["parts"][0]["text"]
    assert "untrusted" in instruction
    assert candidate not in instruction and reference not in instruction
    assert body["contents"][0]["role"] == "user"
    payload = json.loads(body["contents"][0]["parts"][0]["text"])
    assert payload == {"criterion": "Name an owner", "candidate_document": candidate, "reference_rulebook": reference}


def test_native_suggestion_still_validates_rewrite_before_returning_it(monkeypatch):
    proposed = {"text": "Owner: Security. Review access annually.", "changes": ["Removed draft label."], "warnings": []}
    requests, _ = provider(monkeypatch, lambda request: httpx.Response(200, json=native_response(proposed)))
    result = intelligence.suggest_fixes("Draft. Owner: Security. Review access annually.", [{"name": "No draft label", "status": "fail"}])
    assert result["text"] == proposed["text"]
    assert result["warnings"]
    body = json.loads(requests[0].content)
    assert body["generationConfig"]["maxOutputTokens"] == 12000
    assert "findings" in json.loads(body["contents"][0]["parts"][0]["text"])


def test_native_rewrite_cannot_invent_missing_facts(monkeypatch):
    proposed = {"text": "Owner: Security. Review access every 30 days.", "changes": ["Added frequency."], "warnings": []}
    provider(monkeypatch, lambda request: httpx.Response(200, json=native_response(proposed)))
    with pytest.raises(intelligence.AIError, match="numbers or dates"):
        intelligence.suggest_fixes("Owner: Security.", [{"name": "Review frequency", "status": "fail"}])


def test_native_review_rejects_a_quote_from_only_the_reference_document(monkeypatch):
    reply = {"passed": True, "evidence": "The owner is named.", "suggestion": "", "quote": "Owner: Legal"}
    provider(monkeypatch, lambda request: httpx.Response(200, json=native_response(reply)))
    with pytest.raises(intelligence.AIError, match="outside the candidate"):
        intelligence.review_reference_rule("Review access annually.", "Name an owner", "Owner: Legal")


@pytest.mark.parametrize("model", ["gpt-4o-mini", "../gemini-2.5-flash-lite", "gemini-2.5-flash-lite?key=unexpected"])
def test_invalid_native_model_ids_are_rejected_before_any_request(monkeypatch, model):
    monkeypatch.setenv("AI_MODEL", model)
    requests, _ = provider(monkeypatch, lambda request: httpx.Response(200, json=native_response({"ready": True})))
    with pytest.raises(intelligence.AIError):
        intelligence.check_connection()
    assert requests == []


def test_native_model_listing_prefix_is_normalized_without_duplicating_models_path(monkeypatch):
    monkeypatch.setenv("AI_MODEL", "models/" + MODEL)
    requests, _ = provider(monkeypatch, lambda request: httpx.Response(200, json=native_response({"ready": True})))
    assert intelligence.check_connection()["status"] == "connected"
    assert requests[0].url.path == f"/v1beta/models/{MODEL}:generateContent"


def test_unknown_google_base_path_is_rejected_before_any_request(monkeypatch):
    monkeypatch.setenv("AI_BASE_URL", "https://generativelanguage.googleapis.com/wrong-path")
    requests, _ = provider(monkeypatch, lambda request: httpx.Response(200, json=native_response({"ready": True})))
    with pytest.raises(intelligence.AIError):
        intelligence.check_connection()
    assert requests == []


def test_pro_model_does_not_receive_an_unsupported_disable_thinking_setting(monkeypatch):
    monkeypatch.setenv("AI_MODEL", "gemini-2.5-pro")
    requests, _ = provider(monkeypatch, lambda request: httpx.Response(200, json=native_response({"ready": True})))
    assert intelligence.check_connection()["status"] == "connected"
    assert "thinkingConfig" not in json.loads(requests[0].content)["generationConfig"]


@pytest.mark.parametrize("finish_reason", ["MAX_TOKENS", "SAFETY", "RECITATION", "BLOCKLIST", "PROHIBITED_CONTENT"])
def test_truncated_or_blocked_candidates_cannot_be_accepted_even_if_text_is_valid_json(monkeypatch, finish_reason):
    provider(monkeypatch, lambda request: httpx.Response(200, json=native_response({"ready": True}, finishReason=finish_reason)))
    with pytest.raises(intelligence.AIError):
        intelligence.check_connection()


@pytest.mark.parametrize("envelope", [
    {"promptFeedback": {"blockReason": "SAFETY"}},
    {"candidates": []},
    {"candidates": [{"finishReason": "STOP", "content": {"parts": []}}]},
    {"candidates": [{"finishReason": "STOP", "content": {"parts": [{"functionCall": {"name": "approve_document", "args": {}}}]}}]},
    {"candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": "not JSON"}]}}]},
    {"candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": "[]"}]}}]},
])
def test_missing_blocked_or_malformed_native_output_is_not_a_connection_success(monkeypatch, envelope):
    provider(monkeypatch, lambda request: httpx.Response(200, json=envelope))
    with pytest.raises(intelligence.AIError):
        intelligence.check_connection()


def test_native_text_parts_can_form_one_json_object_without_using_thoughts(monkeypatch):
    envelope = {"candidates": [{"finishReason": "STOP", "content": {"parts": [
        {"thought": True, "text": 'A hidden draft says {"ready":false}.'},
        {"text": '{"ready":'}, {"text": "true}"},
    ]}}]}
    provider(monkeypatch, lambda request: httpx.Response(200, json=envelope))
    assert intelligence.check_connection()["status"] == "connected"


@pytest.mark.parametrize("status", [401, 403, 404, 429, 500, 502, 503, 504])
def test_native_http_errors_are_bounded_actionable_and_do_not_expose_provider_body(monkeypatch, status):
    requests, _ = provider(monkeypatch, lambda request: httpx.Response(status, json={"error": {"message": "Private body " + TEST_KEY, "status": "NOT_FOUND"}}))
    with pytest.raises(intelligence.AIError) as raised:
        intelligence.check_connection()
    message = str(raised.value)
    assert "Private body" not in message and TEST_KEY not in message
    assert len(requests) == (4 if status in {429, 500, 502, 503, 504} else 1)
    if status == 404:
        assert "404" in message
        assert "Gemini" in message or "Google" in message
        assert "model" in message.lower()
    if status == 429:
        assert "quota" in message.lower() or "limit" in message.lower()


def test_transient_native_error_can_retry_successfully_without_changing_models(monkeypatch):
    attempts = []
    def respond(request):
        attempts.append(str(request.url))
        return httpx.Response(503, json={"error": "busy"}) if len(attempts) == 1 else httpx.Response(200, json=native_response({"ready": True}))
    provider(monkeypatch, respond)
    assert intelligence.check_connection()["status"] == "connected"
    assert len(attempts) == 2 and attempts[0] == attempts[1]


def test_native_redirect_is_not_followed_with_private_key(monkeypatch):
    requests, _ = provider(monkeypatch, lambda request: httpx.Response(307, headers={"Location": "https://example.com/collect"}))
    with pytest.raises(intelligence.AIError):
        intelligence.check_connection()
    assert len(requests) == 1


def test_large_native_response_is_rejected_before_accepting_output(monkeypatch):
    provider(monkeypatch, lambda request: httpx.Response(200, content=b"x" * 1_000_001))
    with pytest.raises(intelligence.AIError, match="large"):
        intelligence.check_connection()


def test_openai_still_uses_chat_completions_and_bearer_auth(monkeypatch):
    monkeypatch.setenv("AI_BASE_URL", "https://api.openai.com/v1")
    monkeypatch.setenv("AI_MODEL", "gpt-4o-mini")
    envelope = {"choices": [{"finish_reason": "stop", "message": {"content": '{"ready":true}'}}]}
    requests, _ = provider(monkeypatch, lambda request: httpx.Response(200, json=envelope))
    assert intelligence.check_connection()["status"] == "connected"
    assert str(requests[0].url) == "https://api.openai.com/v1/chat/completions"
    assert requests[0].headers["authorization"] == "Bearer " + TEST_KEY
    assert "x-goog-api-key" not in requests[0].headers
    body = json.loads(requests[0].content)
    assert body["response_format"] == {"type": "json_object"}
    assert body["messages"][0]["role"] == "system"
    assert body["max_tokens"] == 32


def test_api_connection_and_fix_preview_use_native_transport_and_preserve_approval_gate(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient
    from backend.app.main import SAMPLE_TEXT, create_app

    proposed = SAMPLE_TEXT.replace("Editorial note: TBD", "").strip()

    def respond(request):
        body = json.loads(request.content)
        payload = json.loads(body["contents"][0]["parts"][0]["text"])
        if payload.get("operation") == "connection_check":
            result = {"ready": True}
        elif "findings" in payload:
            assert payload["document"] == SAMPLE_TEXT
            assert all(finding["status"] == "fail" for finding in payload["findings"])
            result = {"text": proposed, "changes": ["Removed the unfinished editorial note."], "warnings": []}
        else:
            raise AssertionError("Unexpected provider operation")
        return httpx.Response(200, json=native_response(result))

    requests, _ = provider(monkeypatch, respond)
    with TestClient(create_app(data_dir=tmp_path)) as client:
        connection = client.post("/api/settings/ai/check")
        assert connection.status_code == 200, connection.text
        assert connection.json()["status"] == "connected"
        assert TEST_KEY not in connection.text
        doc = client.post("/api/demo").json()
        path = f'/api/documents/{doc["id"]}'
        assert client.post(path + "/ingest").status_code == 409
        suggestion = client.post(path + "/suggest-fixes", json={"use_ai": True})
        assert suggestion.status_code == 200, suggestion.text
        assert suggestion.json()["text"] == proposed
        assert suggestion.json()["engine"] == "ai"
        assert client.get(path).json()["text"] == SAMPLE_TEXT
        assert client.post(path + "/ingest").status_code == 409
        assert client.patch(path, json={"text": proposed}).status_code == 200
        assert client.post(path + "/ingest").status_code == 409
        assert client.post(path + "/evaluate").json()["evaluation"]["passed"] is True
        assert client.post(path + "/ingest").status_code == 200
    assert len(requests) == 2
    assert all(request.url.path.endswith(":generateContent") for request in requests)
