"""Deterministic mock LLM. Same input -> same output, no network, no credentials.

It builds a schema-valid chapter from the request's structured context (spec + retrieved evidence),
quoting the evidence verbatim. Injected faults are applied by FaultInjectingProvider, which wraps any provider. This lets the whole pipeline,
including validation, repair, audit and gating, run offline and reproducibly.
"""
from __future__ import annotations

import json
import re

from ..faults import FaultPlan
from ..util import estimate_tokens
from .base import LLMRequest, LLMResponse, Provider

# The mock's "knowledge" of the synthetic institution: concrete values for required fields.
FIELD_VALUES = {
    "first_action": "Stay with the student, keep them in sight and remove immediate means of harm if safe (ENSURE_SAFETY).",
    "emergency_number": "112 (national Emergency Response Support System), plus Campus Medical Centre ext. 2200 (synthetic)",
    "crt_alert_channel": "Campus Security Control Room, internal ext. 2100 (synthetic), staffed 24x7",
    "max_crt_acknowledge_minutes": "10",
    "crt_chair_role": "Dean of Student Welfare",
    "on_call_rota_owner": "Office of the Dean of Student Welfare",
    "rota_publication_schedule": "Every Monday by 10:00",
    "security_control_room_extension": "Internal ext. 2100 (synthetic)",
    "counsellor_requirement_basis": "Supreme Court, Sukdeb Saha v. State of A.P. (2025), para 35, Guideline II",
    "training_frequency": "At least twice a year (psychological first aid, warning signs, referral)",
    "first_responder_handoff": "Step 1 of CH-01 (ENSURE_SAFETY), then CALL_EMERGENCY",
    "primary_referral_destination": "District Hospital psychiatry department (synthetic agreement SEC-DH-2026)",
    "tele_manas_number": "14416 or 1-800-891-4416",
    "referral_followup_hours": "72",
    "confidentiality_basis": "Mental Healthcare Act 2017, s.23(1)",
    "emergency_sharing_basis": "Digital Personal Data Protection Act 2023, s.7(f)",
    "register_custodian": "Counselling Centre (access logged)",
    "support_plan_owner": "Lead Counsellor",
    "followup_schedule": "24 hours, 7 days and 30 days after the incident",
    "environmental_measures": "Tamper-proof safety devices on hostel ceiling fans; rooftops and balconies locked",
    "helpline_display_locations": "Hostels, classrooms, common areas and the college website",
    "incident_record_deadline": "Within 24 hours",
    "annual_report_recipient": "Governing Body and the relevant regulator (UGC/AICTE/State Education Department)",
    "review_cycle": "Annually and after every critical incident",
}

STEP_TEXT = {
    "ENSURE_SAFETY": ("Stay with the student; do not leave them alone; remove means of harm if safe.", "Any staff member present", "Immediately"),
    "CALL_EMERGENCY": ("Call 112 and the Campus Medical Centre for medical response and transport.", "Any staff member present", "Within 2 minutes"),
    "ALERT_CRT": ("Alert the on-call CRT member through the Security Control Room.", "Security Control Room", "Within 5 minutes"),
    "NOTIFY_COUNSELLOR": ("Engage the Lead/on-call counsellor; link to Tele-MANAS where appropriate.", "On-call CRT member", "Within 30 minutes"),
    "NOTIFY_FAMILY": ("Inform the emergency contact or nominated representative.", "CRT Chair or delegate", "Within 2 hours"),
    "DOCUMENT_AND_REPORT": ("Record the incident in the confidential incident register.", "Lead Counsellor", "Within 24 hours"),
}

ESCALATION_BY_CHAPTER = {
    "CH-01": "full",
    "CH-03": ["ENSURE_SAFETY", "CALL_EMERGENCY", "ALERT_CRT"],
    "CH-08": ["NOTIFY_COUNSELLOR", "DOCUMENT_AND_REPORT"],
}

CLAIM_TYPE = {"statute": "legal", "judgment": "legal", "strategy": "regulatory", "regulator_guideline": "regulatory",
              "institutional": "institutional", "service_page": "operational"}


def _quote(text: str, n: int = 140) -> str:
    """A verbatim slice of the chunk, starting at a sentence/word boundary."""
    t = re.sub(r"\s+", " ", text).strip()
    m = re.search(r"(?<=[.;:]\s)[A-Z]", t[: max(1, len(t) - 60)])
    start = m.start() if m and m.start() < len(t) - 60 else 0
    q = t[start : start + n]
    return q.rsplit(" ", 1)[0] if len(q) == n else q


class MockProvider(Provider):
    name = "mock"
    model = "mock-deterministic-v1"

    def __init__(self, faults: FaultPlan | None = None):  # faults are applied by FaultInjectingProvider
        self.faults = faults or FaultPlan()

    def _call(self, req: LLMRequest) -> LLMResponse:
        text = json.dumps(self._draft(req), ensure_ascii=False, indent=1)
        return LLMResponse(text=text, finish_reason="stop", model=self.model,
                           input_tokens=estimate_tokens(req.system + req.user), output_tokens=estimate_tokens(text))

    @staticmethod
    def _steps(order: list[str]) -> list[dict]:
        out = []
        for i, code in enumerate(order, 1):
            action, owner, limit = STEP_TEXT[code]
            out.append({"step": i, "action": action, "owner_role": owner, "time_limit": limit, "action_code": code, "claim_ids": ["C1"]})
        return out

    def _draft(self, req: LLMRequest) -> dict:
        spec, evidence = req.meta["spec"], req.meta["evidence"]
        doc_types = req.meta.get("doc_types", {})
        claims, sections = [], []
        for i, ev in enumerate(evidence[: max(spec.get("min_claims", 2), 3)], 1):
            ctype = CLAIM_TYPE.get(doc_types.get(ev["source_id"], ""), "operational")
            quote = _quote(ev["text"])
            claims.append({"claim_id": f"C{i}", "claim_type": ctype,
                           "text": f"Per {ev['source_id']} ({ev['locator']}): {quote}",
                           "evidence": [{"chunk_id": ev["chunk_id"], "source_id": ev["source_id"], "locator": ev["locator"], "quote": quote}]})
        for i, topic in enumerate(spec.get("key_contents", [])[:4] or ["Overview"]):
            cids = [claims[i % len(claims)]["claim_id"]] if claims else []
            sections.append({"heading": topic[:1].upper() + topic[1:],
                             "body": f"{spec['objective']} This section covers: {topic}. See the cited evidence.",
                             "claim_ids": cids})
        esc = ESCALATION_BY_CHAPTER.get(spec["id"], [])
        order = list(req.meta["canonical_order"]) if esc == "full" else list(esc)
        return {
            "chapter_id": spec["id"],
            "title": spec["title"],
            "purpose": spec["objective"],
            "sections": sections,
            "procedure_steps": self._steps(order),
            "operational_fields": {k: FIELD_VALUES.get(k, f"Defined in synthetic policy for {k}") for k in spec.get("required_fields", {})},
            "claims": claims,
            "escalation_order": order,
        }
