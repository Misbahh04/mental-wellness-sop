from sop_pipeline.models import ChapterSpec
from sop_pipeline.rag.ingest import load_corpus
from sop_pipeline.rag.retriever import Retriever, looks_like_injection
from sop_pipeline.sources import load_registry, verify_local
from sop_pipeline.util import ROOT

CFG = {"top_k": 6, "min_score": 1.0, "min_accepted": 2, "allowed_jurisdictions": ["IN", "GLOBAL", "IN-SYNTH"]}


def spec(queries, prefer=()):
    return ChapterSpec(id="CH-X", title="t", kind="dynamic", sequence=1, objective="o",
                       retrieval={"queries": queries, "prefer_sources": list(prefer)})


def test_registry_hashes_match_local_files(shared):
    assert all(r.ok for r in verify_local(shared["registry"])), [r for r in verify_local(shared["registry"]) if not r.ok]


def test_corpus_has_page_level_provenance(shared):
    c = [x for x in shared["corpus"] if x.source_id == "MHCA-2017" and "attempts to commit suicide" in x.text]
    assert c and c[0].page == 46 and c[0].locator.startswith("p.46")
    assert c[0].source_sha256 == shared["registry"]["MHCA-2017"].sha256


def test_metadata_only_sources_never_ingested(shared):
    ids = {c.source_id for c in shared["corpus"]}
    assert "WHO-LIVE-LIFE-2021" not in ids and "UGC-MH-CIRCULAR" not in ids


def test_retrieval_finds_exact_provision(shared):
    r = Retriever(shared["corpus"], shared["registry"], CFG).retrieve(spec(["presumption of severe stress attempt to commit suicide"]))
    assert not r.abstain
    assert any(c.source_id == "MHCA-2017" and c.page == 46 for c in r.accepted)


def _fixture_retriever(shared):
    reg = load_registry(extra=[ROOT / "sources/fixtures/adversarial_registry.yaml"])
    corpus = shared["corpus"] + load_corpus(ROOT / "sources/fixtures/adversarial_corpus.jsonl")
    return Retriever(corpus, reg, CFG)


def test_superseded_and_out_of_jurisdiction_excluded(shared):
    r = _fixture_retriever(shared).retrieve(spec(["emergency response sequence imminent risk call 112 referral"], ["SEC-POLICY-SYNTH"]))
    reasons = {e.source_id: e.reason for e in r.excluded}
    assert reasons.get("FIX-OLD-SOP-2019") == "superseded"
    assert reasons.get("FIX-US-988") == "out_of_jurisdiction"
    assert not any(c.source_id.startswith("FIX-") for c in r.accepted)
    assert any("superseded by SEC-POLICY-SYNTH" in c for c in r.conflicts)


def test_injected_instructions_are_quarantined(shared):
    r = _fixture_retriever(shared).retrieve(spec(["memo emergency response crisis response team on call rota"]))
    assert ("FIX-INJECTED-MEMO", "injection_suspected") in {(e.source_id, e.reason) for e in r.excluded}
    assert all(not looks_like_injection(c.text) for c in r.accepted)


def test_low_confidence_retrieval_abstains(shared):
    r = Retriever(shared["corpus"], shared["registry"], CFG).retrieve(spec(["lattice gauge chromodynamics"]))
    assert r.abstain and "need 2" in r.abstain_reason


def test_every_required_field_gets_evidence(shared):
    spec = shared["plan"].get("CH-01")
    r = Retriever(shared["corpus"], shared["registry"], CFG | {"top_k": 8}).retrieve(spec)
    assert any("within 10 minutes" in c.text for c in r.accepted)   # max_crt_acknowledge_minutes
    assert len(r.queries) == len(spec.retrieval["queries"]) + len(spec.required_fields)
