"""Controlled transport failures exercise retry policy and private diagnostics."""

from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
import json
import logging
import re

import httpx
import pytest

from backend.app import intelligence


KEY = "private-test-key-never-sent-to-a-provider"
MODEL = "gemini-flash-lite-latest"
DOCUMENT = "Owner: Security. Private source sentinel. Review access annually."
FINDING = "Private finding sentinel"
SYSTEM = "Private system sentinel"
RAW_ERROR = "Private provider error sentinel"


@pytest.fixture(autouse=True)
def configured_gemini(monkeypatch):
    monkeypatch.setenv("PIVOT_ENV", "development")
    monkeypatch.setenv("AI_API_KEY", KEY)
    monkeypatch.setenv("AI_BASE_URL", "https://generativelanguage.googleapis.com/v1beta")
    monkeypatch.setenv("AI_MODEL", MODEL)


def native_response(result):
    return {"candidates": [{"finishReason": "STOP", "content": {
        "role": "model", "parts": [{"text": json.dumps(result)}],
    }}]}


def provider(monkeypatch, handler):
    real_client = httpx.Client
    requests, sleeps = [], []

    def respond(request):
        requests.append(request)
        return handler(request)

    monkeypatch.setattr(intelligence.httpx, "Client", lambda **kwargs: real_client(
        transport=httpx.MockTransport(respond), **kwargs,
    ))
    monkeypatch.setattr(intelligence.time, "sleep", sleeps.append)
    return requests, sleeps


def diagnostics(caplog):
    return [json.loads(record.getMessage().removeprefix("ai_request "))
            for record in caplog.records
            if record.name == intelligence.__name__ and record.getMessage().startswith("ai_request ")]


def assert_no_private_values(value):
    for private in (KEY, DOCUMENT, FINDING, SYSTEM, RAW_ERROR):
        assert private not in value


def test_latest_alias_recovers_after_two_503s_with_same_reviewable_request(monkeypatch, caplog):
    caplog.set_level(logging.INFO, logger=intelligence.__name__)
    attempts = 0

    def respond(request):
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            return httpx.Response(503, json={"error": {
                "status": "UNAVAILABLE", "message": "High demand. " + RAW_ERROR + KEY,
            }})
        return httpx.Response(200, json=native_response({
            "text": DOCUMENT, "changes": [], "warnings": ["Supply verified information."],
        }))

    requests, sleeps = provider(monkeypatch, respond)
    result = intelligence.suggest_fixes(DOCUMENT, [{"name": FINDING, "status": "fail"}])
    assert result["text"] == DOCUMENT
    assert result["changes"] == []
    assert result["warnings"]
    assert len(requests) == 3 and len(sleeps) == 2
    assert 1 <= sleeps[0] <= 1.25 and 2 <= sleeps[1] <= 2.25
    assert len({request.content for request in requests}) == 1
    for request in requests:
        assert str(request.url) == f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent"
        assert request.headers["x-goog-api-key"] == KEY
        assert "authorization" not in request.headers
        assert KEY not in str(request.url) and KEY not in request.content.decode()
        generation = json.loads(request.content)["generationConfig"]
        assert generation["maxOutputTokens"] == 12000
        assert "thinkingConfig" not in generation
    events = diagnostics(caplog)
    assert len(events) == 3
    assert [event["attempt"] for event in events] == [1, 2, 3]
    assert [event["http_status"] for event in events] == [503, 503, 200]
    assert len({event["diagnostic_id"] for event in events}) == 1
    assert re.fullmatch(r"[0-9a-f]{32}", events[0]["diagnostic_id"])
    for event in events:
        assert event["operation"] == "suggest_fixes"
        assert event["provider"] == "gemini"
        assert event["model"] == MODEL
        assert event["document_chars"] == len(DOCUMENT)
        assert event["findings_count"] == 1
        assert event["request_bytes"] == len(requests[0].content)
        assert event["max_output_tokens"] == 12000
        assert event["elapsed_ms"] >= 0
    assert events[0]["provider_status"] == "UNAVAILABLE"
    assert events[0]["error_category"] == "provider_overloaded"
    assert events[0]["retry_delay_seconds"] == pytest.approx(sleeps[0], abs=0.0005)
    assert_no_private_values(caplog.text)


def test_permanent_503_is_bounded_and_reports_temporary_unavailability(monkeypatch, caplog):
    requests, sleeps = provider(monkeypatch, lambda request: httpx.Response(503, json={"error": {
        "status": "UNAVAILABLE", "message": "High demand " + RAW_ERROR + KEY,
    }}))
    with pytest.raises(intelligence.AIError) as raised:
        intelligence._chat_json(SYSTEM, {"document": DOCUMENT, "findings": [FINDING]}, max_tokens=12000)
    error = raised.value
    assert len(requests) == 4 and len(sleeps) == 3
    assert all(2 ** index <= delay <= 2 ** index + 0.25 for index, delay in enumerate(sleeps))
    assert error.retryable is True
    assert error.diagnostic_id in str(error)
    assert "503" in str(error) and "temporarily unavailable" in str(error).lower()
    assert "permissions" not in str(error).lower()
    assert {event["diagnostic_id"] for event in diagnostics(caplog)} == {error.diagnostic_id}
    assert_no_private_values(str(error) + caplog.text)


@pytest.mark.parametrize("status", [400, 401, 403, 404])
def test_permanent_client_errors_are_not_retried(monkeypatch, status):
    requests, sleeps = provider(monkeypatch, lambda request: httpx.Response(status, json={"error": {
        "status": "INVALID_ARGUMENT", "message": RAW_ERROR + KEY,
    }}))
    with pytest.raises(intelligence.AIError) as raised:
        intelligence.check_connection()
    assert len(requests) == 1 and sleeps == []
    assert raised.value.retryable is False
    assert_no_private_values(str(raised.value))


@pytest.mark.parametrize("body", [
    json.dumps({"error": {"status": RAW_ERROR + KEY, "message": DOCUMENT + FINDING + SYSTEM + KEY}}).encode(),
    json.dumps({"error": {"status": {"private": DOCUMENT}, "message": [RAW_ERROR, KEY]}}).encode(),
    ("malformed " + RAW_ERROR + KEY).encode(),
    (RAW_ERROR + KEY).encode() * 3000,
])
def test_provider_body_and_unrecognized_fields_never_enter_diagnostics(monkeypatch, caplog, body):
    provider(monkeypatch, lambda request: httpx.Response(503, content=body))
    with pytest.raises(intelligence.AIError) as raised:
        intelligence._chat_json(SYSTEM, {"document": DOCUMENT, "findings": [FINDING]})
    assert_no_private_values(str(raised.value) + caplog.text)
    events = diagnostics(caplog)
    assert len(events) == 4
    assert all("provider_status" not in event for event in events)


def test_oversized_error_stream_is_stopped_before_reading_whole_body(monkeypatch):
    streams = []

    class LargeError(httpx.SyncByteStream):
        def __init__(self):
            self.consumed = 0

        def __iter__(self):
            for _ in range(1000):
                self.consumed += 4096
                yield b"x" * 4096

    def respond(request):
        stream = LargeError()
        streams.append(stream)
        return httpx.Response(503, stream=stream)

    provider(monkeypatch, respond)
    with pytest.raises(intelligence.AIError):
        intelligence.check_connection()
    assert len(streams) == 4
    assert all(stream.consumed <= 70_000 for stream in streams)


def test_retry_after_wait_is_honored_and_connection_closed_before_sleep(monkeypatch):
    closed = []

    class Busy(httpx.SyncByteStream):
        def __iter__(self):
            yield b'{"error":{"status":"UNAVAILABLE"}}'

        def close(self):
            closed.append(True)

    attempts = 0

    def respond(request):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return httpx.Response(503, headers={"Retry-After": "6"}, stream=Busy())
        return httpx.Response(200, json=native_response({"ready": True}))

    requests, _ = provider(monkeypatch, respond)
    sleeps = []

    def sleep(delay):
        assert closed == [True]
        sleeps.append(delay)

    monkeypatch.setattr(intelligence.time, "sleep", sleep)
    assert intelligence.check_connection()["status"] == "connected"
    assert len(requests) == 2 and sleeps == [6]


def test_long_retry_after_is_left_to_user_without_early_retry(monkeypatch):
    requests, sleeps = provider(monkeypatch, lambda request: httpx.Response(
        503, headers={"Retry-After": "3600"}, json={"error": {"status": "UNAVAILABLE"}},
    ))
    with pytest.raises(intelligence.AIError) as raised:
        intelligence.check_connection()
    assert len(requests) == 1 and sleeps == []
    assert raised.value.retryable is True


@pytest.mark.parametrize("header", [None, "not-a-delay", "-1", "NaN", "Infinity"])
def test_retry_after_invalid_values_use_finite_backoff(monkeypatch, header):
    monkeypatch.setattr(intelligence.random, "uniform", lambda low, high: 0.125)
    assert intelligence._retry_delay(1, header) == 2.125


def test_retry_after_http_date_and_long_delay(monkeypatch):
    now = datetime(2026, 12, 1, tzinfo=timezone.utc)

    class FixedDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return now

    monkeypatch.setattr(intelligence, "datetime", FixedDateTime)
    monkeypatch.setattr(intelligence.random, "uniform", lambda low, high: 0)
    assert intelligence._retry_delay(0, format_datetime(now + timedelta(seconds=10))) == 10
    assert intelligence._retry_delay(0, format_datetime(now - timedelta(seconds=10))) == 1
    assert intelligence._retry_delay(0, format_datetime(now + timedelta(seconds=60))) is None
    assert intelligence._retry_delay(0, "9999999") is None


def test_network_failure_can_recover_without_logging_exception_text(monkeypatch, caplog):
    attempts = 0

    def respond(request):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise httpx.ReadTimeout(DOCUMENT + KEY, request=request)
        return httpx.Response(200, json=native_response({"ready": True}))

    requests, sleeps = provider(monkeypatch, respond)
    assert intelligence.check_connection()["status"] == "connected"
    assert len(requests) == 2 and len(sleeps) == 1
    assert_no_private_values(caplog.text)


def test_retry_budget_prevents_another_attempt_after_slow_failure(monkeypatch):
    clock = [0.0]
    monkeypatch.setattr(intelligence.time, "monotonic", lambda: clock[0])

    def respond(request):
        clock[0] += 90
        return httpx.Response(503, json={"error": {"status": "UNAVAILABLE"}})

    requests, sleeps = provider(monkeypatch, respond)
    with pytest.raises(intelligence.AIError) as raised:
        intelligence.check_connection()
    assert len(requests) == 1 and sleeps == []
    assert raised.value.retryable is True


def test_unpaired_source_surrogate_is_sanitized_before_any_request(monkeypatch, caplog):
    requests, sleeps = provider(monkeypatch, lambda request: pytest.fail("Invalid text must not reach the provider"))
    with pytest.raises(intelligence.AIError, match="invalid text or values") as raised:
        intelligence.suggest_fixes(DOCUMENT + "\ud800", [{"name": FINDING, "status": "fail"}])
    assert requests == [] and sleeps == []
    assert raised.value.retryable is False
    assert_no_private_values(str(raised.value) + caplog.text)
    assert "\\ud800" not in str(raised.value) + caplog.text


def test_slow_error_stream_stops_at_retry_deadline_without_another_attempt(monkeypatch, caplog):
    clock = [0.0]
    monkeypatch.setattr(intelligence.time, "monotonic", lambda: clock[0])

    class SlowError(httpx.SyncByteStream):
        consumed = 0
        closed = False

        def __iter__(self):
            for _ in range(1000):
                clock[0] += 31
                self.consumed += 1
                yield b"x" * 4096

        def close(self):
            self.closed = True

    stream = SlowError()
    requests, sleeps = provider(monkeypatch, lambda request: httpx.Response(503, stream=stream))
    with pytest.raises(intelligence.AIError) as raised:
        intelligence.check_connection()
    assert len(requests) == 1 and sleeps == []
    assert stream.consumed == 3 and stream.closed is True
    assert raised.value.retryable is True
    events = diagnostics(caplog)
    assert len(events) == 1
    assert events[0]["http_status"] == 503
    assert events[0]["error_category"] == "error_read_deadline"
    assert_no_private_values(str(raised.value) + caplog.text)
