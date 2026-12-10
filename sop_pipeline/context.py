"""Context-window budgeting: reserve a cushion, pack evidence by rank, size the output cap dynamically."""
from __future__ import annotations

from dataclasses import asdict, dataclass

from .util import estimate_tokens


@dataclass
class Budget:
    context_window: int
    cushion: int
    fixed_input: int
    evidence_tokens: int
    evidence_kept: int
    evidence_dropped: int
    output_cap: int

    def as_dict(self) -> dict:
        return asdict(self)


class BudgetError(Exception):
    pass


def plan_budget(fixed_text: str, evidence_blocks: list[str], cfg: dict) -> tuple[list[int], Budget]:
    """Return indices of evidence blocks that fit, plus the budget record.

    usable = window - cushion. Output gets max_output if possible, never below min_output:
    lowest-ranked evidence is dropped first to protect the output cap.
    """
    window = int(cfg.get("context_window", 32768))
    cushion = int(window * float(cfg.get("context_cushion_ratio", 0.15)))
    max_out = int(cfg.get("max_output_tokens", 4096))
    min_out = int(cfg.get("min_output_tokens", 1024))
    usable = window - cushion
    fixed = estimate_tokens(fixed_text)
    if fixed + min_out > usable:
        raise BudgetError(f"prompt alone ({fixed} tok) + min output ({min_out}) exceeds usable window {usable}")
    kept, used = [], 0
    for i, block in enumerate(evidence_blocks):  # blocks arrive in rank order
        t = estimate_tokens(block)
        if fixed + used + t + min_out <= usable:
            kept.append(i)
            used += t
    out_cap = min(max_out, usable - fixed - used)
    return kept, Budget(window, cushion, fixed, used, len(kept), len(evidence_blocks) - len(kept), out_cap)
