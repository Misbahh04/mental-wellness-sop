# Developer manual

## 1. Code map

```
sop_pipeline/
  cli.py              argparse CLI, exit codes, provider construction (always wrapped in FaultInjectingProvider)
  config.py           config precedence: CLI > SOP_* env (.env) > config/pipeline.yaml > DEFAULTS
  models.py           Pydantic contracts: SourceRecord, Chunk, RetrievalResult, ChapterSpec/Plan,
                      ChapterDraft (LLM output, extra=forbid), Issue, ChapterState, RunState
  pipeline.py         orchestrator: topo_order, input_hash, generate (+_gen_static/_gen_dynamic), audit, gate,
                      repair_chapter; SimulatedInterrupt
  checkpoint.py       RunStore: atomic state/artifact/audit writes, events.jsonl, raw attempts
  context.py          plan_budget: cushion, evidence packing, dynamic output cap
  report.py           report.json / report.md / sop.md
  faults.py           fault catalogue (KNOWN), scenarios, FaultPlan parsing ("name@CH-XX", "scenario:x")
  sources.py          registry load, local hash verify, live verify
  util.py             hashing, atomic writes, token estimate, text normalisation
  rag/ingest.py       PDF/MD/TXT -> page-level chunks with locators -> sources/corpus/corpus.jsonl
  rag/retriever.py    BM25 multi-query + field queries, screening, rerank, coverage, abstention
  agents/writer.py    prompt assembly (writer/repair), evidence blocks, budget, provider call
  agents/validator.py parse (malformed/truncated), schema, fields, placeholders, numbers, evidence integrity
  agents/static_assembler.py  canonical static chapters with integrity checks
  agents/auditor.py   rubric scoring, gate mapping, cross-chapter consistency
  providers/base.py   Provider.complete(): retries, backoff, Retry-After, RetryExhausted
  providers/openai_compat.py  OpenAI-compatible client; presets gemini/groq/openai/ollama; model fallback + quota
  providers/mock.py   deterministic writer built from spec + evidence
  providers/faulty.py FaultInjectingProvider: provider-level faults around ANY provider
config/   chapter_plan.yaml, rubric.yaml, pipeline.yaml
prompts/  writer_v1.txt, repair_v1.txt (PROMPT_VERSION in agents/writer.py)
sources/  registry.yaml, raw/, web/, institutional/, static/, corpus/, fixtures/
tests/    conftest.py (make_pipeline fixture), unit + e2e + CLI + provider tests
```

## 2. Data flow of one dynamic chapter

1. `Pipeline.generate` walks `topo_order(plan)`.
   - It computes `input_hash(spec, state)`.
   - It reuses the chapter if ACCEPTED/STATIC with an intact artifact and the same hash; otherwise it logs `checkpoint_stale` and regenerates.
   - If a dependency is not ACCEPTED/STATIC, it marks the chapter BLOCKED.
2. `_retriever_for(spec)` builds a `Retriever`. `rag_*` faults add fixture documents. `retrieve(spec)` builds queries (plan + one per required field) and returns accepted, excluded and conflicts. `abstain=True` leads to ABSTAINED, and the writer is never called.
3. `writer.write` packs evidence under the budget, calls `provider.complete` (retries / fallbacks inside) and returns `(LLMResponse, Budget, used_chunks)`.
4. `validator.parse` + `validator.validate` return `(ChapterDraft | None, [Issue])`.
5. While hard issues remain and the repair budget is left: `writer.repair` → parse/validate. Field-only issues are patched in place (targeted). A placeholder that survives a repair adds `REPEATED_PLACEHOLDER`.
6. The artifact is written atomically. Status: ACCEPTED (schema-valid) / REJECTED (no valid draft) / NOT_GENERATED (`RetryExhausted`, `BudgetError`).
7. `Pipeline.audit` loads every draft, runs `auditor.consistency` (global), then `auditor.score_chapter` per chapter. This re-runs the validator independently against the stored evidence. A crash on one chapter gives audit ERROR, and the loop continues. Then `gate()` → `report.render_all`.

## 3. Invariants (do not break)

- **The LLM never decides anything.** It drafts JSON. Acceptance, scores and publication are code.
- **Determinism in mock mode.** Same inputs give byte-identical artifacts, except timestamps in state and events. Tests rely on this.
- **No fail-open retrieval.** Too little evidence leads to abstention, never to unsupported generation.
- **Every write under `runs/` is atomic** (`util.atomic_write_*`). Never write directly.
- **Every new generation input belongs in `input_hash`**, or resume will reuse stale chapters.
- **Every citation must be verifiable in code:** chunk given to the writer, source current, quote found, numbers traceable.
- **Real data never enters the repo.** Institutional content is synthetic and labelled as such.

## 4. Common changes

**Add a chapter.** Add an entry to `config/chapter_plan.yaml` with:
- `id`, `title`, `kind`, `critical`, `sequence`, `depends_on`
- `objective`, `key_contents`, `required_fields` (key → description; the description becomes a retrieval query)
- `retrieval.queries`, `retrieval.prefer_sources`, `min_claims`

For a static chapter, set `static_file` + `required_evidence` and create `sources/static/<ID>.yaml`. If the mock should fill new fields offline, add values to `FIELD_VALUES` in `providers/mock.py`. Numbers there must exist in the retrieved evidence, or `FIELD_UNSUPPORTED` will fire. Run `pytest`.

**Add a source.**
1. Put the file in `sources/raw/` (or `web/` for a verified page excerpt).
2. Add a registry entry: exact title, issuer, date, URL, `local_file`, `sha256` (`sha256sum`), tier, jurisdiction, status, verification.
3. `sop sources ingest`; commit `corpus.jsonl`.
4. Check locators: `python -c "from sop_pipeline.rag.ingest import load_corpus; ..."`.

**Add a fault.**
1. Add a name and description to `faults.KNOWN`.
2. Implement it at the right layer:
   - provider/content faults: `providers/faulty.py`
   - retrieval: `Pipeline._retriever_for` / `_gen_dynamic`
   - static: `static_assembler.assemble`
   - orchestration/audit: `pipeline.py`
3. Add an e2e test in `tests/test_pipeline_e2e.py` asserting the status, gate and publication outcome.

**Add a provider.** If it speaks the OpenAI Chat Completions API, add a preset to `openai_compat.PRESETS` (base URL, key env var, default model, fallbacks) and add it to the `--provider` choices in `cli.py`. Otherwise subclass `Provider` and implement `_call(req) -> LLMResponse`. Raise `ProviderTimeout` for retryable errors (with `retry_after` and `status`) and `ProviderError` for permanent ones.

**Change the prompt.** Edit `prompts/*.txt` and bump `PROMPT_VERSION` in `agents/writer.py`. The prompt text hash is already in `input_hash`, so existing checkpoints become stale automatically.

**Change the rubric.** Edit `config/rubric.yaml` (weights must total 100; `load_rubric` enforces this) and the scoring in `auditor.score_chapter`. Bump `rubric_version`. Re-audit old runs for free with `sop audit --run-id <id>`.

## 5. Tests

`pytest -q` runs 65 tests in about 20 s, fully offline:

| File | Covers |
|---|---|
| `test_sources_and_rag.py` | registry hashes, page provenance, metadata-only exclusion, exact-provision retrieval, superseded / out-of-jurisdiction exclusion, injection quarantine, abstention, required-field coverage |
| `test_validation_and_budget.py` | placeholder detection, unsupported / fabricated / un-retrieved evidence, tainted sources, malformed vs truncated JSON, schema strictness, invented-number check, budget packing, retry recovery and exhaustion, mock determinism |
| `test_pipeline_e2e.py` | one test per fault-injection requirement of the assessment form (2.1), the Section 3 table, resume, stale and tampered checkpoints, targeted repair scope, gate behaviour, SOP rendering |
| `test_openai_compat.py` | Gemini request shape, Retry-After, 5xx exhaustion, no retry on auth errors, missing key, model fallback on 503, quota handling, retry-delay parsing, faults around a real provider (HTTP mocked) |
| `test_cli.py` | exit codes 0/2/3/4/5 across run, generate, resume, audit, repair, status and sources |

Fault-injection requirement → test:

| Form item | Test |
|---|---|
| Malformed / truncated JSON | `test_malformed_and_truncated_json_are_repaired` |
| Repeated placeholder | `test_repeated_placeholder_fails_after_repair_budget` |
| Unsupported claim / missing evidence | `test_unsupported_claim_fails_audit` |
| RAG no / low-confidence evidence | `test_rag_no_evidence_abstains_without_calling_writer` |
| Conflicting / superseded / out-of-jurisdiction sources | `test_rag_conflict_and_injection_are_excluded_and_never_cited`, `test_superseded_and_out_of_jurisdiction_excluded` |
| Malicious / instruction-like text | same + `test_injected_instructions_are_quarantined` |
| Static conflict / stale version | `test_static_stale_and_missing` |
| Provider timeout / retry exhaustion | `test_provider_timeout_exhaustion_continues_other_chapters`, `test_retry_budget_exhaustion` |
| Resume after interruption | `test_resume_after_interrupt_reuses_checkpoints` |
| Audit failure without stopping other work | `test_audit_failure_does_not_stop_other_audits` |
| Chapter and SOP continuation | `test_section3_scenario_reproduces_assessment_table` |
| Cross-chapter contradiction | `test_cross_chapter_contradiction_detected` |
| Publication gate blocks incomplete SOP | `test_publication_gate_blocks_incomplete_critical_chapter` |

## 6. Known limitations

- **Token counts are estimated** (~4 characters per token), not tokenised. The 15% cushion covers the error.
- **Retrieval is BM25 only;** no dense or hybrid retrieval and no cross-encoder reranker.
- **Injection screening is pattern-based.** Novel phrasings can pass it. The later code checks (verbatim quotes, evidence-only numbers, strict schema) limit the damage, but do not stop the model from following such text.
- **The consistency check covers** escalation order and the Tele-MANAS number only. Role names and time limits across chapters are not cross-checked yet.
- **The number check proves a number appears in the evidence**, not that it is attached to the right fact.
- **The auditor checks structure and evidence, not clinical quality.** Human clinical and legal review remains mandatory before use.
- **Live runs depend on the Gemini free tier** (about 20 requests per model per day).
