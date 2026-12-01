"""Uploaded standards retain all requirements and cannot supply their own proof."""
import pytest

from backend.app import evaluation, intelligence
from backend.app.rulebook import RulebookError, compile_rulebook


EXAMPLE = '''# Team document standard
Pass threshold: 85%
- Must include a section named "Purpose".
- Must include a section named "Scope".
- Must include the phrase "Owner:".
- Must include a section named "Procedure".
- Must contain at least 120 words.
- Must not contain the phrase "TBD".
'''


def test_example_standard_compiles_without_ai_and_preserves_source():
    compiled = compile_rulebook(EXAMPLE, "team-standard.md", 90)
    assert compiled["name"] == "Team document standard"
    assert compiled["threshold"] == 85
    assert [r["kind"] for r in compiled["rules"]] == ["required_section", "required_section", "required_text", "required_section", "min_words", "forbidden_text"]
    assert not compiled["requires_ai"]
    assert compiled["source_document"]["text"] == EXAMPLE.strip()
    assert compiled["source_document"]["filename"] == "team-standard.md"
    assert compiled["source_document"]["file_type"] == "md"


def test_smart_quotes_numbering_and_critical_prefix():
    result = compile_rulebook('Rules\n1. Critical: The document must include a heading named “Purpose”.\n2. Never include the phrase ‘TBD’.', None, 80)
    first, second = result["rules"]
    assert first["kind"] == "required_section" and first["critical"]
    assert second["kind"] == "forbidden_text" and second["value"] == "TBD"
    assert result["threshold"] == 80
    assert "current 80%" in result["warnings"][0]


@pytest.mark.parametrize("statement", [
    'Must include a section named "Purpose" unless the document is a memo.',
    'Must not include a section named "Purpose".',
    'Must include the phrase "Owner:" and provide an approval date.',
    'Must contain at least 120 words if addressed to a client.',
    'Do not use fewer than 120 words.',
    'The report must cite accurate sources and justify every recommendation.',
    '# Never disclose client names',
])
def test_conditions_negations_compound_and_heading_requirements_are_not_weakened(statement):
    compiled = compile_rulebook(statement, None, 85)
    assert compiled["requires_ai"]
    assert len(compiled["rules"]) == 1
    assert compiled["rules"][0]["kind"] == "ai_review"
    assert statement.lstrip("# ") == compiled["rules"][0]["value"]
    assert compiled["source_document"]["text"] == statement


def test_context_qualifying_a_literal_rule_requires_semantic_interpretation():
    text = 'The following rule applies only to external reports.\nMust include a section named "References".'
    compiled = compile_rulebook(text, "standard.txt", 85)
    assert all(r["kind"] == "ai_review" for r in compiled["rules"])
    assert len(compiled["rules"]) == 2
    assert compiled["rules"][1]["value"] == 'Must include a section named "References".'
    assert compiled["source_document"]["text"] == text


def test_very_long_literal_is_not_truncated_when_other_context_requires_ai():
    phrase = "a" * 1400
    text = f'Must include the phrase "{phrase}".\nThis requirement applies only to public documents.'
    compiled = compile_rulebook(text, None, 85)
    assert compiled["rules"][0]["value"] == f'Must include the phrase "{phrase}".'
    assert len(compiled["rules"][0]["value"]) > 1000


@pytest.mark.parametrize("threshold", ["0%", "101%", "85.5%", "-1%", "85% or 90%", "85% unless exempt"])
def test_invalid_or_conditional_threshold_metadata_is_rejected(threshold):
    with pytest.raises(RulebookError):
        compile_rulebook(f'Pass threshold: {threshold}\nMust include "Approved".', None, 85)


def test_conflicting_thresholds_are_rejected_without_selecting_one():
    with pytest.raises(RulebookError, match="conflicting"):
        compile_rulebook('Pass threshold: 80%\nPassing score: 90%\nMust include "Approved".', None, 85)


def test_same_repeated_threshold_and_requirement_do_not_double_weight():
    compiled = compile_rulebook('Pass threshold: 90%\nPass threshold: 90%\nMust include "Approved".\nMust include "Approved".', None, 85)
    assert compiled["threshold"] == 90
    assert len(compiled["rules"]) == 1


@pytest.mark.parametrize("text", ["", " \n\t", "\x00", "# Rulebook", "Pass threshold: 90%", "Critical:"])
def test_documents_without_requirements_are_rejected(text):
    with pytest.raises(RulebookError):
        compile_rulebook(text, None, 85)


def test_fifty_exact_requirements_do_not_need_ai():
    text = "\n".join(f'Must include "Token{i}".' for i in range(50))
    compiled = compile_rulebook(text, None, 85)
    assert len(compiled["rules"]) == 50
    assert not compiled["requires_ai"]


def test_longer_document_adds_mandatory_full_source_coverage():
    text = "\n".join(f'Must include "Token{i}".' for i in range(60))
    compiled = compile_rulebook(text, None, 85)
    assert len(compiled["rules"]) == 50
    assert compiled["rules"][-1]["kind"] == "ai_review"
    assert compiled["rules"][-1]["critical"]
    assert compiled["source_document"]["text"] == text
    assert "Token59" in compiled["source_document"]["text"]


def test_oversized_clause_uses_complete_source_coverage_instead_of_truncation():
    text = "All applicable policies: " + "document content " * 500
    compiled = compile_rulebook(text, None, 85)
    assert len(compiled["rules"]) == 1
    assert compiled["rules"][0]["critical"]
    assert compiled["source_document"]["text"] == text.strip()


def test_readable_size_bound_and_filename_sanitization():
    with pytest.raises(RulebookError, match="200,000"):
        compile_rulebook("a" * 200001, None, 85)
    compiled = compile_rulebook('Must include "Approved".', "../../standards.pdf", 85)
    assert compiled["source_document"]["filename"] == "standards.pdf"
    assert compiled["name"] == "standards"


def test_unknown_rules_block_ingestion_without_ai(monkeypatch):
    monkeypatch.delenv("AI_API_KEY", raising=False)
    policy = {**compile_rulebook("Recommendations must cite trustworthy evidence.", None, 85), "revision": 2}
    doc = {"text": "Recommendations must cite trustworthy evidence.", "revision": 1}
    result = evaluation.evaluate_document(doc, policy)
    assert result["results"][0]["status"] == "unverified"
    assert result["passed"] is False
    assert not evaluation.is_eligible({**doc, "evaluation": result}, policy)


def test_reference_quote_is_not_candidate_evidence(monkeypatch):
    monkeypatch.setattr(intelligence, "_chat_json", lambda *a, **kw: {"passed": True, "evidence": "Present", "suggestion": "", "quote": "The manager must approve requests."})
    with pytest.raises(intelligence.AIError, match="outside the candidate"):
        intelligence.review_reference_rule("The schedule is complete.", "Approval required", "The manager must approve requests.")


def test_reference_and_candidate_are_separate_inputs_with_verified_candidate_quote(monkeypatch):
    captured = {}
    def response(system, payload):
        captured.update(payload)
        return {"passed": True, "evidence": "Candidate names an approver.", "suggestion": "", "quote": "Approval is recorded by the operations manager."}
    monkeypatch.setattr(intelligence, "_chat_json", response)
    candidate = "Approval is recorded by the operations manager."
    reference = "Every request must be approved by a manager."
    result = intelligence.review_reference_rule(candidate, "Approval required", reference)
    assert result["passed"]
    assert captured == {"criterion": "Approval required", "reference_rulebook": reference, "candidate_document": candidate}


def test_source_backed_rule_evaluation_dispatches_full_source(monkeypatch):
    policy = {**compile_rulebook("Recommendations must cite trustworthy evidence.", None, 85), "revision": 4}
    calls = []
    monkeypatch.setattr(intelligence, "ai_available", lambda: True)
    def reviewer(text, instruction, reference):
        calls.append((text, instruction, reference))
        return {"passed": False, "evidence": "The recommendation has no reference.", "suggestion": "Add an accurate supporting source.", "quote": ""}
    monkeypatch.setattr(intelligence, "review_reference_rule", reviewer)
    evaluated = evaluation.evaluate_document({"text": "Adopt the proposal.", "revision": 1}, policy)
    assert not evaluated["passed"]
    assert calls[0][2] == policy["source_document"]["text"]


def test_pdf_layout_does_not_become_rules_and_wrapped_requirements_stay_together():
    header = "Pivot Path Healthcare | Sample demonstration document | Fictional content, not for clinical use"
    source = f'''Clinical handbook
{header}
Page 1
Contents
Section 1 – Patient admission and identification
Section 2 – Medication safety and storage

{header}
Page 2
Section 1 – Patient admission and identification
1.1 Admission process
Every patient admitted to a ward must be registered in the Electronic Health Record before
leaving the admission desk. Registration must be completed within 30 minutes of arrival.

{header}
Page 3
Section 2 – Medication safety and storage
Staff must confirm a patient's identity using at least two identifiers before giving any
medicine, taking a blood sample, or performing a procedure.
'''
    compiled = compile_rulebook(source, "clinical-handbook.pdf", 85)
    assert compiled["name"] == "Clinical handbook"
    assert compiled["source_document"]["text"] == source.strip()
    assert compiled["requires_ai"]
    assert len(compiled["rules"]) == 2
    assert compiled["rules"][0]["value"] == (
        "Every patient admitted to a ward must be registered in the Electronic Health Record before "
        "leaving the admission desk. Registration must be completed within 30 minutes of arrival."
    )
    assert compiled["rules"][1]["value"].endswith("medicine, taking a blood sample, or performing a procedure.")
    assert all("Page " not in rule["value"] and header not in rule["value"] for rule in compiled["rules"])


def test_repeated_header_can_interrupt_a_sentence_across_pages():
    source = '''Operations manual
Operations team
Page 1
Requests must include the customer's name and
Operations team
Page 2
the approving manager's signature.
'''
    compiled = compile_rulebook(source, "manual.pdf", 85)
    assert len(compiled["rules"]) == 1
    assert compiled["rules"][0]["value"] == "Requests must include the customer's name and the approving manager's signature."


def test_layout_filter_preserves_real_instructions_in_headings_and_repeated_lines():
    source = '''# Document standard
Contents
Section 1 – Approval .......... 2
Page 1 must be signed by a manager.
## Section 2 must include a review date
Must include "Approved".
Must include "Approved".
'''
    compiled = compile_rulebook(source, None, 85)
    assert [rule["value"] for rule in compiled["rules"]] == [
        "Page 1 must be signed by a manager.",
        "Section 2 must include a review date",
        'Must include "Approved".',
    ]
    assert all(rule["kind"] == "ai_review" for rule in compiled["rules"])


def test_plain_document_title_is_metadata_and_does_not_break_local_example():
    source = EXAMPLE.replace("# Team document standard", "Team document standard")
    compiled = compile_rulebook(source, "standard.docx", 85)
    assert compiled["name"] == "Team document standard"
    assert len(compiled["rules"]) == 6
    assert not compiled["requires_ai"]


def test_unpunctuated_independent_instructions_are_not_combined():
    compiled = compile_rulebook('Must include "Approved"\nMust include "Owner:"', None, 85)
    assert len(compiled["rules"]) == 2
    assert not compiled["requires_ai"]


def test_layout_only_document_is_rejected_without_inventing_requirements():
    with pytest.raises(RulebookError, match="no requirements"):
        compile_rulebook("Clinical handbook\nPage 1\nContents\nSection 1 – Introduction", "handbook.pdf", 85)


@pytest.mark.parametrize("requirement", [
    "Every report complies with the company policy",
    "The handbook needs an approval date",
    "Policy: each request receives a security review",
])
def test_sentence_about_a_policy_is_not_mistaken_for_a_document_title(requirement):
    compiled = compile_rulebook(requirement, None, 85)
    assert compiled["rules"][0]["value"] == requirement


def test_repeated_descriptive_constraint_near_pagination_is_not_discarded():
    source = '''Records policy
Retention period: 90 days.
Page 1
Must include "Approved".
Retention period: 90 days.
Page 2
'''
    compiled = compile_rulebook(source, "policy.pdf", 85)
    assert any("Retention period: 90 days." == rule["value"] for rule in compiled["rules"])
    assert compiled["requires_ai"]


@pytest.mark.parametrize("statement", [
    "## 2.1 Storage temperature: 2–8 degrees Celsius",
    "# Retention period: 90 days",
    "## Section 2 – Reviews within 30 days",
])
def test_numeric_and_declarative_headings_remain_requirements(statement):
    compiled = compile_rulebook(statement, None, 85)
    assert len(compiled["rules"]) == 1
    assert compiled["rules"][0]["value"] == statement.lstrip("# ")
