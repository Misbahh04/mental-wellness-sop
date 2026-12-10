import pytest

from sop_pipeline.checkpoint import RunStore
from sop_pipeline.config import load_config
from sop_pipeline.faults import FaultPlan
from sop_pipeline.pipeline import Pipeline, load_plan, load_rubric
from sop_pipeline.providers.faulty import FaultInjectingProvider
from sop_pipeline.providers.mock import MockProvider
from sop_pipeline.rag.ingest import load_corpus
from sop_pipeline.sources import load_registry


@pytest.fixture(scope="session")
def shared():
    return {"plan": load_plan(), "registry": load_registry(), "corpus": load_corpus(), "rubric": load_rubric()}


@pytest.fixture
def make_pipeline(tmp_path, shared):
    def _make(faults=None, run_id="t", cfg_over=None, provider=None):
        cfg = load_config(cli=cfg_over or {})
        cfg["retry_backoff_seconds"] = 0
        fp = FaultPlan(faults or [])
        prov = FaultInjectingProvider(provider or MockProvider(), fp)
        return Pipeline(cfg, prov, fp, RunStore(tmp_path / "runs", run_id), **shared)
    return _make


def run_full(p):
    p.generate()
    return p.audit()


def table(st):
    return {cid: (c.status.value, c.audit.value) for cid, c in st.chapters.items()}
