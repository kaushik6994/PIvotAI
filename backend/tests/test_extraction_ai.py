"""Real file-format parsing and bounded/untrusted AI boundary checks."""

from io import BytesIO
import json
import zipfile

import httpx
import pytest

from backend.app import extraction, intelligence


def office_bytes(document) -> bytes:
    stream = BytesIO()
    document.save(stream)
    return stream.getvalue()


@pytest.mark.parametrize("extension", ["txt", "md"])
def test_plain_text_preserves_readable_content(extension):
    text = "# Access policy\n\nOwner: Information Security\nReview every quarter."
    parsed = extraction.extract_document(f"policy.{extension}", text.encode())
    assert "Access policy" in parsed
    assert "Owner: Information Security" in parsed
    assert "Review every quarter." in parsed


def test_utf8_bom_and_international_text():
    text = "Résumé policy — उपयोगकर्ता नियम"
    parsed = extraction.extract_document("policy.txt", text.encode("utf-8-sig"))
    assert text in parsed
    assert "\ufeff" not in parsed


def test_csv_preserves_quoted_cells():
    data = b'Rule,Owner\n"Access, review",Security\nRetention,Legal\n'
    parsed = extraction.extract_document("controls.csv", data)
    assert "Access, review" in parsed
    assert "Security" in parsed
    assert "Retention" in parsed


def test_json_preserves_nested_values():
    data = json.dumps({"policy": {"owner": "Operations", "review": "Quarterly"}}).encode()
    parsed = extraction.extract_document("policy.json", data)
    assert "Operations" in parsed
    assert "Quarterly" in parsed


def test_malformed_json_is_rejected():
    with pytest.raises(extraction.ExtractionError):
        extraction.extract_document("broken.json", b'{"policy":')


def test_html_extracts_text_and_excludes_executable_or_hidden_markup():
    data = b"""<!doctype html><html><head><style>.secret { display:none }</style>
    <script>window.__sensitive_marker = 'hidden payload';</script></head>
    <body><h1>Retention policy</h1><p>Keep signed agreements for seven years.</p></body></html>"""
    parsed = extraction.extract_document("policy.html", data)
    assert "Retention policy" in parsed
    assert "Keep signed agreements for seven years." in parsed
    assert "__sensitive_marker" not in parsed
    assert "hidden payload" not in parsed
    assert "display:none" not in parsed
    assert "<h1>" not in parsed


def test_docx_extracts_heading_paragraph_and_table():
    from docx import Document

    document = Document()
    document.add_heading("Vendor review", level=1)
    document.add_paragraph("Assess vendors before sharing customer data.")
    table = document.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "Owner"
    table.cell(0, 1).text = "Frequency"
    table.cell(1, 0).text = "Procurement"
    table.cell(1, 1).text = "Annually"
    parsed = extraction.extract_document("vendor.docx", office_bytes(document))
    assert "Vendor review" in parsed
    assert "Assess vendors" in parsed
    assert "Procurement" in parsed
    assert "Annually" in parsed


def test_xlsx_extracts_cells_without_calculating_formulas():
    from openpyxl import Workbook

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Controls"
    sheet.append(["Control", "Owner"])
    sheet.append(["Account review", "Security"])
    sheet.append(["Calculated", "=123456+654321"])
    parsed = extraction.extract_document("controls.xlsx", office_bytes(workbook))
    assert "Account review" in parsed
    assert "Security" in parsed
    assert "777777" not in parsed


def test_pptx_extracts_slide_text():
    from pptx import Presentation

    presentation = Presentation()
    slide = presentation.slides.add_slide(presentation.slide_layouts[1])
    slide.shapes.title.text = "Project recommendations"
    slide.placeholders[1].text = "Review the evaluation dataset before launch."
    parsed = extraction.extract_document("report.pptx", office_bytes(presentation))
    assert "Project recommendations" in parsed
    assert "Review the evaluation dataset" in parsed


def test_pdf_extracts_selectable_text():
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

    writer = PdfWriter()
    page = writer.add_blank_page(width=300, height=300)
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    page[NameObject("/Resources")] = DictionaryObject(
        {NameObject("/Font"): DictionaryObject({NameObject("/F1"): writer._add_object(font)})}
    )
    content = DecodedStreamObject()
    content.set_data(b"BT /F1 12 Tf 20 200 Td (Owner: Security) Tj ET")
    page[NameObject("/Contents")] = writer._add_object(content)
    stream = BytesIO()
    writer.write(stream)
    parsed = extraction.extract_document("access.pdf", stream.getvalue())
    assert "Owner: Security" in parsed


def test_pdf_without_text_requires_ocr_instead_of_accepting_empty_content():
    from pypdf import PdfWriter

    writer = PdfWriter()
    writer.add_blank_page(width=300, height=300)
    stream = BytesIO()
    writer.write(stream)
    with pytest.raises(extraction.ExtractionError):
        extraction.extract_document("scanned.pdf", stream.getvalue())


def test_encrypted_pdf_is_rejected():
    from pypdf import PdfWriter

    writer = PdfWriter()
    writer.add_blank_page(width=300, height=300)
    writer.encrypt("test-only-password")
    stream = BytesIO()
    writer.write(stream)
    with pytest.raises(extraction.ExtractionError):
        extraction.extract_document("encrypted.pdf", stream.getvalue())


@pytest.mark.parametrize(
    ("name", "data"),
    [
        ("policy.exe", b"not a supported document"),
        ("policy", b"missing extension"),
        ("empty.txt", b" \n\t "),
        ("binary.txt", b"\x00\x01\xff\x00\x80"),
        ("invalid.pdf", b"plain text renamed as a PDF"),
        ("invalid.docx", b"plain text renamed as Word"),
    ],
)
def test_invalid_or_unsupported_files_are_rejected(name, data):
    with pytest.raises(extraction.ExtractionError):
        extraction.extract_document(name, data)


def test_input_size_limit_is_enforced():
    with pytest.raises(extraction.ExtractionError):
        extraction.extract_document("oversized.txt", b"a" * (15 * 1024 * 1024 + 1))


def test_extracted_text_size_limit_is_enforced():
    with pytest.raises(extraction.ExtractionError):
        extraction.extract_document("long.txt", b"a" * 200_001)


def test_unsafe_office_zip_member_is_rejected():
    stream = BytesIO()
    with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("../outside.xml", "<document>unsafe member</document>")
        archive.writestr("word/document.xml", "<document>Policy</document>")
    with pytest.raises(extraction.ExtractionError):
        extraction.extract_document("unsafe.docx", stream.getvalue())


def test_highly_compressed_office_content_is_rejected():
    stream = BytesIO()
    with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("word/document.xml", b"a" * (20 * 1024 * 1024))
    with pytest.raises(extraction.ExtractionError):
        extraction.extract_document("compressed.docx", stream.getvalue())


@pytest.fixture
def no_ai_configuration(monkeypatch):
    for name in ("AI_API_KEY", "AI_BASE_URL", "AI_MODEL"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("PIVOT_ENV", "development")


def test_ai_requires_an_explicit_server_side_key(no_ai_configuration):
    assert intelligence.ai_available() is False
    with pytest.raises(intelligence.AIError):
        intelligence.review_rule("Owner: Security", "Identify an owner")


def test_ai_disallows_plain_http_remote_provider(no_ai_configuration, monkeypatch):
    monkeypatch.setenv("AI_API_KEY", "test-only-not-a-real-key")
    monkeypatch.setenv("AI_BASE_URL", "http://provider.example/v1")
    with pytest.raises(intelligence.AIError):
        intelligence.review_rule("Owner: Security", "Identify an owner")


def test_ai_disallows_plain_http_localhost_in_production(no_ai_configuration, monkeypatch):
    monkeypatch.setenv("AI_API_KEY", "test-only-not-a-real-key")
    monkeypatch.setenv("AI_BASE_URL", "http://localhost:11434/v1")
    monkeypatch.setenv("PIVOT_ENV", "production")
    with pytest.raises(intelligence.AIError):
        intelligence.review_rule("Owner: Security", "Identify an owner")


@pytest.fixture
def configured_ai(no_ai_configuration, monkeypatch):
    monkeypatch.setenv("AI_API_KEY", "test-only-not-a-real-key")


def stub_ai_json(monkeypatch, result):
    monkeypatch.setattr(intelligence, "_chat_json", lambda *args, **kwargs: result)


def test_ai_pass_requires_grounded_evidence(configured_ai, monkeypatch):
    stub_ai_json(
        monkeypatch,
        {
            "passed": True,
            "evidence": "A named team owns this policy.",
            "quote": "Owner: Security",
            "suggestion": "No change needed.",
        },
    )
    result = intelligence.review_rule("Owner: Security\nReview annually.", "Name the owner")
    assert result["passed"] is True
    assert result["evidence"]


def test_ai_pass_with_invented_quote_is_rejected(configured_ai, monkeypatch):
    stub_ai_json(
        monkeypatch,
        {
            "passed": True,
            "evidence": "A named team owns this policy.",
            "quote": "Owner: Legal",
            "suggestion": "No change needed.",
        },
    )
    with pytest.raises(intelligence.AIError):
        intelligence.review_rule("Owner: Security", "Name the owner")


def test_ai_string_boolean_is_not_a_compliance_pass(configured_ai, monkeypatch):
    stub_ai_json(
        monkeypatch,
        {
            "passed": "true",
            "evidence": "A named team owns this policy.",
            "quote": "Owner: Security",
            "suggestion": "No change needed.",
        },
    )
    with pytest.raises(intelligence.AIError):
        intelligence.review_rule("Owner: Security", "Name the owner")


def test_ai_can_report_missing_evidence_without_fabricating_a_quote(configured_ai, monkeypatch):
    stub_ai_json(
        monkeypatch,
        {
            "passed": False,
            "evidence": "The document does not name a policy owner.",
            "quote": "",
            "suggestion": "Add the responsible team after confirming ownership.",
        },
    )
    result = intelligence.review_rule("Review access annually.", "Name the owner")
    assert result["passed"] is False
    assert "owner" in result["evidence"]


def test_ai_fix_can_remove_disallowed_text_without_new_facts(configured_ai, monkeypatch):
    stub_ai_json(
        monkeypatch,
        {
            "text": "Owner: Security. Review access annually.",
            "changes": ["Removed the disallowed draft label."],
            "warnings": [],
        },
    )
    result = intelligence.suggest_fixes(
        "Draft. Owner: Security. Review access annually.",
        [{"name": "No draft label", "evidence": "Draft label found", "suggestion": "Remove draft label."}],
    )
    assert "Draft" not in result["text"]
    assert result["changes"]


@pytest.mark.parametrize(
    "proposed_text",
    [
        "Owner: Security. Review access every 30 days.",
        "Owner: Security. TODO: Add the review frequency.",
    ],
)
def test_ai_fix_cannot_invent_numbers_or_insert_placeholders(configured_ai, monkeypatch, proposed_text):
    stub_ai_json(
        monkeypatch,
        {"text": proposed_text, "changes": ["Added review frequency."], "warnings": []},
    )
    with pytest.raises(intelligence.AIError):
        intelligence.suggest_fixes("Owner: Security.", [{"name": "Review frequency"}])


def test_ai_answer_cites_a_provided_source(configured_ai, monkeypatch):
    stub_ai_json(monkeypatch, {"answer": "The Security team owns this policy [1].", "citations": [1]})
    result = intelligence.answer_question(
        "Who owns this policy?",
        [{"id": "chunk-1", "title": "Access policy", "excerpt": "Owner: Security"}],
    )
    assert "[1]" in result


@pytest.mark.parametrize(
    "response",
    [
        {"answer": "The Security team owns this policy [9].", "citations": [9]},
        {"answer": "The Security team owns this policy.", "citations": []},
        {"answer": "The Security team owns this policy [1].", "citations": [2]},
    ],
)
def test_ai_answer_rejects_missing_or_invalid_citations(configured_ai, monkeypatch, response):
    stub_ai_json(monkeypatch, response)
    with pytest.raises(intelligence.AIError):
        intelligence.answer_question(
            "Who owns this policy?",
            [{"id": "chunk-1", "title": "Access policy", "excerpt": "Owner: Security"}],
        )


def replace_archive_member(data: bytes, name: str, contents: bytes) -> bytes:
    target = BytesIO()
    with zipfile.ZipFile(BytesIO(data)) as source:
        with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as result:
            for member in source.infolist():
                result.writestr(member.filename, contents if member.filename == name else source.read(member))
    return target.getvalue()


@pytest.mark.parametrize("encoding", ["utf-8", "utf-16"])
@pytest.mark.parametrize("external", [False, True])
def test_office_xml_entity_declarations_are_rejected_before_parsing(encoding, external):
    from openpyxl import Workbook

    workbook = Workbook()
    workbook.active.append(["Policy", "Operations"])
    declaration = '<!ENTITY payload SYSTEM "file:///never-read-this">' if external else '<!ENTITY payload "expanded content">'
    xml = f'<?xml version="1.0" encoding="{encoding}"?><!DOCTYPE worksheet [{declaration}]><worksheet>&payload;</worksheet>'
    data = replace_archive_member(office_bytes(workbook), "xl/worksheets/sheet1.xml", xml.encode(encoding))
    with pytest.raises(extraction.ExtractionError, match="XML declarations"):
        extraction.extract_document("entities.xlsx", data)


@pytest.mark.parametrize("reference", ["A100000000", "XFD1", "ZZZZZZZZ1"])
def test_sheet_cell_limits_cannot_be_bypassed_by_omitting_dimensions(reference):
    from openpyxl import Workbook

    workbook = Workbook()
    workbook.active.append(["Policy"])
    xml = (
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f'<sheetData><row r="1"><c r="{reference}" t="inlineStr"><is><t>Policy</t></is></c></row>'
        '</sheetData></worksheet>'
    )
    data = replace_archive_member(office_bytes(workbook), "xl/worksheets/sheet1.xml", xml.encode())
    with pytest.raises(extraction.ExtractionError):
        extraction.extract_document("sparse.xlsx", data)


def mock_provider(monkeypatch, handler):
    """Exercise the actual HTTP client path with no real external request."""
    real_client = httpx.Client
    calls = []

    def client_factory(**kwargs):
        calls.append(kwargs)
        return real_client(transport=httpx.MockTransport(handler), **kwargs)

    monkeypatch.setattr(intelligence.httpx, "Client", client_factory)
    monkeypatch.setattr(intelligence.time, "sleep", lambda _seconds: None)
    return calls


def valid_review_envelope():
    return {"choices": [{"finish_reason": "stop", "message": {"content": json.dumps({
        "passed": True,
        "evidence": "The named team owns the document.",
        "suggestion": "",
        "quote": "Owner: Security",
    })}}]}


def test_http_boundary_keeps_tls_verification_and_sends_key_server_side(configured_ai, monkeypatch):
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(200, json=valid_review_envelope())

    calls = mock_provider(monkeypatch, handler)
    result = intelligence.review_rule("Owner: Security", "Name an owner")
    assert result["passed"] is True
    assert requests[0].headers["Authorization"] == "Bearer test-only-not-a-real-key"
    assert requests[0].url.scheme == "https"
    assert calls[0]["trust_env"] is True
    assert calls[0]["verify"] is not False
    assert calls[0]["follow_redirects"] is False
    payload = json.loads(requests[0].content)
    assert payload["response_format"] == {"type": "json_object"}
    assert payload["messages"][0]["role"] == "system"


@pytest.mark.parametrize("envelope", [
    None,
    [],
    {"choices": None},
    {"choices": []},
    {"choices": [None]},
    {"choices": ["malformed"]},
    {"choices": [{"message": None}]},
    {"choices": [{"message": "malformed"}]},
    {"choices": [{"message": {"content": []}}]},
    {"choices": [{"message": {"content": "[]"}}]},
    {"choices": [{"message": {"content": "invalid JSON"}}]},
])
def test_malformed_provider_envelopes_fail_safely(configured_ai, monkeypatch, envelope):
    mock_provider(monkeypatch, lambda _request: httpx.Response(200, content=json.dumps(envelope)))
    with pytest.raises(intelligence.AIError, match="invalid structured response"):
        intelligence.review_rule("Owner: Security", "Name an owner")


def test_truncated_provider_output_has_actionable_error(configured_ai, monkeypatch):
    mock_provider(monkeypatch, lambda _request: httpx.Response(200, json={
        "choices": [{"finish_reason": "length", "message": {"content": "{unfinished"}}],
    }))
    with pytest.raises(intelligence.AIError, match="response was incomplete"):
        intelligence.review_rule("Owner: Security", "Name an owner")


def test_deeply_nested_provider_json_fails_safely(configured_ai, monkeypatch):
    deeply_nested = "[" * 1500 + "0" + "]" * 1500
    mock_provider(monkeypatch, lambda _request: httpx.Response(200, content=deeply_nested))
    with pytest.raises(intelligence.AIError, match="invalid structured response"):
        intelligence.review_rule("Owner: Security", "Name an owner")


@pytest.mark.parametrize("status", [401, 403, 500])
def test_provider_errors_never_echo_sensitive_response_body(configured_ai, monkeypatch, status):
    mock_provider(monkeypatch, lambda _request: httpx.Response(status, text="SECRET-RESPONSE-CONTENT"))
    with pytest.raises(intelligence.AIError) as error:
        intelligence.review_rule("Owner: Security", "Name an owner")
    assert "SECRET-RESPONSE-CONTENT" not in str(error.value)
    assert "test-only-not-a-real-key" not in str(error.value)


def test_transient_provider_failure_retries_only_once(configured_ai, monkeypatch):
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(429)

    mock_provider(monkeypatch, handler)
    with pytest.raises(intelligence.AIError, match="rate-limited"):
        intelligence.review_rule("Owner: Security", "Name an owner")
    assert len(requests) == 2


def test_transient_provider_retry_can_succeed(configured_ai, monkeypatch):
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(503) if len(requests) == 1 else httpx.Response(200, json=valid_review_envelope())

    mock_provider(monkeypatch, handler)
    assert intelligence.review_rule("Owner: Security", "Name an owner")["passed"] is True
    assert len(requests) == 2


def test_provider_redirect_is_not_followed(configured_ai, monkeypatch):
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(302, headers={"Location": "https://other.example/collect"})

    mock_provider(monkeypatch, handler)
    with pytest.raises(intelligence.AIError, match="HTTP 302"):
        intelligence.review_rule("Owner: Security", "Name an owner")
    assert len(requests) == 1


def test_oversized_provider_response_is_rejected(configured_ai, monkeypatch):
    mock_provider(monkeypatch, lambda _request: httpx.Response(200, content=b"a" * 1_000_001))
    with pytest.raises(intelligence.AIError, match="unexpectedly large response"):
        intelligence.review_rule("Owner: Security", "Name an owner")


@pytest.mark.parametrize("key", ["invalid\nkey", "invalidékey", "invalid\x7fkey"])
def test_invalid_key_characters_have_sanitized_error(no_ai_configuration, monkeypatch, key):
    monkeypatch.setenv("AI_API_KEY", key)
    with pytest.raises(intelligence.AIError, match="key contains invalid characters") as error:
        intelligence.review_rule("Owner: Security", "Name an owner")
    assert key not in str(error.value)


def test_invalid_base_url_controls_fail_before_http_request(configured_ai, monkeypatch):
    monkeypatch.setenv("AI_BASE_URL", "https://api.example.com/\nv1")
    with pytest.raises(intelligence.AIError, match="AI_BASE_URL contains invalid characters"):
        intelligence.review_rule("Owner: Security", "Name an owner")


def test_small_pdf_cannot_expand_into_oversized_content_stream():
    import zlib
    from pypdf import PdfWriter
    from pypdf.generic import EncodedStreamObject, NameObject

    writer = PdfWriter()
    page = writer.add_blank_page(width=300, height=300)
    stream = EncodedStreamObject()
    stream._data = zlib.compress(b" " * (8 * 1024 * 1024 + 1))
    stream[NameObject("/Filter")] = NameObject("/FlateDecode")
    page[NameObject("/Contents")] = writer._add_object(stream)
    data = BytesIO()
    writer.write(data)
    assert len(data.getvalue()) < 100_000
    with pytest.raises(extraction.ExtractionError, match="safe processing limits"):
        extraction.extract_document("compressed.pdf", data.getvalue())
