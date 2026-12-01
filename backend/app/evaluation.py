"""Explainable, weighted document checks. Scores do not imply factual truth."""
from __future__ import annotations

import re
import regex

from . import intelligence
from .database import new_id, now


def word_count(text: str) -> int:
    return len(re.findall(r"\b[\w'-]+\b", text, flags=re.UNICODE))


def _meaningful(text: str) -> str:
    # Do not count suggested fill-in templates as completed requirements.
    text = re.sub(r"\[(?:add|insert|enter|provide|replace|your|todo|tbd|confirm)[^\]]*\]", "", text, flags=re.I)
    text = re.sub(r"\b(?:TODO|TBD|PLACEHOLDER)\b", "", text, flags=re.I)
    return text


def _excerpt(text: str, start: int, end: int) -> str:
    return text[max(0, start - 50): min(len(text), end + 130)].strip()[:300]


def _section(text: str, name: str, section_names: set[str]) -> tuple[bool, str | None]:
    lines = text.splitlines()
    wanted = name.strip().strip("# :").casefold()
    first_heading = None
    for i, line in enumerate(lines):
        heading = re.sub(r"^\s*#{1,6}\s*", "", line).strip().strip(":").strip()
        if heading.casefold() != wanted:
            continue
        first_heading = first_heading or line.strip()
        body = []
        for following in lines[i + 1:]:
            if re.match(r"^\s*#{1,6}\s+", following):
                break
            if following.strip().strip(":").casefold() in section_names:
                break
            # Plain text headings ending in ':' delimit sections too.
            if following.strip().endswith(":") and word_count(following) <= 8:
                break
            body.append(following)
        meaningful_body = _meaningful("\n".join(body)).strip()
        if word_count(meaningful_body) >= 3:
            return True, (line.strip() + "\n" + meaningful_body)[:300]
        # A table of contents or repeated heading may precede the populated
        # section. Keep looking instead of rejecting the first occurrence.
    return False, first_heading


def evaluate_document(doc: dict, policy: dict) -> dict:
    text = doc["text"]
    meaningful = _meaningful(text)
    section_names = {rule["value"].strip().strip("# :").casefold() for rule in policy["rules"] if rule["kind"] == "required_section"}
    # Text extracted from PDFs and plain files often has no Markdown markers.
    # These standard headings and configured headings must still delimit bodies.
    section_names.update({"purpose", "scope", "owner", "procedure", "review", "abstract", "introduction", "methodology", "methods", "results", "discussion", "conclusion", "conclusions", "references", "summary", "executive summary", "findings", "recommendations", "background", "appendix"})
    findings = []
    used_ai = False
    ai_rules = [rule for rule in policy["rules"] if rule["enabled"] and rule["kind"] == "ai_review"]
    ai_reviews = {}
    ai_configured = intelligence.ai_available()
    if ai_rules and ai_configured:
        try:
            reference = policy.get("source_document")
            ai_reviews = intelligence.review_rules(text, ai_rules, reference["text"] if reference else None)
        except intelligence.AIError as error:
            ai_reviews = {rule["id"]: {"error": str(error)} for rule in ai_rules}
    for rule in policy["rules"]:
        if not rule["enabled"]:
            continue
        result = {"rule_id": rule["id"], "name": rule["name"], "kind": rule["kind"], "weight": rule["weight"], "critical": rule["critical"], "status": "fail", "evidence": "", "suggestion": "", "matched_excerpt": None}
        kind, value = rule["kind"], rule["value"]
        if kind in {"required_text", "forbidden_text"}:
            haystack = text if kind == "forbidden_text" else meaningful
            match = re.search(re.escape(value), haystack, flags=re.I)
            found = bool(match)
            if found and kind == "required_text" and value.endswith(":"):
                remainder = haystack[match.end():].split("\n", 1)[0].strip()
                found = word_count(remainder) > 0
            passed = found if kind == "required_text" else not found
            result["status"] = "pass" if passed else "fail"
            if kind == "required_text":
                result["evidence"] = f'Found the required text “{value}”.' if passed else f'The document is missing “{value}” or its value is unfinished.'
                result["suggestion"] = "No changes needed." if passed else f'Add “{value}” with confirmed information. Do not invent missing facts.'
            else:
                count = len(re.findall(re.escape(value), text, flags=re.I))
                result["evidence"] = f'No instances of “{value}” found.' if passed else f'Found {count} instance(s) of the prohibited text “{value}”.'
                result["suggestion"] = "No changes needed." if passed else f'Remove or replace “{value}” with verified, appropriate wording.'
            if match:
                result["matched_excerpt"] = _excerpt(haystack, match.start(), match.end())
        elif kind == "required_section":
            passed, excerpt = _section(meaningful, value, section_names)
            result["status"] = "pass" if passed else "fail"
            result["matched_excerpt"] = excerpt
            result["evidence"] = f'The “{value}” section contains supporting content.' if passed else f'A populated “{value}” heading is missing. A heading alone or a placeholder is not enough.'
            result["suggestion"] = "No changes needed." if passed else f'Add a heading “{value}” and at least one substantive sentence using confirmed information.'
        elif kind == "min_words":
            count = word_count(meaningful)
            minimum = int(value)
            passed = count >= minimum
            result["status"] = "pass" if passed else "fail"
            result["evidence"] = f"{count:,} substantive words; at least {minimum:,} required."
            result["suggestion"] = "No changes needed." if passed else f"Add at least {minimum-count:,} useful words: context, verified examples, responsibilities, or actionable detail."
        elif kind == "pattern":
            try:
                match = regex.search(value, meaningful, flags=regex.I | regex.M, timeout=0.05)
                result["status"] = "pass" if match else "fail"
                result["evidence"] = "The required pattern was found." if match else "The required pattern was not found."
                result["suggestion"] = "No changes needed." if match else "Add accurate content matching this rule's required format."
                if match:
                    result["matched_excerpt"] = _excerpt(meaningful, match.start(), match.end())
            except TimeoutError:
                result["status"] = "unverified"
                result["evidence"] = "This pattern exceeded the safe execution time and was not verified."
                result["suggestion"] = "Ask a manager to simplify the regular expression, then evaluate again."
        elif kind == "ai_review":
            if not ai_configured:
                result["status"] = "unverified"
                result["evidence"] = "This check has not been assessed because AI is not connected."
                result["suggestion"] = "Open Settings for AI setup instructions, connect your provider, then run the review again."
            else:
                review = ai_reviews.get(rule["id"], {"error": "The AI did not return a decision for this check. Retry the review."})
                if "error" not in review:
                    used_ai = True
                    result["status"] = "pass" if review["passed"] else "fail"
                    result["evidence"] = review["evidence"]
                    result["suggestion"] = review["suggestion"]
                    result["matched_excerpt"] = review.get("quote") or None
                else:
                    result["status"] = "unverified"
                    result["evidence"] = review["error"]
                    result["suggestion"] = "Use Check AI connection in Settings, resolve the reported issue, then run the review again."
        findings.append(result)
    total = sum(f["weight"] for f in findings)
    earned = sum(f["weight"] for f in findings if f["status"] == "pass")
    exact_score = earned / total * 100 if total else 0
    # Integer arithmetic makes a score exactly at the threshold pass even when
    # a binary float such as 29 / 100 * 100 rounds just below that threshold.
    passed = bool(findings) and earned * 100 >= policy["threshold"] * total and not any(f["status"] == "unverified" or (f["critical"] and f["status"] != "pass") for f in findings)
    counts = {"passed": sum(f["status"] == "pass" for f in findings), "failed": sum(f["status"] == "fail" for f in findings), "unverified": sum(f["status"] == "unverified" for f in findings)}
    incomplete = counts["unverified"] > 0
    if incomplete:
        summary = f"Review incomplete: {counts['unverified']} of {len(findings)} checks need verification. {counts['passed']} passed; {counts['failed']} have confirmed gaps. A compliance score is available only after every check is assessed."
    else:
        summary = f"{counts['passed']} of {len(findings)} checks passed. " + ("This document meets the current ingestion requirements." if passed else "Resolve the remaining gaps before adding this document to the knowledge base.")
    return {"id": new_id(), "document_revision": doc["revision"], "policy_revision": policy["revision"], "score": None if incomplete else round(exact_score, 2), "status": "incomplete" if incomplete else "complete", "counts": counts, "threshold": policy["threshold"], "passed": passed, "summary": summary, "results": findings, "evaluated_at": now(), "engine": "ai-assisted" if used_ai else "rules"}


def is_eligible(doc: dict, policy: dict) -> bool:
    """Independently recompute the gate instead of trusting a frontend score."""
    evaluation = doc.get("evaluation")
    if not evaluation or evaluation["document_revision"] != doc["revision"] or evaluation["policy_revision"] != policy["revision"]:
        return False
    active = {rule["id"]: rule for rule in policy["rules"] if rule["enabled"]}
    findings = {f["rule_id"]: f for f in evaluation["results"]}
    if not active or findings.keys() != active.keys():
        return False
    earned = 0
    for rule_id, rule in active.items():
        finding = findings[rule_id]
        if finding["status"] == "unverified" or (rule["critical"] and finding["status"] != "pass"):
            return False
        if finding["status"] == "pass":
            earned += rule["weight"]
    return earned * 100 >= policy["threshold"] * sum(rule["weight"] for rule in active.values())


def local_suggestions(doc: dict, policy: dict) -> dict:
    text = doc["text"]
    changes, warnings = [], []
    findings = {f["rule_id"]: f for f in (doc.get("evaluation") or {}).get("results", [])}
    for rule in policy["rules"]:
        finding = findings.get(rule["id"])
        if not finding or finding["status"] == "pass":
            continue
        if rule["kind"] == "forbidden_text":
            updated, count = re.subn(re.escape(rule["value"]), "", text, flags=re.I)
            if count:
                text = updated
                changes.append(f'Removed {count} instance(s) of prohibited text “{rule["value"]}”.')
                warnings.append(f'Review the surrounding sentences after removing “{rule["value"]}”; supply any missing factual information yourself.')
        else:
            warnings.append(f'{rule["name"]}: {finding["suggestion"]}')
    if not changes:
        warnings.insert(0, "These gaps require factual input or an AI provider. No content was invented or changed.")
    return {"text": text, "changes": changes, "engine": "rules", "warnings": warnings}


def chunk_text(text: str, words_per_chunk: int = 220, overlap: int = 35) -> list[str]:
    # Word overlap keeps answers that straddle a boundary retrievable.
    words = text.split()
    chunks = []
    step = words_per_chunk - overlap
    for offset in range(0, len(words), step):
        chunks.append(" ".join(words[offset:offset + words_per_chunk]))
        if offset + words_per_chunk >= len(words):
            break
    return chunks
