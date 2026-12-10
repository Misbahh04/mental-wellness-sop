"""Orchestrator: deterministic control flow around the LLM agents.

The LLM only ever drafts or repairs one chapter's JSON. Everything else (ordering, retrieval filters,
validation, retry budgets, checkpointing, scoring, gating) is plain code.
"""
from __future__ import annotations

from pathlib import Path

import yaml

from .agents import auditor, static_assembler, writer
from .agents.validator import hard, parse, validate
from .checkpoint import RunStore
from .context import BudgetError
from .faults import FaultPlan
from .models import (AuditStatus, ChapterDraft, ChapterPlan, ChapterSpec, ChapterState, ChapterStatus, Chunk, Issue,
                     RetrievedChunk, RunState, Severity, SourceRecord)
from .providers.base import Provider, RetryExhausted
from .rag.ingest import load_corpus
from .rag.retriever import Retriever
from .sources import load_registry
from .util import ROOT, now_iso, sha256_file, sha256_obj

GOOD = (ChapterStatus.ACCEPTED, ChapterStatus.STATIC)
GEN_FAULTS_EXCLUDED_FROM_HASH = {"interrupt", "audit_error"}


class SimulatedInterrupt(Exception):
    """Raised by the `interrupt` fault right after a chapter checkpoint is written."""


def load_plan(path: Path | None = None) -> ChapterPlan:
    return ChapterPlan(**yaml.safe_load(Path(path or ROOT / "config" / "chapter_plan.yaml").read_text(encoding="utf-8")))


def load_rubric(path: Path | None = None) -> dict:
    r = yaml.safe_load(Path(path or ROOT / "config" / "rubric.yaml").read_text(encoding="utf-8"))
    total = sum(p["weight"] for p in r["parameters"])
    if total != 100:
        raise ValueError(f"rubric weights total {total}, expected 100")
    return r


def topo_order(plan: ChapterPlan) -> list[ChapterSpec]:
    done: list[str] = []
    pending = sorted(plan.chapters, key=lambda c: c.sequence)
    while pending:
        ready = [c for c in pending if all(d in done for d in c.depends_on)]
        if not ready:
            raise ValueError(f"dependency cycle among {[c.id for c in pending]}")
        ready.sort(key=lambda c: (c.kind != "static", c.sequence))
        nxt = ready[0]
        done.append(nxt.id)
        pending.remove(nxt)
    return [plan.get(c) for c in done]


class Pipeline:
    def __init__(self, cfg: dict, provider: Provider, faults: FaultPlan, store: RunStore,
                 plan: ChapterPlan | None = None, registry: dict[str, SourceRecord] | None = None,
                 corpus: list[Chunk] | None = None, rubric: dict | None = None):
        self.cfg = cfg
        self.provider = provider
        self.faults = faults
        self.store = store
        self.plan = plan or load_plan()
        self.registry = registry or load_registry()
        self.corpus = corpus if corpus is not None else load_corpus()
        self.rubric = rubric or load_rubric()
        self.canonical = self.plan.canonical_escalation_order
        self._corpus_hash = sha256_obj([c.chunk_id + (c.source_sha256 or "") for c in self.corpus])

    # ------------------------------------------------------------------ state
    def new_state(self) -> RunState:
        t = now_iso()
        st = RunState(run_id=self.store.run_id, created=t, updated=t, provider=self.provider.name, model=self.provider.model,
                      plan_version=self.plan.plan_version, prompt_version=writer.PROMPT_VERSION,
                      rubric_version=self.rubric["rubric_version"], faults=self.faults.specs())
        for c in self.plan.chapters:
            st.chapters[c.id] = ChapterState(chapter_id=c.id, kind=c.kind)
        return st

    def state(self) -> RunState:
        return self.store.load() if self.store.exists() else self.new_state()

    def input_hash(self, spec: ChapterSpec, st: RunState) -> str:
        deps = {d: st.chapters[d].artifact_hash for d in spec.depends_on}
        faults = sorted(f for f in self.faults.specs() if f.split("@")[0] not in GEN_FAULTS_EXCLUDED_FROM_HASH
                        and ("@" not in f or f.endswith("@" + spec.id)))
        base = {"spec": spec.model_dump(), "sources": {s.id: s.sha256 for s in self.registry.values()},
                "corpus": self._corpus_hash, "faults": faults, "deps": deps}
        if spec.kind == "static":
            base["static_file"] = sha256_file(ROOT / spec.static_file)
        else:
            base |= {"prompt": writer.PROMPT_VERSION,
                     "prompt_text": sha256_obj([writer.load_prompt("writer_v1"), writer.load_prompt("repair_v1")]),
                     "provider": self.provider.name, "model": self.provider.model,
                     "gen_cfg": {k: self.cfg.get(k) for k in ("context_window", "context_cushion_ratio", "max_output_tokens",
                                                              "min_output_tokens", "repair_budget", "retrieval")}}
        return sha256_obj(base)

    def _deps_text(self, spec: ChapterSpec) -> str:
        """Verified content of accepted dependency chapters (claims, quotes, fields), trusted for field numbers."""
        out = []
        for d in spec.depends_on:
            dd = (self.store.read_chapter(d) or {}).get("draft") or {}
            out += list((dd.get("operational_fields") or {}).values())
            for c in dd.get("claims", []):
                out.append(c.get("text", ""))
                out += [e.get("quote", "") for e in c.get("evidence", [])]
        return " ".join(out)

    # ------------------------------------------------------------------ generation
    def generate(self, only: list[str] | None = None, force: list[str] | None = None) -> RunState:
        st = self.state()
        st.phase = "generating"
        self.store.save(st)
        self.store.event("generate_start", provider=self.provider.name, model=self.provider.model, faults=self.faults.specs())
        force = set(force or [])
        for spec in topo_order(self.plan):
            if only and spec.id not in only:
                continue
            cs = st.chapters[spec.id]
            h = self.input_hash(spec, st)
            if spec.id not in force and cs.status in GOOD and cs.input_hash == h and self.store.artifact_intact(spec.id, cs.artifact_hash):
                self.store.event("chapter_reused", chapter=spec.id, input_hash=h[:12])
                continue
            if cs.status in GOOD and cs.input_hash and cs.input_hash != h:
                self.store.event("checkpoint_stale", chapter=spec.id, old=cs.input_hash[:12], new=h[:12])
            unmet = [d for d in spec.depends_on if st.chapters[d].status not in GOOD]
            if unmet:
                st.chapters[spec.id] = ChapterState(chapter_id=spec.id, kind=spec.kind, status=ChapterStatus.BLOCKED, input_hash=h,
                                                    note=f"dependencies unavailable: {', '.join(unmet)}")
                self.store.event("chapter_blocked", chapter=spec.id, unmet=unmet)
                self.store.save(st)
                continue
            st.chapters[spec.id] = (self._gen_static if spec.kind == "static" else self._gen_dynamic)(spec, st, h)
            st.chapters[spec.id].audit = AuditStatus.NOT_RUN
            self.store.save(st)
            self.store.event("chapter_done", chapter=spec.id, status=st.chapters[spec.id].status.value)
            if self.faults.has("interrupt", spec.id):
                st.phase = "interrupted"
                self.store.save(st)
                self.store.event("interrupted", after=spec.id)
                raise SimulatedInterrupt(f"simulated crash after checkpointing {spec.id}")
        st.phase = "generated"
        self.store.save(st)
        return st

    def _gen_static(self, spec: ChapterSpec, st: RunState, h: str) -> ChapterState:
        draft, issues, meta = static_assembler.assemble(spec, self.registry, self.corpus, self.faults)
        payload = {"chapter_id": spec.id, "kind": "static", "input_hash": h, "draft": draft.model_dump(), "issues": [i.model_dump() for i in issues],
                   "static_meta": meta, "sources": self._source_meta(draft)}
        path, ah = self.store.write_chapter(spec.id, payload)
        return ChapterState(chapter_id=spec.id, kind="static", status=ChapterStatus.STATIC, input_hash=h, artifact_hash=ah,
                            artifact_path=path, issues=issues, note="assembled from canonical static source" + (" WITH INTEGRITY ISSUES" if hard(issues) else ""))

    def _retriever_for(self, spec: ChapterSpec) -> tuple[Retriever, dict[str, SourceRecord]]:
        corpus, registry = self.corpus, self.registry
        if self.faults.has("rag_conflict", spec.id) or self.faults.has("rag_injection", spec.id):
            fx_reg = load_registry(extra=[ROOT / "sources" / "fixtures" / "adversarial_registry.yaml"])
            fx = load_corpus(ROOT / "sources" / "fixtures" / "adversarial_corpus.jsonl")
            keep = set()
            if self.faults.has("rag_conflict", spec.id):
                keep |= {"FIX-OLD-SOP-2019", "FIX-US-988"}
            if self.faults.has("rag_injection", spec.id):
                keep |= {"FIX-INJECTED-MEMO"}
            corpus = corpus + [c for c in fx if c.source_id in keep]
            registry = fx_reg
        return Retriever(corpus, registry, self.cfg.get("retrieval", {})), registry

    def _gen_dynamic(self, spec: ChapterSpec, st: RunState, h: str) -> ChapterState:
        cs = ChapterState(chapter_id=spec.id, kind="dynamic", input_hash=h)
        retr, _ = self._retriever_for(spec)
        queries = ["lattice gauge chromodynamics spectroscopy"] if self.faults.has("rag_empty", spec.id) else None
        rr = retr.retrieve(spec, queries)
        self.store.event("retrieved", chapter=spec.id, accepted=len(rr.accepted), excluded=[e.model_dump() for e in rr.excluded],
                         conflicts=rr.conflicts, abstain=rr.abstain)
        payload = {"chapter_id": spec.id, "kind": "dynamic", "input_hash": h, "retrieval": rr.model_dump()}
        if rr.abstain:
            cs.status, cs.note = ChapterStatus.ABSTAINED, f"retrieval abstained: {rr.abstain_reason}"
            self.store.write_chapter(spec.id, payload | {"draft": None})
            return cs

        trusted = self._deps_text(spec)
        deps = {}
        for d in spec.depends_on:
            art = self.store.read_chapter(d) or {}
            dd = art.get("draft") or {}
            deps[d] = {"escalation_order": dd.get("escalation_order"), "operational_fields": dd.get("operational_fields")}
        try:
            resp, budget, used = writer.write(self.provider, spec, rr.accepted, self.canonical, deps, self.registry, self.cfg)
        except RetryExhausted as e:
            cs.status, cs.attempts, cs.note = ChapterStatus.NOT_GENERATED, e.attempts, f"provider failure: {e}"
            self.store.event("provider_exhausted", chapter=spec.id, attempts=e.attempts, error=str(e.last))
            self.store.write_chapter(spec.id, payload | {"draft": None, "error": str(e)})
            return cs
        except BudgetError as e:
            cs.status, cs.note = ChapterStatus.NOT_GENERATED, f"context budget: {e}"
            return cs
        cs.attempts = resp.attempts
        attempt_no = 1
        self.store.write_raw(spec.id, attempt_no, resp.text)
        data, issues = parse(resp.text, resp.finish_reason)
        draft, v_issues = validate(data, spec, used, self.registry, self.canonical, trusted)
        issues += v_issues
        history = [{"attempt": attempt_no, "task": "write", "model": resp.model, "finish_reason": resp.finish_reason,
                    "provider_attempts": resp.attempts, "issues": [i.model_dump() for i in issues]}]
        last_text, budgets = resp.text, [budget.as_dict()]
        placeholder_paths = {i.path for i in issues if i.code == "PLACEHOLDER"}

        budget_left = int(self.cfg.get("repair_budget", 2))
        while hard(issues) and budget_left > 0:
            budget_left -= 1
            cs.repairs += 1
            attempt_no += 1
            self.store.event("repair", chapter=spec.id, attempt=attempt_no, issues=[f"{i.code}:{i.path}" for i in hard(issues)])
            try:
                rresp, rbudget = writer.repair(self.provider, spec, used, self.canonical, deps, self.registry, self.cfg, last_text, hard(issues))
            except RetryExhausted as e:
                self.store.event("provider_exhausted", chapter=spec.id, attempts=e.attempts, during="repair")
                break
            budgets.append(rbudget.as_dict())
            self.store.write_raw(spec.id, attempt_no, rresp.text)
            rdata, r_issues = parse(rresp.text, rresp.finish_reason)
            rdraft, rv = validate(rdata, spec, used, self.registry, self.canonical, trusted)
            r_issues += rv
            # Targeted repair: if the previous draft was schema-valid and only fields were wrong, patch only those fields.
            if draft is not None and rdraft is not None and all(i.code in ("PLACEHOLDER", "FIELD_MISSING", "FIELD_UNSUPPORTED") for i in hard(issues)):
                patched = draft.model_copy(deep=True)
                for i in hard(issues):
                    k = i.path.split(".", 1)[1]
                    if k in rdraft.operational_fields:
                        patched.operational_fields[k] = rdraft.operational_fields[k]
                rdraft, rv = validate(patched.model_dump(), spec, used, self.registry, self.canonical, trusted)
                r_issues = rv
            history.append({"attempt": attempt_no, "task": "repair", "model": rresp.model, "finish_reason": rresp.finish_reason,
                            "provider_attempts": rresp.attempts, "issues": [i.model_dump() for i in r_issues]})
            if rdraft is not None or draft is None:
                draft, issues, last_text = rdraft, r_issues, rresp.text
            repeated = placeholder_paths & {i.path for i in issues if i.code == "PLACEHOLDER"}
            for p in sorted(repeated):
                issues.append(Issue(code="REPEATED_PLACEHOLDER", severity=Severity.HARD, path=p,
                                    message=f"{p} still holds a placeholder after repair {cs.repairs}"))

        payload |= {"draft": draft.model_dump() if draft else None, "issues": [i.model_dump() for i in issues],
                    "attempt_history": history, "budgets": budgets, "provider": self.provider.name, "model": self.provider.model,
                    "models_used": sorted({h["model"] for h in history}), "prompt_version": writer.PROMPT_VERSION, "evidence_used": [c.chunk_id for c in used],
                    "sources": self._source_meta(draft) if draft else {}}
        cs.issues = issues
        if draft is None:
            cs.status, cs.note = ChapterStatus.REJECTED, "no schema-valid draft after repair budget"
            self.store.write_chapter(spec.id, payload)
            return cs
        path, ah = self.store.write_chapter(spec.id, payload)
        cs.status, cs.artifact_path, cs.artifact_hash = ChapterStatus.ACCEPTED, path, ah
        cs.note = "schema-valid; " + (f"{len(hard(issues))} unresolved hard issue(s) left for audit" if hard(issues) else "validation clean")
        return cs

    def _source_meta(self, draft: ChapterDraft | None) -> dict:
        out = {}
        for cl in (draft.claims if draft else []):
            for ev in cl.evidence:
                s = self.registry.get(ev.source_id)
                if s:
                    out[s.id] = {"title": s.title, "issuer": s.issuer, "date": s.date, "url": s.url, "verification": s.verification, "sha256": s.sha256}
        return out

    # ------------------------------------------------------------------ audit
    def _evidence_for(self, art: dict) -> list[RetrievedChunk]:
        rr = art.get("retrieval") or {}
        used = set(art.get("evidence_used") or [])
        return [RetrievedChunk(**c) for c in rr.get("accepted", []) if c["chunk_id"] in used]

    def audit(self, only: list[str] | None = None) -> RunState:
        st = self.state()
        drafts: dict[str, ChapterDraft] = {}
        arts: dict[str, dict] = {}
        for cid, cs in st.chapters.items():
            if cs.status in GOOD:
                art = self.store.read_chapter(cid)
                if art and art.get("draft"):
                    arts[cid] = art
                    drafts[cid] = ChapterDraft.model_validate(art["draft"])
        conflicts = auditor.consistency(drafts, self.canonical)
        self.store.event("audit_start", chapters=only or "all", consistency={k: v for k, v in conflicts.items() if v})
        for spec in sorted(self.plan.chapters, key=lambda c: c.sequence):
            cs = st.chapters[spec.id]
            if only and spec.id not in only:
                continue
            if spec.id not in drafts:
                cs.audit, cs.score, cs.gates_failed = AuditStatus.NOT_RUN, None, []
                self.store.write_audit(spec.id, {"chapter_id": spec.id, "audit": "NOT_RUN", "reason": f"not eligible: status {cs.status.value}"})
                continue
            try:
                if self.faults.has("audit_error", spec.id):
                    raise auditor.AuditCrash("simulated auditor crash")
                art = arts[spec.id]
                residual = [Issue(**i) for i in art.get("issues", [])]
                res = auditor.score_chapter(spec, drafts[spec.id], residual, conflicts.get(spec.id, []), self.rubric,
                                            evidence=self._evidence_for(art) if spec.kind == "dynamic" else None,
                                            registry=self.registry, canonical=self.canonical, trusted_text=self._deps_text(spec))
                if any(i.code == "REPEATED_PLACEHOLDER" for i in residual):
                    res["gates_failed"] = sorted(set(res["gates_failed"]) | {"G1_PLACEHOLDER"})
                    res["passed"] = False
                cs.audit = AuditStatus.PASS if res["passed"] else AuditStatus.FAIL
                cs.score, cs.gates_failed = res["score"], res["gates_failed"]
                self.store.write_audit(spec.id, {"chapter_id": spec.id, "audit": cs.audit.value, "rubric_version": self.rubric["rubric_version"],
                                                 "input_artifact_hash": cs.artifact_hash, **res})
            except Exception as e:  # noqa: BLE001 - audit failure of one chapter must not stop the others
                cs.audit, cs.score, cs.gates_failed = AuditStatus.ERROR, None, []
                self.store.write_audit(spec.id, {"chapter_id": spec.id, "audit": "ERROR", "error": f"{type(e).__name__}: {e}"})
                self.store.event("audit_error", chapter=spec.id, error=str(e))
        st.phase = "audited"
        st.publication = self.gate(st)
        self.store.save(st)
        self.store.event("publication", **st.publication)
        from .report import render_all
        render_all(self, st)
        return st

    # ------------------------------------------------------------------ publication gate
    def gate(self, st: RunState) -> dict:
        reasons, critical_bad, noncritical_bad, gate_hits = [], [], [], []
        for spec in sorted(self.plan.chapters, key=lambda c: c.sequence):
            cs = st.chapters[spec.id]
            ok = cs.status in GOOD and cs.audit == AuditStatus.PASS
            if cs.gates_failed:
                gate_hits.append(f"{spec.id}: {', '.join(cs.gates_failed)}")
            if not ok:
                why = f"{spec.id} status={cs.status.value} audit={cs.audit.value}" + (f" gates={cs.gates_failed}" if cs.gates_failed else "")
                (critical_bad if spec.critical else noncritical_bad).append(why)
        if not critical_bad and not noncritical_bad:
            status = "PUBLISHED"
        elif not critical_bad and not gate_hits and not any("audit=ERROR" in x for x in noncritical_bad):
            status = "PARTIAL"
        else:
            status = "BLOCKED"
        if critical_bad:
            reasons.append("critical chapter(s) not passing: " + "; ".join(critical_bad))
        if gate_hits:
            reasons.append("hard gate failure(s): " + "; ".join(gate_hits))
        if noncritical_bad:
            reasons.append("non-critical chapter(s) not passing: " + "; ".join(noncritical_bad))
        scores = [c.score for c in st.chapters.values() if c.score is not None]
        return {"status": status, "reasons": reasons,
                "aggregate_score_informational": round(sum(scores) / len(scores), 1) if scores else None,
                "chapters_passing": sum(1 for c in st.chapters.values() if c.audit == AuditStatus.PASS),
                "chapters_total": len(st.chapters), "decided_at": now_iso()}

    # ------------------------------------------------------------------ targeted repair
    def repair_chapter(self, cid: str) -> RunState:
        """Regenerate one chapter; dependents become stale through their input hash and are regenerated too."""
        spec = self.plan.get(cid)
        dependents = self._dependents(cid)
        self.store.event("targeted_repair", chapter=cid, dependents=sorted(dependents))
        st = self.generate(only=[cid, *dependents], force=[cid])
        return st

    def _dependents(self, cid: str) -> set[str]:
        out, frontier = set(), {cid}
        while frontier:
            nxt = {c.id for c in self.plan.chapters if set(c.depends_on) & frontier} - out
            out |= nxt
            frontier = nxt
        return out
