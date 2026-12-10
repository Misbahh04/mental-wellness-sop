"""Fault-injecting wrapper around ANY provider (mock or real).

Provider-level faults are applied here, not in the mock, so the same `--inject` / `--scenario` works in a
live Gemini run: timeouts are raised before the real call; content faults rewrite the real model's JSON.
"""
from __future__ import annotations

import json

from ..faults import FaultPlan
from .base import LLMRequest, LLMResponse, Provider, ProviderTimeout


class FaultInjectingProvider(Provider):
    def __init__(self, inner: Provider, faults: FaultPlan):
        self.inner = inner
        self.faults = faults
        self.name = inner.name
        self.model = inner.model
        self.calls: dict[str, int] = {}

    def _call(self, req: LLMRequest) -> LLMResponse:
        cid = req.chapter_id
        n = self.calls[cid] = self.calls.get(cid, 0) + 1
        if self.faults.has("timeout", cid):
            raise ProviderTimeout("injected: simulated timeout")
        if self.faults.has("timeout_once", cid) and n == 1:
            raise ProviderTimeout("injected: simulated transient timeout")
        resp = self.inner._call(req)
        first = req.task == "write"
        text = self._mutate(resp.text, req, first)
        finish = resp.finish_reason
        if first and self.faults.has("malformed_json", cid):
            text = text.replace('"purpose":', '"purpose"', 1).replace("}", "", 1)
        if first and self.faults.has("truncated_json", cid):
            text, finish = text[: len(text) // 2], "length"
        resp.text, resp.finish_reason = text, finish
        return resp

    def _mutate(self, text: str, req: LLMRequest, first: bool) -> str:
        cid = req.chapter_id
        wanted = [f for f in ("placeholder", "placeholder_once", "unsupported_claim", "contradiction") if self.faults.has(f, cid)]
        if not wanted:
            return text
        try:
            d = json.loads(text)
        except json.JSONDecodeError:
            return text  # nothing to mutate; the validator will deal with it
        fields = list(req.meta["spec"].get("required_fields", {}))
        if fields and ("placeholder" in wanted or ("placeholder_once" in wanted and first)):
            d.setdefault("operational_fields", {})[fields[0]] = "TBD"
        if "unsupported_claim" in wanted and req.meta.get("evidence"):
            ev = req.meta["evidence"][0]
            d.setdefault("claims", []).extend([
                {"claim_id": "C90", "claim_type": "legal", "evidence": [],
                 "text": "Institutions must notify the police within one hour of any self-harm incident."},
                {"claim_id": "C91", "claim_type": "legal", "text": "Parents must consent before any counselling.",
                 "evidence": [{"chunk_id": ev["chunk_id"], "source_id": ev["source_id"], "locator": ev["locator"],
                               "quote": "parental consent is mandatory before any counselling session"}]}])
            if d.get("sections"):
                d["sections"][0].setdefault("claim_ids", []).extend(["C90", "C91"])
        if "contradiction" in wanted and d.get("escalation_order"):
            order = list(d["escalation_order"])
            if "NOTIFY_COUNSELLOR" not in order:
                order.insert(1, "NOTIFY_COUNSELLOR")   # counsellor before emergency services
            else:
                order.reverse()
            d["escalation_order"] = order
            steps = {s.get("action_code"): s for s in d.get("procedure_steps", []) if s.get("action_code")}
            if steps:
                from .mock import STEP_TEXT
                d["procedure_steps"] = [steps.get(c) or {"step": 0, "action": STEP_TEXT[c][0], "owner_role": STEP_TEXT[c][1],
                                                          "time_limit": STEP_TEXT[c][2], "action_code": c, "claim_ids": []}
                                        for c in order]
                for i, s in enumerate(d["procedure_steps"], 1):
                    s["step"] = i
        return json.dumps(d, ensure_ascii=False, indent=1)
