"""Provider failures must remain diagnosable without changing or exposing data."""

import json
import logging
import re

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.app import intelligence


TEST_KEY = "diagnostic-test-private-key"
PRIVATE_TEXT = "Private document sentinel. Draft access guidance belongs to Security."
PRIVATE_PROVIDER_MESSAGE = "Private provider message sentinel"
MODEL = "gemini-flash-lite-latest"


@pytest.fixture
def configured_gemini(monkeypatch):
    monkeypatch.setenv("PIVOT_ENV", "development")
    monkeypatch.setenv("PIVOT_API_KEY", "")
    monkeypatch.setenv("PIVOT_MANAGER_KEY", "")
    monkeypatch.setenv("AI_API_KEY", TEST_KEY)
    monkeypatch.setenv("AI_BASE_URL", "https://generativelanguage.googleapis.com/v1beta")
    monkeypatch.setenv("AI_MODEL", MODEL)
    monkeypatch.setattr(intelligence.time, "sleep", lambda _: None)


@pytest.mark.parametrize("upstream_status,app_status,attempts", [(503, 503, 4), (401, 502, 1)])
def test_failed_native_suggestions_report_safe_diagnostics_without_mutation(
    configured_gemini, monkeypatch, tmp_path, caplog, upstream_status, app_status, attempts,
):
    from backend.app.main import create_app

    real_client = httpx.Client
    requests = []

    def respond(request):
        requests.append(request)
        assert str(request.url) == (
            f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent"
        )
        assert request.headers["x-goog-api-key"] == TEST_KEY
        body = json.loads(request.content)
        payload = json.loads(body["contents"][0]["parts"][0]["text"])
        assert payload["document"] == PRIVATE_TEXT
        assert len(payload["findings"]) == 1
        assert payload["findings"][0]["status"] == "fail"
        return httpx.Response(upstream_status, json={"error": {
            "code": upstream_status,
            "status": "UNAVAILABLE" if upstream_status == 503 else "UNAUTHENTICATED",
            "message": f"{PRIVATE_PROVIDER_MESSAGE}: {PRIVATE_TEXT} {TEST_KEY}",
        }})

    monkeypatch.setattr(
        intelligence.httpx, "Client",
        lambda **kwargs: real_client(transport=httpx.MockTransport(respond), **kwargs),
    )
    caplog.set_level(logging.INFO)
    with TestClient(create_app(data_dir=tmp_path)) as client:
        policy_response = client.put("/api/policy", json={
            "name": "Private rulebook sentinel",
            "threshold": 100,
            "rules": [{
                "id": "no-draft", "name": "Remove draft label", "description": "",
                "kind": "forbidden_text", "value": "Draft", "weight": 10,
                "critical": True, "enabled": True,
            }],
        })
        assert policy_response.status_code == 200
        created = client.post("/api/documents", json={"title": "Private title sentinel", "text": PRIVATE_TEXT})
        assert created.status_code == 201
        path = f"/api/documents/{created.json()['id']}"
        evaluated = client.post(path + "/evaluate")
        assert evaluated.status_code == 200
        before_document = client.get(path).json()
        before_policy = client.get("/api/policy").json()
        before_activity = client.get("/api/activity").json()
        before_library = client.get("/api/library").json()

        response = client.post(path + "/suggest-fixes", json={"use_ai": True})

        assert response.status_code == app_status
        assert "Your document has not changed." in response.json()["detail"]
        diagnostic_id = response.headers["X-AI-Diagnostic-ID"]
        assert re.fullmatch(r"[0-9a-f]{8,64}", diagnostic_id)
        assert response.json()["detail"].count(diagnostic_id) == 1
        assert client.get(path).json() == before_document
        assert client.get("/api/policy").json() == before_policy
        assert client.get("/api/activity").json() == before_activity
        assert client.get("/api/library").json() == before_library
        assert client.post(path + "/ingest").status_code == 409

    assert len(requests) == attempts
    visible_diagnostics = response.text + str(response.headers) + caplog.text
    for private_value in (
        TEST_KEY, PRIVATE_TEXT, PRIVATE_PROVIDER_MESSAGE,
        "Private title sentinel", "Private rulebook sentinel",
    ):
        assert private_value not in visible_diagnostics
