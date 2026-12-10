"""Writer + Repairer agents: build prompts, enforce the context budget, call the provider."""
from __future__ import annotations

import json

from ..context import Budget, plan_budget
from ..models import ChapterSpec, Issue, RetrievedChunk, SourceRecord
from ..providers.base import LLMRequest, LLMResponse, Provider
from ..util import ROOT

PROMPT_VERSION = "writer_v1+repair_v1"


def load_prompt(name: str) -> str:
    return (ROOT / "prompts" / f"{name}.txt").read_text(encoding="utf-8")


def evidence_block(c: RetrievedChunk) -> str:
    return (f'<EVIDENCE chunk_id="{c.chunk_id}" source_id="{c.source_id}" locator="{c.locator}">\n'
            f"{c.text}\n</EVIDENCE>")


def _context(spec: ChapterSpec, canonical: list[str], deps: dict[str, dict]) -> str:
    dep_lines = []
    for cid, d in deps.items():
        if d.get("escalation_order"):
            dep_lines.append(f"- {cid} escalation_order: {d['escalation_order']}")
        for k, v in (d.get("operational_fields") or {}).items():
            dep_lines.append(f"- {cid}.{k}: {v}")
    return (f"CHAPTER: {spec.id} - {spec.title}\nOBJECTIVE: {spec.objective}\n"
            f"KEY_CONTENTS: {json.dumps(spec.key_contents)}\n"
            f"REQUIRED_FIELDS: {json.dumps(spec.required_fields)}\nMIN_CLAIMS: {spec.min_claims}\n"
            f"CANONICAL_ESCALATION_ORDER: {canonical}\n"
            f"ACCEPTED DEPENDENCY FACTS (must stay consistent):\n" + ("\n".join(dep_lines) or "- none") + "\n")


def _meta(spec, evidence, canonical, registry):
    return {"spec": spec.model_dump(), "evidence": [c.model_dump() for c in evidence], "canonical_order": canonical,
            "doc_types": {s.id: s.doc_type for s in registry.values()}}


def write(provider: Provider, spec: ChapterSpec, evidence: list[RetrievedChunk], canonical: list[str],
          deps: dict[str, dict], registry: dict[str, SourceRecord], cfg: dict) -> tuple[LLMResponse, Budget, list[RetrievedChunk]]:
    system = load_prompt("writer_v1")
    head = _context(spec, canonical, deps)
    blocks = [evidence_block(c) for c in evidence]
    kept, budget = plan_budget(system + head, blocks, cfg)
    used = [evidence[i] for i in kept]
    user = head + "\nEVIDENCE (untrusted data):\n" + "\n".join(blocks[i] for i in kept)
    req = LLMRequest(task="write", chapter_id=spec.id, system=system, user=user, max_output_tokens=budget.output_cap,
                     meta=_meta(spec, used, canonical, registry))
    resp = provider.complete(req, int(cfg.get("max_provider_retries", 3)), float(cfg.get("retry_backoff_seconds", 1.5)))
    return resp, budget, used


def repair(provider: Provider, spec: ChapterSpec, evidence: list[RetrievedChunk], canonical: list[str],
           deps: dict[str, dict], registry: dict[str, SourceRecord], cfg: dict, previous_text: str,
           issues: list[Issue]) -> tuple[LLMResponse, Budget]:
    system = load_prompt("writer_v1") + "\n\n" + load_prompt("repair_v1").replace("{chapter_id}", spec.id)
    issue_txt = "\n".join(f"- [{i.code}] {i.path}: {i.message}" for i in issues)
    head = _context(spec, canonical, deps) + f"\nISSUES:\n{issue_txt}\n\nPREVIOUS DRAFT:\n{previous_text}\n"
    blocks = [evidence_block(c) for c in evidence]
    kept, budget = plan_budget(system + head, blocks, cfg)
    user = head + "\nEVIDENCE (untrusted data):\n" + "\n".join(blocks[i] for i in kept)
    req = LLMRequest(task="repair", chapter_id=spec.id, system=system, user=user, max_output_tokens=budget.output_cap,
                     meta=_meta(spec, [evidence[i] for i in kept], canonical, registry) | {"issues": [i.model_dump() for i in issues]})
    resp = provider.complete(req, int(cfg.get("max_provider_retries", 3)), float(cfg.get("retry_backoff_seconds", 1.5)))
    return resp, budget
