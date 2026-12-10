"""Static chapter assembler: canonical content from sources/static/<ID>.yaml, verified, no LLM.

Checks: every required evidence element is present; each element's source is in the registry and current;
the pinned source hash equals the registry hash (else STALE); the quote is found verbatim in that
source's corpus text (on the stated page when given).
"""
from __future__ import annotations

import yaml

from ..faults import FaultPlan
from ..models import ChapterDraft, ChapterSpec, Chunk, Claim, Evidence, Issue, Section, Severity, SourceRecord
from ..util import ROOT, norm_text


def _compact(s: str) -> str:
    return norm_text(s).replace(" ", "")


def assemble(spec: ChapterSpec, registry: dict[str, SourceRecord], corpus: list[Chunk],
             faults: FaultPlan) -> tuple[ChapterDraft, list[Issue], dict]:
    doc = yaml.safe_load((ROOT / spec.static_file).read_text(encoding="utf-8"))
    elements = list(doc["elements"])
    if faults.has("static_missing", spec.id):  # simulate a canonical source that lost an element
        missing = spec.required_evidence[-1]
        elements = [e for e in elements if e["id"] != missing]
    if faults.has("static_stale", spec.id) and elements:
        elements[0] = dict(elements[0], source_sha256="0" * 64)

    issues: list[Issue] = []
    H = Severity.HARD
    present = {e["id"] for e in elements}
    for req in spec.required_evidence:
        if req not in present:
            issues.append(Issue(code="STATIC_MISSING_EVIDENCE", severity=H, path=f"elements.{req}",
                                message=f"required evidence element {req} is missing from {spec.static_file}"))

    claims, lines = [], []
    for n, e in enumerate(elements, 1):
        src = registry.get(e["source_id"])
        path = f"elements.{e['id']}"
        if src is None:
            issues.append(Issue(code="TAINTED_SOURCE", severity=H, path=path, message=f"unknown source {e['source_id']}"))
            continue
        if src.status != "current":
            issues.append(Issue(code="TAINTED_SOURCE", severity=H, path=path, message=f"{src.id} is {src.status}"))
        if e.get("source_sha256") != src.sha256:
            issues.append(Issue(code="STATIC_STALE", severity=H, path=path,
                                message=f"{e['id']} was verified against {str(e.get('source_sha256'))[:12]}..., registry has {str(src.sha256)[:12]}..."))
        cands = [c for c in corpus if c.source_id == src.id and (e.get("page") is None or c.page == e["page"])]
        hit = next((c for c in cands if _compact(e["quote"]) in _compact(c.text)), None)
        if hit is None:
            issues.append(Issue(code="QUOTE_NOT_FOUND", severity=H, path=path,
                                message=f"quote for {e['id']} not found in {src.id} p.{e.get('page')}"))
        locator = f"{e['anchor']}" + (f", p.{e['page']}" if e.get("page") else "")
        claims.append(Claim(claim_id=f"S{n}", claim_type="legal" if src.authority_tier == 1 else
                            ("regulatory" if src.authority_tier == 2 else ("institutional" if src.authority_tier == 4 else "operational")),
                            text=e["statement"],
                            evidence=[Evidence(chunk_id=hit.chunk_id if hit else "NOT-FOUND", source_id=src.id, locator=locator, quote=e["quote"])]))
        lines.append((e["statement"], f"S{n}"))

    draft = ChapterDraft(
        chapter_id=spec.id, title=doc["title"], purpose=doc["intro"].strip(),
        sections=[Section(heading=f"{i}. {txt.split('.')[0][:70]}", body=txt, claim_ids=[cid]) for i, (txt, cid) in enumerate(lines, 1)]
        or [Section(heading="(empty)", body="No canonical elements available.")],
        claims=claims or [Claim(claim_id="S0", claim_type="operational", text="No elements.")],
    )
    meta = {"content_version": doc.get("content_version"), "reviewed_by": doc.get("reviewed_by"), "reviewed_on": doc.get("reviewed_on")}
    return draft, issues, meta
