"""Auditor: deterministic rubric scoring + hard gates + cross-chapter consistency.

Scores never hide failures: a hard gate fails the chapter whatever its score.
"""
from __future__ import annotations

from ..models import ChapterDraft, ChapterSpec, Issue, RetrievedChunk, SourceRecord
from .validator import is_placeholder, validate

ISSUE_TO_GATE = {
    "PLACEHOLDER": "G1_PLACEHOLDER", "FIELD_MISSING": "G1_PLACEHOLDER", "FIELD_UNSUPPORTED": "G2_UNSUPPORTED_CLAIM",
    "UNSUPPORTED_CLAIM": "G2_UNSUPPORTED_CLAIM", "QUOTE_NOT_FOUND": "G2_UNSUPPORTED_CLAIM",
    "EVIDENCE_NOT_RETRIEVED": "G2_UNSUPPORTED_CLAIM", "SOURCE_MISMATCH": "G2_UNSUPPORTED_CLAIM",
    "TRUNCATED": "G4_TRUNCATION", "JSON_MALFORMED": "G4_TRUNCATION", "SCHEMA": "G4_TRUNCATION",
    "TAINTED_SOURCE": "G5_TAINTED_SOURCE",
    "STATIC_MISSING_EVIDENCE": "G6_STATIC_INTEGRITY", "STATIC_STALE": "G6_STATIC_INTEGRITY",
    "UNKNOWN_ACTION_CODE": "G3_SAFETY_SEQUENCE",
}


class AuditCrash(Exception):
    pass


def is_ordered_subsequence(order: list[str], canonical: list[str]) -> bool:
    idx = [canonical.index(c) for c in order if c in canonical]
    return idx == sorted(idx) and len(set(idx)) == len(idx)


def consistency(drafts: dict[str, ChapterDraft], plan_canonical: list[str], authority: str = "CH-01") -> dict[str, list[str]]:
    """Cross-chapter checks. Returns {chapter_id: [conflict messages]}."""
    out: dict[str, list[str]] = {cid: [] for cid in drafts}
    canon = drafts[authority].escalation_order if authority in drafts and drafts[authority].escalation_order else plan_canonical
    if authority in drafts and drafts[authority].escalation_order and drafts[authority].escalation_order != plan_canonical:
        out[authority].append(f"{authority} escalation order {drafts[authority].escalation_order} deviates from the institutional canonical order")
    for cid, d in drafts.items():
        if cid == authority or not d.escalation_order:
            continue
        if not is_ordered_subsequence(d.escalation_order, canon):
            out[cid].append(f"escalation order {d.escalation_order} contradicts {authority} sequencing rule {canon}")
    tm = [(cid, v) for cid, d in drafts.items() for k, v in d.operational_fields.items() if k == "tele_manas_number"]
    for cid, v in tm:
        if "14416" not in v.replace(" ", "").replace("-", ""):
            out[cid].append(f"Tele-MANAS number {v!r} conflicts with CH-06 directory (14416)")
    return out


def score_chapter(spec: ChapterSpec, draft: ChapterDraft | None, residual: list[Issue], conflicts: list[str],
                  rubric: dict, evidence: list[RetrievedChunk] | None = None, registry: dict[str, SourceRecord] | None = None,
                  canonical: list[str] | None = None, trusted_text: str = "") -> dict:
    """Return {score, parameters, gates_failed, passed}. Applies only parameters relevant to the chapter kind."""
    params = {p["id"]: p for p in rubric["parameters"]}
    issues = list(residual)
    if draft is not None and spec.kind == "dynamic" and evidence is not None:
        _, issues = validate(draft.model_dump(), spec, evidence, registry or {}, canonical or [], trusted_text)  # re-check independently
    codes = [i.code for i in issues]
    gates = sorted({ISSUE_TO_GATE[c] for c in codes if c in ISSUE_TO_GATE})
    if conflicts:
        gates = sorted(set(gates) | {"G3_SAFETY_SEQUENCE"})

    pts: dict[str, float | None] = {}
    w = lambda k: params[k]["weight"]  # noqa: E731
    pts["P1_STRUCTURE"] = 0 if draft is None else (w("P1_STRUCTURE") if len(draft.sections) >= 2 and draft.purpose else w("P1_STRUCTURE") / 2)
    if spec.kind == "dynamic" and spec.required_fields:
        unsupported = {i.path.split(".", 1)[1] for i in issues if i.code == "FIELD_UNSUPPORTED"}
        bad = sum(1 for k in spec.required_fields if draft is None or is_placeholder(draft.operational_fields.get(k, "")) or k in unsupported)
        pts["P2_REQUIRED_FIELDS"] = w("P2_REQUIRED_FIELDS") if bad == 0 else (w("P2_REQUIRED_FIELDS") / 2 if bad == 1 and "PLACEHOLDER" not in codes else 0)
    else:
        pts["P2_REQUIRED_FIELDS"] = None  # not applicable
    if draft is not None:
        bad_claims = {i.path.split(".")[0] for i in issues if i.code in ("UNSUPPORTED_CLAIM", "QUOTE_NOT_FOUND", "EVIDENCE_NOT_RETRIEVED", "SOURCE_MISMATCH")}
        cov = 1 - len(bad_claims) / max(1, len(draft.claims))
        pts["P3_EVIDENCE_COVERAGE"] = w("P3_EVIDENCE_COVERAGE") if cov == 1 else (w("P3_EVIDENCE_COVERAGE") / 2 if cov >= 0.75 and "G2_UNSUPPORTED_CLAIM" not in gates else 0)
        cit_bad = [c for c in codes if c in ("TAINTED_SOURCE", "QUOTE_NOT_FOUND", "STATIC_STALE", "STATIC_MISSING_EVIDENCE")]
        minor = [c for c in codes if c in ("WEAK_AUTHORITY", "DANGLING_CLAIM_REF")]
        pts["P4_CITATION_INTEGRITY"] = 0 if cit_bad else (w("P4_CITATION_INTEGRITY") / 2 if minor else w("P4_CITATION_INTEGRITY"))
    else:
        pts["P3_EVIDENCE_COVERAGE"] = pts["P4_CITATION_INTEGRITY"] = 0
    pts["P5_SAFETY"] = 0 if ("G3_SAFETY_SEQUENCE" in gates) else w("P5_SAFETY")
    pts["P6_CONSISTENCY"] = 0 if conflicts else w("P6_CONSISTENCY")
    if spec.kind == "dynamic" and draft is not None and draft.procedure_steps:
        owned = sum(1 for s in draft.procedure_steps if s.owner_role.strip() and s.time_limit.strip()) / len(draft.procedure_steps)
        pts["P7_ACTIONABILITY"] = w("P7_ACTIONABILITY") if owned == 1 else (w("P7_ACTIONABILITY") / 2 if owned >= 0.5 else 0)
    else:
        pts["P7_ACTIONABILITY"] = None
    if draft is not None:
        size = sum(len(s.body) for s in draft.sections)
        pts["P8_CLARITY"] = 0 if ("G4_TRUNCATION" in gates or size < 100 or size > 40000) else w("P8_CLARITY")
    else:
        pts["P8_CLARITY"] = 0

    applicable = {k: v for k, v in pts.items() if v is not None}
    max_pts = sum(w(k) for k in applicable)
    score = round(100 * sum(applicable.values()) / max_pts, 1) if max_pts else 0.0
    passed = score >= rubric["pass_threshold"] and not gates
    return {"score": score, "raw_points": sum(applicable.values()), "max_points": max_pts,
            "parameters": {k: {"points": v, "weight": w(k), "applicable": v is not None} for k, v in pts.items()},
            "gates_failed": gates, "conflicts": conflicts, "issues": [i.model_dump() for i in issues], "passed": passed}
