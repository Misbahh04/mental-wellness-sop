"""Deterministic Validator: parse, schema, required fields, placeholders, claim-evidence links, truncation.

No LLM is involved: the same draft always produces the same issues.
"""
from __future__ import annotations

import json
import re

from pydantic import ValidationError

from ..models import ChapterDraft, ChapterSpec, Issue, RetrievedChunk, Severity, SourceRecord
from ..util import norm_text

PLACEHOLDER_RE = re.compile(
    r"^\s*$|\bTBD\b|\bTBC\b|\bTODO\b|\bFIXME\b|\bXXX+\b|\bN/?A\b|to be (decided|determined|confirmed|added)|"
    r"\[(insert|add|placeholder|name|number|tbd)[^\]]*\]|<[^<>]{1,40}>|\{\{.*?\}\}|lorem ipsum|\bplaceholder\b|see memo",
    re.I,
)
STRICT_CLAIMS = {"legal", "regulatory", "clinical"}
NUM_RE = re.compile(r"\d+")


def is_placeholder(value: str) -> bool:
    return bool(PLACEHOLDER_RE.search(value or ""))


def _compact(s: str) -> str:
    return norm_text(s).replace(" ", "")


def parse(text: str, finish_reason: str) -> tuple[dict | None, list[Issue]]:
    issues: list[Issue] = []
    if finish_reason == "length":
        issues.append(Issue(code="TRUNCATED", severity=Severity.HARD, message="model stopped at the output cap (finish_reason=length)"))
    raw = text.strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw)
    try:
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError("top level is not an object")
        return data, issues
    except (json.JSONDecodeError, ValueError) as e:
        code = "TRUNCATED" if (finish_reason == "length" or not raw.rstrip().endswith("}")) else "JSON_MALFORMED"
        if not any(i.code == code for i in issues):
            issues.append(Issue(code=code, severity=Severity.HARD, message=f"cannot parse JSON: {e}"))
        return None, issues


def trusted_numbers(evidence: list[RetrievedChunk], registry: dict[str, SourceRecord], trusted_text: str = "") -> set[str]:
    """Numbers a field may use: from evidence text and locators, the cited sources' verified identity
    (title, date, key provision anchors), and accepted dependency chapters (trusted_text)."""
    parts = [trusted_text]
    for c in evidence:
        parts += [c.text, c.locator]
        src = registry.get(c.source_id)
        if src:
            parts += [src.title, src.date] + [str(k.get("anchor", "")) for k in src.key_provisions]
    return {n.lstrip("0") or "0" for n in NUM_RE.findall(" ".join(parts))}


def validate(data: dict | None, spec: ChapterSpec, evidence: list[RetrievedChunk],
             registry: dict[str, SourceRecord], canonical_order: list[str],
             trusted_text: str = "") -> tuple[ChapterDraft | None, list[Issue]]:
    if data is None:
        return None, []
    try:
        draft = ChapterDraft.model_validate(data)
    except ValidationError as e:
        errs = "; ".join(f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors()[:8])
        return None, [Issue(code="SCHEMA", severity=Severity.HARD, message=errs)]

    issues: list[Issue] = []
    H, S = Severity.HARD, Severity.SOFT
    if draft.chapter_id != spec.id:
        issues.append(Issue(code="WRONG_CHAPTER", severity=H, message=f"chapter_id {draft.chapter_id} != {spec.id}", path="chapter_id"))

    for key in spec.required_fields:
        val = draft.operational_fields.get(key)
        if val is None:
            issues.append(Issue(code="FIELD_MISSING", severity=H, message=f"required field {key} missing", path=f"operational_fields.{key}"))
        elif is_placeholder(val):
            issues.append(Issue(code="PLACEHOLDER", severity=H, message=f"required field {key} holds a placeholder: {val!r}", path=f"operational_fields.{key}"))

    # Operational fields carry the concrete numbers staff act on (minutes, phone numbers, hours).
    # Every number in a field must occur in the evidence the writer was given: no invented values.
    evidence_numbers = trusted_numbers(evidence, registry, trusted_text)
    for key, val in draft.operational_fields.items():
        missing = sorted({n.lstrip("0") or "0" for n in NUM_RE.findall(val)} - evidence_numbers)
        if missing:
            issues.append(Issue(code="FIELD_UNSUPPORTED", severity=H, path=f"operational_fields.{key}",
                                message=f"{key}={val!r}: number(s) {', '.join(missing)} not found in the evidence, cited source identity or accepted dependencies"))

    by_id = {c.chunk_id: c for c in evidence}
    claim_ids = {c.claim_id for c in draft.claims}
    if len(draft.claims) < spec.min_claims:
        issues.append(Issue(code="FEW_CLAIMS", severity=S, message=f"{len(draft.claims)} claims < min {spec.min_claims}", path="claims"))
    for i, cl in enumerate(draft.claims):
        p = f"claims[{i}]"
        if not cl.evidence:
            issues.append(Issue(code="UNSUPPORTED_CLAIM", severity=H, message=f"{cl.claim_id} ({cl.claim_type}) has no evidence", path=p))
            continue
        for j, ev in enumerate(cl.evidence):
            ep = f"{p}.evidence[{j}]"
            src = registry.get(ev.source_id)
            chunk = by_id.get(ev.chunk_id)
            if src is None:
                issues.append(Issue(code="TAINTED_SOURCE", severity=H, message=f"unknown source {ev.source_id}", path=ep))
                continue
            if src.status != "current" or src.verification == "test_fixture":
                issues.append(Issue(code="TAINTED_SOURCE", severity=H, message=f"{ev.source_id} is {src.status}/{src.verification}", path=ep))
            if chunk is None:
                issues.append(Issue(code="EVIDENCE_NOT_RETRIEVED", severity=H, message=f"{ev.chunk_id} was not in the evidence given to the writer", path=ep))
                continue
            if chunk.source_id != ev.source_id:
                issues.append(Issue(code="SOURCE_MISMATCH", severity=H, message=f"{ev.chunk_id} belongs to {chunk.source_id}", path=ep))
            if _compact(ev.quote) not in _compact(chunk.text):
                issues.append(Issue(code="QUOTE_NOT_FOUND", severity=H, message=f"quote not found verbatim in {ev.chunk_id}", path=ep))
            if cl.claim_type in STRICT_CLAIMS and src.authority_tier >= 4:
                issues.append(Issue(code="WEAK_AUTHORITY", severity=S, message=f"{cl.claim_type} claim rests on tier-4 source {src.id}", path=ep))

    for i, sec in enumerate(draft.sections):
        for cid in sec.claim_ids:
            if cid not in claim_ids:
                issues.append(Issue(code="DANGLING_CLAIM_REF", severity=S, message=f"section cites unknown {cid}", path=f"sections[{i}]"))
        if is_placeholder(sec.body):
            issues.append(Issue(code="PLACEHOLDER_TEXT", severity=S, message="section body contains placeholder text", path=f"sections[{i}].body"))
    for i, st in enumerate(draft.procedure_steps):
        if not st.owner_role.strip() or not st.time_limit.strip():
            issues.append(Issue(code="STEP_UNOWNED", severity=S, message=f"step {st.step} lacks owner or time limit", path=f"procedure_steps[{i}]"))
        if st.action_code and st.action_code not in canonical_order:
            issues.append(Issue(code="UNKNOWN_ACTION_CODE", severity=H, message=f"{st.action_code} is not canonical", path=f"procedure_steps[{i}]"))
    for code in draft.escalation_order:
        if code not in canonical_order:
            issues.append(Issue(code="UNKNOWN_ACTION_CODE", severity=H, message=f"{code} is not canonical", path="escalation_order"))
    return draft, issues


def hard(issues: list[Issue]) -> list[Issue]:
    return [i for i in issues if i.severity == Severity.HARD]
