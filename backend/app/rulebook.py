"""Compile uploaded standards without silently discarding prose or conditions.

Only complete, unambiguous statements use local checks. Everything else remains
a semantic criterion backed by the complete retained source document.
"""
from __future__ import annotations

from pathlib import Path
from collections import Counter
import re

from pydantic import ValidationError

from .database import new_id, now
from .models import MAX_TEXT_CHARS, PolicyInput


class RulebookError(ValueError):
    """The supplied standard cannot safely be prepared for review."""


_BULLET = re.compile(r"^(?:[-*•‣]\s+|\d+[.)]\s+)")
_CRITICAL = re.compile(r"^(?:critical|must[- ]pass|mandatory)\s*:\s*", re.I)
_THRESHOLD_PREFIX = r"(?:pass(?:ing)?(?:\s+(?:score|threshold))?|minimum\s+(?:passing\s+)?score|threshold|required\s+score)"
_THRESHOLD = re.compile(rf"{_THRESHOLD_PREFIX}\s*:\s*(\d{{1,3}})\s*%?\s*\.?", re.I)
_THRESHOLD_START = re.compile(rf"{_THRESHOLD_PREFIX}\s*:", re.I)
_QUOTED = r'''(?:"([^"\r\n]+)"|'([^'\r\n]+)'|“([^”\r\n]+)”|‘([^’\r\n]+)’)'''
_SUBJECT = r"(?:(?:the\s+)?document\s+)?"
_REQUIRED = _SUBJECT + r"(?:must|shall|should)\s+(?:include|contain|have)\s+"
_SECTION = re.compile(_REQUIRED + r"(?:a\s+|the\s+)?(?:section|heading)(?:\s+(?:named|called|titled))?\s+" + _QUOTED + r"\s*[.!]?", re.I)
_PHRASE = re.compile(_REQUIRED + r"(?:(?:the\s+)?(?:phrase|text|words?)\s+)?" + _QUOTED + r"\s*[.!]?", re.I)
_FORBIDDEN = re.compile(_SUBJECT + r"(?:(?:must|shall|should)\s+not|do\s+not|never)\s+(?:include|contain|use)\s+(?:(?:the\s+)?(?:phrase|text|words?)\s+)?" + _QUOTED + r"\s*[.!]?", re.I)
_MINIMUM = re.compile(_SUBJECT + r"(?:must|shall|should)\s+(?:(?:contain|include|have)\s+at\s+least|be\s+at\s+least)\s+(\d+)\s+words(?:\s+long)?\s*[.!]?", re.I)
_NORMATIVE = re.compile(r"\b(?:must|shall|should|include|contain|require|requires|required|never|not|only|minimum|maximum|confidential|prohibit|ensure|always|cannot|may|use|protect|retain|delete|do)\b", re.I)
_GENERIC_HEADINGS = {"rules", "requirements", "document requirements", "document rules", "rulebook", "guidelines", "standard", "standards", "quality standard", "document standard", "document quality standard"}
_PAGE = re.compile(r"^(?:page\s+\d+(?:\s*(?:of|/)\s*\d+)?|[-–—]\s*\d+\s*[-–—])$", re.I)
_CONTENTS = re.compile(r"^(?:table\s+of\s+)?contents\s*:?$", re.I)
_SECTION_TITLE = re.compile(r"^(?:(?:section|chapter|part)\s+\d+(?:\.\d+)*\b|\d+(?:\.\d+)+\s+)", re.I)
_TOC_ENTRY = re.compile(r"^.+(?:\.{2,}|\s{3,})\s*\d+\s*$")
_DIRECTIVE = re.compile(r"\b(?:must|shall|should|required|requires|mandatory|forbidden|prohibited|ensure|never|always|cannot|may\s+not|do\s+not|not\s+permitted)\b", re.I)
_DOCUMENT_TITLE = re.compile(r"\b(?:handbook|manual|policy|policies|rulebook|guidelines|standard|standards|requirements)\b", re.I)
_TITLE_SENTENCE = re.compile(r"\b(?:all|every|each|if|unless|except|is|are|has|have|needs?|appl(?:y|ies)|compl(?:y|ies)|receives?)\b", re.I)
_SECTION_PREFIX = re.compile(r"^(?:(?:section|chapter|part)\s+\d+(?:\.\d+)*\b|\d+(?:\.\d+)+\s+)\s*[-–—:]?\s*", re.I)
_CONSTRAINT_TERMS = re.compile(r"\b(?:retention|deadline|within|at\s+least|no\s+more\s+than|expires?|duration)\b", re.I)
_SAMPLE_DISCLAIMER = re.compile(r"\|\s*sample demonstration document\s*\|\s*fictional content,\s*not for clinical use$", re.I)


def _has_constraint(statement: str) -> bool:
    # A declarative standard can be binding without the word 'must'. Numbers
    # used only to number a section do not themselves make it a requirement.
    body = _SECTION_PREFIX.sub("", statement)
    return bool(_NORMATIVE.search(body) or _DIRECTIVE.search(body) or _CONSTRAINT_TERMS.search(body) or re.search(r"[:\d]", body))


def _plain_title(statement: str) -> bool:
    return bool(
        len(statement.split()) <= 20 and _DOCUMENT_TITLE.search(statement)
        and not _has_constraint(statement) and not _TITLE_SENTENCE.search(statement)
        and not re.search(r"[.!?:]", statement)
    )


def _structural_heading(statement: str, markdown: bool = False) -> bool:
    """Recognize layout, not instructions that happen to appear in a heading."""
    if _NORMATIVE.search(statement) or _CRITICAL.match(statement):
        return False
    if _TOC_ENTRY.fullmatch(statement):
        return True
    return not _has_constraint(statement) and (markdown or bool(_SECTION_TITLE.match(statement)))


def _logical_lines(text: str) -> tuple[list[str], bool]:
    """Remove pagination and join line-wrapped prose without changing the source.

    Dropped running text remains contextual input to the AI. Repeated directives
    are deliberately retained, since repetition is not proof of decoration.
    """
    lines = text.splitlines()
    counts = Counter(_statement(line)[0].casefold() for line in lines if line.strip())
    output: list[str] = []
    pending = ""
    contextual_layout = False

    def flush() -> None:
        nonlocal pending
        if pending:
            output.append(pending)
            pending = ""

    for index, raw in enumerate(lines):
        statement, markdown = _statement(raw)
        if not statement:
            flush()
            continue
        if _PAGE.fullmatch(statement):
            # A page break need not break a sentence split across PDF pages.
            continue
        repeated_running_text = (
            counts[statement.casefold()] > 1
            and not _DIRECTIVE.search(statement)
            and (not _has_constraint(statement) or _SAMPLE_DISCLAIMER.search(statement))
            and not _THRESHOLD_START.match(statement)
            and (
                "|" in statement or _DOCUMENT_TITLE.search(statement)
                or any(_PAGE.fullmatch(_statement(nearby)[0]) for nearby in lines[max(0, index - 2):index + 3])
            )
        )
        if repeated_running_text:
            contextual_layout = True
            continue
        boundary = (
            _CONTENTS.fullmatch(statement)
            or _structural_heading(statement, markdown)
            or _THRESHOLD_START.match(statement)
            or _BULLET.match(raw.strip())
            or _CRITICAL.match(statement)
            or (not output and not pending and _plain_title(statement))
        )
        # A new explicit instruction is a separate criterion even when its
        # author omitted the preceding full stop. Otherwise continuation lines
        # remain one complete paragraph, rather than one check per PDF line.
        new_instruction = bool(re.match(r"^(?:(?:the\s+)?document\s+)?(?:must|shall|should|never|do\s+not)\b", statement, re.I))
        if boundary or new_instruction:
            flush()
        if boundary:
            output.append(raw)
            continue
        pending = f"{pending} {statement}".strip()
        if re.search(r"[.!?:;][\"'”’)]?$", statement):
            flush()
    flush()
    return output, contextual_layout


def _statement(raw: str) -> tuple[str, bool]:
    text = raw.strip()
    heading = bool(re.match(r"^#{1,6}\s+", text))
    text = re.sub(r"^#{1,6}\s+", "", text)
    text = _BULLET.sub("", text).strip()
    if text.startswith("**") and text.endswith("**") and len(text) > 4:
        text = text[2:-2].strip()
    return text, heading


def _rule(kind: str, value: str, name: str, critical: bool, original: str) -> dict:
    return {"id": new_id(), "name": name[:120], "description": original[:1000], "kind": kind,
            "value": value, "weight": 1, "critical": critical, "enabled": True}


def _literal(statement: str, critical: bool, original: str) -> dict | None:
    for expression, kind, name in [
        (_SECTION, "required_section", "Include the {value} section"),
        (_FORBIDDEN, "forbidden_text", "Exclude “{value}”"),
        (_PHRASE, "required_text", "Include “{value}”"),
    ]:
        match = expression.fullmatch(statement)
        if match:
            value = next(part for part in match.groups() if part is not None).strip()
            return _rule(kind, value, name.format(value=value), critical, original)
    match = _MINIMUM.fullmatch(statement)
    if match:
        minimum = int(match.group(1))
        if not 1 <= minimum <= 30_000:
            raise RulebookError("Minimum word requirements must be between 1 and 30,000 words.")
        return _rule("min_words", str(minimum), f"At least {minimum:,} words", critical, original)
    return None


def compile_rulebook(text: str, filename: str | None, current_threshold: int) -> dict:
    """Prepare a standard; activation and its approval gate are handled elsewhere."""
    if not isinstance(text, str) or not text.strip():
        raise RulebookError("The rules document has no readable text. Add the requirements or upload a text-based document.")
    if len(text) > MAX_TEXT_CHARS:
        raise RulebookError("The rules document exceeds the 200,000-character limit. Upload a shorter standard.")
    if type(current_threshold) is not int or not 1 <= current_threshold <= 100:
        raise RulebookError("The current pass threshold is invalid.")
    source_text = text.replace("\x00", "").strip()
    if not source_text:
        raise RulebookError("The rules document has no readable text.")
    safe_filename = re.split(r"[/\\]", filename)[-1][:200] if filename else None
    title = (Path(safe_filename).stem if safe_filename else "Rules document")[:120] or "Rules document"
    statements: list[tuple[str, bool]] = []
    threshold_values: list[int] = []
    first_content = True
    logical_lines, contextual_layout = _logical_lines(source_text)
    for raw in logical_lines:
        statement, heading = _statement(raw)
        if not statement or re.fullmatch(r"[-=_*]{3,}", statement):
            continue
        # Titles are metadata only when they do not themselves express a rule.
        title_like = heading or statement.casefold().rstrip(":") in _GENERIC_HEADINGS or _plain_title(statement)
        if first_content and title_like and not _has_constraint(statement):
            title = statement.rstrip(":")[:120]
            first_content = False
            continue
        first_content = False
        if statement.casefold().rstrip(":") in _GENERIC_HEADINGS:
            continue
        if _CONTENTS.fullmatch(statement) or _structural_heading(statement, heading):
            # Section names and contents entries provide interpretation context,
            # but are not independently passable document requirements.
            contextual_layout = True
            continue
        match = _THRESHOLD.fullmatch(statement)
        if match:
            value = int(match.group(1))
            if not 1 <= value <= 100:
                raise RulebookError("The pass threshold in the rules document must be a whole percentage from 1 to 100.")
            threshold_values.append(value)
            continue
        if _THRESHOLD_START.match(statement):
            raise RulebookError('The pass threshold is ambiguous. Use one clear line such as “Pass threshold: 85%”.')
        # Headings expressing instructions, scope or exceptions remain criteria.
        critical = bool(_CRITICAL.match(statement))
        criterion = _CRITICAL.sub("", statement).strip()
        if not criterion:
            raise RulebookError("A critical requirement has no content. Add its requirement before using this document.")
        statements.append((criterion, critical))
    if len(set(threshold_values)) > 1:
        raise RulebookError("The rules document gives conflicting pass thresholds. Keep a single intended threshold.")
    if not statements:
        raise RulebookError("This document contains a title or threshold but no requirements. Add the rules the uploaded documents must follow.")
    threshold = threshold_values[0] if threshold_values else current_threshold
    warnings: list[str] = []
    if not threshold_values:
        warnings.append(f"No pass threshold was specified; the current {threshold}% threshold is retained. Add “Pass threshold: 90%” to your document to change it.")
    rules: list[dict] = []
    original_criteria: dict[str, str] = {}
    seen: set[tuple[str, bool]] = set()
    unknown = contextual_layout
    coverage_needed = False
    for criterion, critical in statements:
        signature = (criterion.casefold(), critical)
        if signature in seen:
            continue
        seen.add(signature)
        if len(criterion) > 2000:
            coverage_needed = True
            unknown = True
            continue
        parsed = _literal(criterion, critical, criterion)
        if parsed is None:
            unknown = True
            parsed = _rule("ai_review", criterion, criterion, critical, criterion)
        if len(rules) >= 50:
            coverage_needed = True
            continue
        rules.append(parsed)
        original_criteria[parsed["id"]] = criterion
    if unknown:
        # A free-form paragraph can qualify even an otherwise literal statement.
        # Reviewing the whole context avoids turning conditional rules into
        # unconditional ones merely because their bullet matches a local syntax.
        rules = [_rule("ai_review", original_criteria[rule["id"]], rule["name"], rule["critical"], original_criteria[rule["id"]])
                 if rule["kind"] != "ai_review" else rule for rule in rules]
        warnings.append("This document contains free-form requirements or contextual prose. AI will interpret every check against the complete rules document so conditions and exceptions are preserved.")
    if coverage_needed:
        rules = rules[:49]
        rules.append(_rule("ai_review", "Verify every applicable requirement in the complete reference rulebook. This includes all passages beyond the individually listed checks and any long passages. Explain each unresolved requirement in detail; do not pass a partial match.", "Complete rulebook coverage", True, "The entire original rules document is retained and must be checked; no passage was silently omitted."))
        warnings.append("This is a long rulebook. An additional must-pass AI check covers the complete original document, including requirements beyond the individual check limit.")
    requires_ai = any(rule["kind"] == "ai_review" for rule in rules)
    if requires_ai:
        warnings.append("A configured AI provider is required for these checks. Without one, they remain unverified and documents cannot enter the knowledge base.")
    try:
        validated = PolicyInput(name=title, threshold=threshold, rules=rules)
    except ValidationError:
        raise RulebookError("One or more requirements are too long or invalid. Simplify the rules document while preserving its intended requirements.") from None
    timestamp = now()
    source = {"id": new_id(), "title": title, "filename": safe_filename,
              "file_type": Path(safe_filename).suffix.lower().lstrip(".") if safe_filename else "text",
              "text": source_text, "word_count": len(re.findall(r"\b[\w'-]+\b", source_text)), "created_at": timestamp}
    return {**validated.model_dump(), "source_document": source, "warnings": warnings, "requires_ai": requires_ai}
