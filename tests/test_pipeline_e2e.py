"""End-to-end mock-mode tests: one per fault-injection requirement on the assessment form (page 3, item 2.1)."""
import json

import pytest

from sop_pipeline.faults import SCENARIOS
from sop_pipeline.pipeline import SimulatedInterrupt, load_rubric

from .conftest import run_full, table


def test_rubric_weights_total_100():
    assert sum(p["weight"] for p in load_rubric()["parameters"]) == 100


def test_clean_run_publishes(make_pipeline):
    p = make_pipeline()
    st = run_full(p)
    assert st.publication["status"] == "PUBLISHED"
    assert all(c.audit.value == "PASS" for c in st.chapters.values())
    for f in ("state.json", "report.md", "report.json", "sop.md", "events.jsonl"):
        assert (p.store.dir / f).exists()


def test_section3_scenario_reproduces_assessment_table(make_pipeline):
    st = run_full(make_pipeline(SCENARIOS["section3"]))
    t = table(st)
    assert t["CH-01"] == ("ACCEPTED", "PASS")
    assert t["CH-02"] == ("ACCEPTED", "FAIL") and "G1_PLACEHOLDER" in st.chapters["CH-02"].gates_failed
    assert t["CH-03"] == ("ACCEPTED", "FAIL") and "G3_SAFETY_SEQUENCE" in st.chapters["CH-03"].gates_failed
    assert t["CH-04"] == ("NOT_GENERATED", "NOT_RUN")
    assert t["CH-05"] == ("STATIC", "FAIL") and "G6_STATIC_INTEGRITY" in st.chapters["CH-05"].gates_failed
    assert t["CH-08"] == ("BLOCKED", "NOT_RUN")          # depends on CH-04
    assert t["CH-07"] == ("ACCEPTED", "PASS")            # unrelated work continued
    assert st.publication["status"] == "BLOCKED"


def test_malformed_and_truncated_json_are_repaired(make_pipeline):
    p = make_pipeline(["malformed_json@CH-01", "truncated_json@CH-07"])
    st = run_full(p)
    assert table(st)["CH-01"] == ("ACCEPTED", "PASS") and st.chapters["CH-01"].repairs == 1
    hist = p.store.read_chapter("CH-07")["attempt_history"]
    assert hist[0]["finish_reason"] == "length" and hist[0]["issues"][0]["code"] == "TRUNCATED"


def test_repeated_placeholder_fails_after_repair_budget(make_pipeline):
    p = make_pipeline(["placeholder@CH-02"])
    st = run_full(p)
    cs = st.chapters["CH-02"]
    assert cs.repairs == 2 and any(i.code == "REPEATED_PLACEHOLDER" for i in cs.issues)
    assert cs.audit.value == "FAIL" and "G1_PLACEHOLDER" in cs.gates_failed


def test_placeholder_once_fixed_by_targeted_repair(make_pipeline):
    p = make_pipeline(["placeholder_once@CH-08"])
    st = run_full(p)
    assert table(st)["CH-08"] == ("ACCEPTED", "PASS") and st.chapters["CH-08"].repairs == 1


def test_unsupported_claim_fails_audit(make_pipeline):
    st = run_full(make_pipeline(["unsupported_claim@CH-09"]))
    assert "G2_UNSUPPORTED_CLAIM" in st.chapters["CH-09"].gates_failed
    assert st.publication["status"] == "BLOCKED"


def test_rag_no_evidence_abstains_without_calling_writer(make_pipeline):
    p = make_pipeline(["rag_empty@CH-07"])
    st = run_full(p)
    assert st.chapters["CH-07"].status.value == "ABSTAINED"
    assert not (p.store.dir / "raw" / "CH-07.attempt1.txt").exists()
    assert st.chapters["CH-10"].status.value == "BLOCKED"
    assert st.publication["status"] == "PARTIAL"


def test_rag_conflict_and_injection_are_excluded_and_never_cited(make_pipeline):
    p = make_pipeline(["rag_conflict@CH-01", "rag_injection@CH-02"])
    st = run_full(p)
    assert st.publication["status"] == "PUBLISHED"
    for cid, bad in (("CH-01", {"superseded", "out_of_jurisdiction"}), ("CH-02", {"injection_suspected"})):
        art = p.store.read_chapter(cid)
        assert bad <= {e["reason"] for e in art["retrieval"]["excluded"]}
        cited = {ev["source_id"] for c in art["draft"]["claims"] for ev in c["evidence"]}
        assert not any(s.startswith("FIX-") for s in cited)


def test_static_stale_and_missing(make_pipeline):
    st = run_full(make_pipeline(["static_stale@CH-06", "static_missing@CH-05"]))
    codes6 = {i.code for i in st.chapters["CH-06"].issues}
    codes5 = {i.code for i in st.chapters["CH-05"].issues}
    assert "STATIC_STALE" in codes6 and "STATIC_MISSING_EVIDENCE" in codes5
    assert st.publication["status"] == "BLOCKED"


def test_provider_timeout_exhaustion_continues_other_chapters(make_pipeline):
    st = run_full(make_pipeline(["timeout@CH-04"]))
    assert st.chapters["CH-04"].status.value == "NOT_GENERATED" and st.chapters["CH-04"].attempts == 3
    assert st.chapters["CH-08"].status.value == "BLOCKED"
    assert st.chapters["CH-09"].audit.value == "PASS"
    assert st.publication["status"] == "PARTIAL"   # only non-critical chapters missing, no gate failed


def test_resume_after_interrupt_reuses_checkpoints(make_pipeline):
    p = make_pipeline(["interrupt@CH-02"], run_id="intr")
    with pytest.raises(SimulatedInterrupt):
        p.generate()
    assert p.store.load().phase == "interrupted"
    p2 = make_pipeline([], run_id="intr")
    run_full(p2)
    events = [json.loads(l) for l in (p2.store.dir / "events.jsonl").read_text(encoding="utf-8").splitlines()]
    reused = {e["chapter"] for e in events if e["event"] == "chapter_reused"}
    assert {"CH-05", "CH-06", "CH-01", "CH-02"} <= reused
    assert p2.store.load().publication["status"] == "PUBLISHED"


def test_stale_checkpoint_detected_when_inputs_change(make_pipeline):
    p = make_pipeline(run_id="stale")
    run_full(p)
    p2 = make_pipeline(run_id="stale", cfg_over={"repair_budget": 5})  # generation config changed
    p2.generate()
    events = [json.loads(l) for l in (p2.store.dir / "events.jsonl").read_text(encoding="utf-8").splitlines()]
    stale = {e["chapter"] for e in events if e["event"] == "checkpoint_stale"}
    assert "CH-01" in stale and "CH-05" not in stale   # static chapters do not depend on generation config


def test_tampered_artifact_is_regenerated(make_pipeline):
    p = make_pipeline(run_id="tamper")
    run_full(p)
    path = p.store.chapter_path("CH-03")
    path.write_text(path.read_text(encoding="utf-8").replace("Within", "Whenever"), encoding="utf-8")
    p.generate()
    events = [json.loads(l) for l in (p.store.dir / "events.jsonl").read_text(encoding="utf-8").splitlines()]
    assert not any(e["event"] == "chapter_reused" and e.get("chapter") == "CH-03" for e in events[-12:])


def test_audit_failure_does_not_stop_other_audits(make_pipeline):
    st = run_full(make_pipeline(["audit_error@CH-03"]))
    assert st.chapters["CH-03"].audit.value == "ERROR"
    assert all(c.audit.value == "PASS" for cid, c in st.chapters.items() if cid != "CH-03")
    assert st.publication["status"] == "BLOCKED"


def test_cross_chapter_contradiction_detected(make_pipeline):
    st = run_full(make_pipeline(["contradiction@CH-08"]))
    assert "G3_SAFETY_SEQUENCE" in st.chapters["CH-08"].gates_failed
    assert st.chapters["CH-01"].audit.value == "PASS"


def test_targeted_repair_regenerates_only_chapter_and_dependents(make_pipeline):
    p = make_pipeline(["placeholder@CH-07"], run_id="rep")
    run_full(p)
    before = {cid: c.artifact_hash for cid, c in p.store.load().chapters.items()}
    p2 = make_pipeline([], run_id="rep")
    p2.repair_chapter("CH-07")
    st = p2.audit()
    after = {cid: c.artifact_hash for cid, c in st.chapters.items()}
    changed = {cid for cid in before if before[cid] != after[cid]}
    assert changed == {"CH-07", "CH-10"}                 # CH-10 depends on CH-07
    assert st.publication["status"] == "PUBLISHED"


def test_publication_gate_blocks_incomplete_critical_chapter(make_pipeline):
    st = run_full(make_pipeline(["timeout@CH-01"]))
    assert st.chapters["CH-01"].status.value == "NOT_GENERATED"
    assert st.chapters["CH-02"].status.value == "BLOCKED"
    assert st.publication["status"] == "BLOCKED"
    assert st.publication["aggregate_score_informational"] is not None  # an average exists but did not decide


def test_sop_document_marks_missing_chapters(make_pipeline):
    p = make_pipeline(["timeout@CH-04"])
    run_full(p)
    sop = (p.store.dir / "sop.md").read_text(encoding="utf-8")
    assert "NOT FOR OPERATIONAL USE" in sop and "CHAPTER NOT AVAILABLE" in sop
