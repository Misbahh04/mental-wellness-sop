import json

import pytest

from sop_pipeline.agents.validator import is_placeholder, parse, validate
from sop_pipeline.context import BudgetError, plan_budget
from sop_pipeline.faults import FaultPlan
from sop_pipeline.models import ChapterSpec, RetrievedChunk
from sop_pipeline.providers.base import LLMRequest, ProviderTimeout, RetryExhausted
from sop_pipeline.providers.faulty import FaultInjectingProvider
from sop_pipeline.providers.mock import MockProvider

SPEC = ChapterSpec(id="CH-T", title="T", kind="dynamic", sequence=1, objective="o", required_fields={"owner": "x"}, min_claims=1)
CHUNK = RetrievedChunk(chunk_id="MHCA-2017:p46:3", source_id="MHCA-2017", page=46, locator="p.46",
                       text="any person who attempts to commit suicide shall be presumed, unless proved otherwise, to have severe stress",
                       score=5.0, rank=1)
CANON = ["ENSURE_SAFETY", "CALL_EMERGENCY"]


def draft(**over):
    d = {"chapter_id": "CH-T", "title": "T", "purpose": "p", "sections": [{"heading": "h", "body": "b", "claim_ids": ["C1"]}],
         "procedure_steps": [], "operational_fields": {"owner": "Lead Counsellor"}, "escalation_order": [],
         "claims": [{"claim_id": "C1", "text": "t", "claim_type": "legal",
                     "evidence": [{"chunk_id": CHUNK.chunk_id, "source_id": "MHCA-2017", "locator": "p.46", "quote": "shall be presumed, unless proved otherwise"}]}]}
    d.update(over)
    return d


def codes(d, registry):
    _, issues = validate(d, SPEC, [CHUNK], registry, CANON)
    return {i.code for i in issues}


@pytest.mark.parametrize("v", ["TBD", "  ", "To be decided", "[insert name]", "<owner>", "N/A", "{{owner}}", "see memo"])
def test_placeholders_detected(v):
    assert is_placeholder(v)


@pytest.mark.parametrize("v", ["Lead Counsellor", "14416 or 1-800-891-4416", "Tele-MANAS", "Within 24 hours"])
def test_real_values_not_placeholders(v):
    assert not is_placeholder(v)


def test_clean_draft_has_no_hard_issues(shared):
    assert codes(draft(), shared["registry"]) == set()


def test_placeholder_field_is_hard(shared):
    assert "PLACEHOLDER" in codes(draft(operational_fields={"owner": "TBD"}), shared["registry"])


def test_unsupported_and_fabricated_claims(shared):
    d = draft()
    d["claims"].append({"claim_id": "C2", "text": "x", "claim_type": "legal", "evidence": []})
    d["claims"].append({"claim_id": "C3", "text": "y", "claim_type": "legal",
                        "evidence": [{"chunk_id": CHUNK.chunk_id, "source_id": "MHCA-2017", "locator": "p.46", "quote": "parents must consent first"}]})
    d["claims"].append({"claim_id": "C4", "text": "z", "claim_type": "legal",
                        "evidence": [{"chunk_id": "NOT-RETRIEVED:1", "source_id": "MHCA-2017", "locator": "p.1", "quote": "something quoted here"}]})
    assert {"UNSUPPORTED_CLAIM", "QUOTE_NOT_FOUND", "EVIDENCE_NOT_RETRIEVED"} <= codes(d, shared["registry"])


def test_unknown_source_is_tainted(shared):
    d = draft()
    d["claims"][0]["evidence"][0]["source_id"] = "FIX-US-988"
    assert "TAINTED_SOURCE" in codes(d, shared["registry"])


def test_malformed_and_truncated_json():
    _, i1 = parse('{"chapter_id": "CH-T", "title" "x"}', "stop")
    _, i2 = parse('{"chapter_id": "CH-T", "sections": [', "length")
    assert [i.code for i in i1] == ["JSON_MALFORMED"]
    assert "TRUNCATED" in {i.code for i in i2}


def test_schema_rejects_extra_keys(shared):
    _, issues = validate(draft(extra="no"), SPEC, [CHUNK], shared["registry"], CANON)
    assert [i.code for i in issues] == ["SCHEMA"]


def test_budget_drops_lowest_ranked_evidence_and_caps_output():
    cfg = {"context_window": 4000, "context_cushion_ratio": 0.15, "max_output_tokens": 2000, "min_output_tokens": 1000}
    blocks = ["x" * 4000] * 5  # ~1000 tokens each
    kept, b = plan_budget("system", blocks, cfg)
    assert kept == [0, 1] and b.evidence_dropped == 3
    assert b.fixed_input + b.evidence_tokens + b.output_cap <= 4000 - b.cushion
    assert b.output_cap >= 1000


def test_budget_error_when_prompt_too_large():
    with pytest.raises(BudgetError):
        plan_budget("y" * 20000, [], {"context_window": 4000, "min_output_tokens": 1000})


def _req(cid):
    return LLMRequest(task="write", chapter_id=cid, system="s", user="u", max_output_tokens=100,
                      meta={"spec": SPEC.model_dump() | {"id": cid}, "evidence": [CHUNK.model_dump()], "canonical_order": CANON, "doc_types": {}})


def test_retry_recovers_from_transient_timeout():
    p = FaultInjectingProvider(MockProvider(), FaultPlan(["timeout_once@CH-T"]))
    p.sleep = lambda s: None
    resp = p.complete(_req("CH-T"), max_retries=3, backoff=1.5)
    assert resp.attempts == 2 and json.loads(resp.text)["chapter_id"] == "CH-T"


def test_retry_budget_exhaustion():
    p = FaultInjectingProvider(MockProvider(), FaultPlan(["timeout@CH-T"]))
    p.sleep = lambda s: None
    with pytest.raises(RetryExhausted) as e:
        p.complete(_req("CH-T"), max_retries=3)
    assert e.value.attempts == 3 and isinstance(e.value.last, ProviderTimeout)


def test_mock_is_deterministic():
    a = MockProvider().complete(_req("CH-T")).text
    b = MockProvider().complete(_req("CH-T")).text
    assert a == b


def test_invented_number_in_field_is_hard(shared):
    # evidence says "severe stress" and nothing about 15 minutes: an invented number must be flagged
    assert "FIELD_UNSUPPORTED" in codes(draft(operational_fields={"owner": "Lead Counsellor within 15 minutes"}), shared["registry"])


def test_citation_numbers_from_source_identity_are_allowed(shared):
    # "2017" comes from the cited source's verified title, "46" from the evidence locator
    assert "FIELD_UNSUPPORTED" not in codes(draft(operational_fields={"owner": "Mental Healthcare Act 2017, p.46"}), shared["registry"])


def test_numbers_from_accepted_dependencies_are_allowed(shared):
    d = draft(operational_fields={"owner": "Control Room ext. 2100"})
    _, issues = validate(d, SPEC, [CHUNK], shared["registry"], CANON, trusted_text="internal extension 2100 (synthetic)")
    assert "FIELD_UNSUPPORTED" not in {i.code for i in issues}
