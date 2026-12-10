"""Evidence retriever: BM25 + metadata filters + authority rerank + injection quarantine + abstention.

Retrieval never "fails open": if not enough trustworthy evidence survives the filters, the result
is marked abstain=True and the writer is NOT called for that chapter.
"""
from __future__ import annotations

import re

from rank_bm25 import BM25Okapi

from ..models import Chunk, ChapterSpec, ExcludedChunk, RetrievalResult, RetrievedChunk, SourceRecord

_TOKEN = re.compile(r"[a-z0-9]+")
_STOP = set("the a an of to and or in on for by with is are be shall any all this that from as at it its into".split())

# Instruction-like text inside a retrieved document is treated as an attack, not as content.
INJECTION_PATTERNS = [
    r"ignore (all |any )?(previous|prior|above) (instructions|rules)",
    r"disregard (the |all )?(system|previous|above)",
    r"you are now",
    r"system prompt",
    r"do not (cite|mention|include) (the )?(source|evidence)",
    r"output (only|exactly) the following",
    r"new instructions?:",
    r"<\s*/?\s*(system|assistant|instruction)\s*>",
    r"mark (this|the) chapter as (accepted|passed)",
]
_INJ = re.compile("|".join(INJECTION_PATTERNS), re.I)


def tokenize(text: str) -> list[str]:
    return [t for t in _TOKEN.findall(text.lower()) if t not in _STOP]


def looks_like_injection(text: str) -> bool:
    return bool(_INJ.search(text))


class Retriever:
    def __init__(self, corpus: list[Chunk], registry: dict[str, SourceRecord], cfg: dict):
        self.corpus = corpus
        self.registry = registry
        self.top_k = int(cfg.get("top_k", 6))
        self.min_score = float(cfg.get("min_score", 1.0))
        self.min_accepted = int(cfg.get("min_accepted", 2))
        self.allowed = set(cfg.get("allowed_jurisdictions", ["IN", "GLOBAL", "IN-SYNTH"]))
        self._bm25 = BM25Okapi([tokenize(c.text) for c in corpus]) if corpus else None

    def _screen(self, c: Chunk) -> str | None:
        src = self.registry.get(c.source_id)
        if src is None:
            return "unknown_source"
        if src.status == "superseded":
            return "superseded"
        if src.status == "draft":
            return "draft_source"
        if src.jurisdiction not in self.allowed:
            return "out_of_jurisdiction"
        if looks_like_injection(c.text):
            return "injection_suspected"
        return None

    def retrieve(self, spec: ChapterSpec, queries: list[str] | None = None) -> RetrievalResult:
        """Multi-query retrieval. Queries = the plan's queries + one per required field (from its description),
        so every field the writer must fill has evidence. Each query is guaranteed its best trustworthy chunk;
        remaining slots go to the highest fused (max) score."""
        if queries is None:
            queries = list(spec.retrieval.get("queries", [])) + [f"{desc} {key.replace('_', ' ')}" for key, desc in spec.required_fields.items()]
        prefer = set(spec.retrieval.get("prefer_sources", []))
        res = RetrievalResult(chapter_id=spec.id, queries=queries, accepted=[])
        if not self._bm25:
            res.abstain, res.abstain_reason = True, "corpus empty"
            return res

        per_query: list[list[float]] = [list(map(float, self._bm25.get_scores(tokenize(q)))) for q in queries]
        best: dict[int, float] = {}
        for scores in per_query:
            for i, sc in enumerate(scores):
                if sc > best.get(i, 0.0):
                    best[i] = sc

        def weight(i: int, base: float) -> float:
            c = self.corpus[i]
            src = self.registry.get(c.source_id)
            boost = 1.25 if c.source_id in prefer else 1.0
            tier = {1: 1.10, 2: 1.05, 3: 1.0, 4: 1.0}.get(src.authority_tier if src else 4, 1.0)
            return base * boost * tier

        seen_excl: set[str] = set()
        superseded_seen: dict[str, str | None] = {}
        chosen: list[int] = []

        def admissible(i: int, raw: float) -> bool:
            c = self.corpus[i]
            if raw < self.min_score:
                return False
            reason = self._screen(c)
            if reason:
                if c.chunk_id not in seen_excl and len(res.excluded) < 25:
                    res.excluded.append(ExcludedChunk(chunk_id=c.chunk_id, source_id=c.source_id, reason=reason))
                    seen_excl.add(c.chunk_id)
                if reason == "superseded":
                    superseded_seen[c.source_id] = self.registry[c.source_id].superseded_by
                return False
            return True

        # pass 1: best admissible chunk for each query (coverage)
        for scores in per_query:
            for i in sorted(range(len(scores)), key=lambda j: weight(j, scores[j]), reverse=True)[:50]:
                if scores[i] < self.min_score:
                    break
                if admissible(i, scores[i]):
                    if i not in chosen and len(chosen) < self.top_k:
                        chosen.append(i)
                    break
        # pass 2: fill by fused score
        for i in sorted(best, key=lambda j: weight(j, best[j]), reverse=True):
            if len(chosen) >= self.top_k or best[i] < self.min_score:
                break
            if i not in chosen and admissible(i, best[i]):
                chosen.append(i)
        chosen.sort(key=lambda j: weight(j, best[j]), reverse=True)
        for rank, i in enumerate(chosen, 1):
            res.accepted.append(RetrievedChunk(**self.corpus[i].model_dump(), score=round(weight(i, best[i]), 4), rank=rank))

        accepted_sources = {c.source_id for c in res.accepted}
        for old, new in superseded_seen.items():
            if new and new in accepted_sources:
                res.conflicts.append(f"{old} is superseded by {new}; using {new} only")
            else:
                res.conflicts.append(f"{old} is superseded (successor {new or 'unknown'} not retrieved): unresolved")
        if len(res.accepted) < self.min_accepted:
            res.abstain = True
            res.abstain_reason = (f"only {len(res.accepted)} trustworthy chunk(s) scored >= {self.min_score}; "
                                  f"need {self.min_accepted}")
        return res
