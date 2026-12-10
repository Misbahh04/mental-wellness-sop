"""Fault-injection registry. Spec syntax: `name@CH-04` (one chapter) or `name` (every chapter).

Faults let reviewers reproduce every failure mode offline with the mock provider.
"""
from __future__ import annotations

from dataclasses import dataclass

KNOWN = {
    # provider / writer output (mock provider)
    "malformed_json": "writer returns syntactically broken JSON once; repair fixes it",
    "truncated_json": "writer output cut off (finish_reason=length) once; repair fixes it",
    "placeholder": "a required operational field stays 'TBD' on every attempt (persists after repair)",
    "placeholder_once": "a required field is 'TBD' on the first draft only; repair fixes it",
    "unsupported_claim": "writer adds a legal claim with no evidence and one with a fabricated quote (persists)",
    "contradiction": "escalation order contradicts the canonical CH-01 sequence (chapters with escalation steps: CH-01, CH-03, CH-08)",
    "timeout": "provider times out on every attempt (retry budget exhausted)",
    "timeout_once": "provider times out once, then succeeds on retry",
    # retrieval
    "rag_empty": "retrieval finds no adequate evidence -> abstain",
    "rag_conflict": "adds superseded and out-of-jurisdiction documents to the candidate pool",
    "rag_injection": "adds a document carrying a prompt-injection payload to the candidate pool",
    # static
    "static_missing": "a required evidence element is removed from the canonical static source",
    "static_stale": "the static source was verified against an older version of the cited document",
    # orchestration
    "audit_error": "the auditor crashes on this chapter (other chapters must still be audited)",
    "interrupt": "the process dies right after this chapter is checkpointed (use `sop resume`)",
}

SCENARIOS = {
    # Reproduces the Section 3 first-run table of the assessment.
    "section3": ["placeholder@CH-02", "contradiction@CH-03", "timeout@CH-04", "static_missing@CH-05"],
    "rag": ["rag_conflict@CH-01", "rag_injection@CH-02", "rag_empty@CH-07"],
    "recoverable": ["malformed_json@CH-01", "truncated_json@CH-07", "placeholder_once@CH-08", "timeout_once@CH-09"],
}


@dataclass(frozen=True)
class Fault:
    name: str
    chapter: str | None  # None = all chapters


class FaultPlan:
    def __init__(self, specs: list[str] | None = None):
        self.faults: list[Fault] = []
        for raw in specs or []:
            for spec in [s.strip() for s in raw.split(",") if s.strip()]:
                if spec.startswith("scenario:"):
                    key = spec.split(":", 1)[1]
                    if key not in SCENARIOS:
                        raise ValueError(f"unknown scenario {key!r}; known: {sorted(SCENARIOS)}")
                    for s in SCENARIOS[key]:
                        self.faults.append(self._parse(s))
                else:
                    self.faults.append(self._parse(spec))

    @staticmethod
    def _parse(spec: str) -> Fault:
        name, _, ch = spec.partition("@")
        if name not in KNOWN:
            raise ValueError(f"unknown fault {name!r}; known: {', '.join(sorted(KNOWN))}")
        return Fault(name, ch or None)

    def has(self, name: str, chapter: str) -> bool:
        return any(f.name == name and (f.chapter in (None, chapter)) for f in self.faults)

    def specs(self) -> list[str]:
        return [f"{f.name}@{f.chapter}" if f.chapter else f.name for f in self.faults]
