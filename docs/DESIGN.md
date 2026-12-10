# Design document: Mental Wellness Crisis Response SOP Pipeline

These are the answers to **Section 1** of the assessment (1A–1H). Every number in this document (weights, thresholds, budgets) is the value the code actually uses; file paths point to where each one lives.

Contents: [1A Chapter plan](#1a-sop-architecture-and-chapter-plan) · [1B Static vs dynamic](#1b-static-versus-dynamic-content-strategy) · [1C Agents and pipeline](#1c-agents-and-pipeline-architecture) · [1D RAG](#1d1-rag-design) · [1E Scoring contract](#1e-generation-audit-and-scoring-contract) · [1F Context, checkpoints, regeneration, continuation](#1f1-context-window-strategy) · [1G CLI](#1g-command-line-interface) · [1H ADRs](#1h-architecture-decision-record)

---

## 1A. SOP architecture and chapter plan

The SOP has 10 chapters (source of truth: `config/chapter_plan.yaml`). **Sequence** is the order in the published document. **Execution order** is a topological sort over `depends_on`, with static chapters first. A chapter marked **critical** can never be published around: if it is missing or failing, publication is BLOCKED.

| ID | Title | Kind | Critical | Depends on | Objective | Key contents |
|---|---|---|---|---|---|---|
| CH-01 | Emergency Response Sequence and Escalation | dynamic | yes | CH-05, CH-06 | Fix the mandatory order of actions at imminent risk, and the escalation ladder below that | imminent-risk definition; **canonical escalation order** (authoritative for the whole SOP); who calls 112 / campus medical; no administrative step before safety |
| CH-02 | Crisis Response Team, Roles and On-call Rota | dynamic | yes | CH-01 | Name every crisis role, its duties, the rota and response-time standards | CRT membership; rota owner and publication; response times; legal basis for counsellors |
| CH-03 | Recognising Warning Signs and First Response by Staff | dynamic | no | CH-01 | Help any staff member recognise risk and hand off safely into CH-01 | warning signs; psychological first aid; hand-off step |
| CH-04 | Referral Pathways and External Services | dynamic | no | CH-01, CH-06 | Referral to hospital psychiatry, Tele-MANAS, follow-up tracking | referral criteria; hospital linkage; Tele-MANAS; right to access care |
| CH-05 | Legal and Regulatory Framework | **static** | yes | – | Binding obligations, each pinned to provision, page, URL | MHCA 2017 s.115/18/23/94; SC *Sukdeb Saha* (2025) para 35 Guidelines II, V, VI, X; DPDP 2023 s.7(f); UGC Uniform Policy; NSPS 2022 |
| CH-06 | Helpline and Emergency Contact Directory | **static** | yes | – | Verified directory of numbers | 112 (ERSS); Tele-MANAS 14416 / 1-800-891-4416; campus contacts (SYNTHETIC) |
| CH-07 | Confidentiality, Consent and Information Sharing | dynamic | no | CH-05 | When and with whom information may be shared | MHCA s.23; DPDP s.7(f) medical emergency; need-to-know; access logging |
| CH-08 | Post-crisis Follow-up and Return to Campus | dynamic | no | CH-01, CH-04 | Support plan, follow-up schedule, accommodations | written plan; 24 h / 7 d / 30 d contacts; MHCA s.115(2) care duty |
| CH-09 | Prevention, Training and Campus Safety Measures | dynamic | no | CH-03 | Upstream prevention | twice-yearly training; tamper-proof fans; restricted rooftops; helpline display |
| CH-10 | Records, Reporting, Review and SOP Governance | dynamic | no | CH-05, CH-07 | Records, annual anonymised report, SOP review | 24 h incident record; annual report to regulator; review cycle |

Execution order (computed by `topo_order`): CH-05, CH-06, CH-01, CH-02, CH-03, CH-04, CH-07, CH-08, CH-09, CH-10.

Each dynamic chapter also declares `required_fields`: the concrete operational values that staff act on, such as `max_crt_acknowledge_minutes` or `tele_manas_number`. It also declares retrieval queries, preferred sources and `min_claims`. Each static chapter declares `required_evidence`: the element IDs that must be present.

Why this cut:
- Everything a responder needs in the first minutes is in critical chapters: CH-01, CH-02, CH-05 and CH-06.
- Escalation order has exactly one owner (CH-01). Every other chapter that mentions escalation must agree with CH-01, and the audit checks this mechanically.
- Law and phone numbers are static: they must never be paraphrased by a model.

---

## 1B. Static versus dynamic content strategy

| | Static (CH-05, CH-06) | Dynamic (all others) |
|---|---|---|
| What | Legal obligations and helpline numbers: content where a paraphrase can be harmful | Procedures, roles, institutional practice |
| Produced by | `agents/static_assembler.py`; **no LLM** | Retriever, then Writer (LLM), then Validator, then Repairer |
| Source of truth | `sources/static/CH-0X.yaml` (canonical elements) + `sources/registry.yaml` | the retrieved corpus chunks for that run |
| Each element carries | statement, `source_id`, legal anchor, PDF page, **verbatim quote**, `source_sha256` | every claim carries evidence `{chunk_id, source_id, locator, quote}` |
| Versioning | `content_version`, `reviewed_by`, `reviewed_on`; each element pinned to the hash of the exact file it was verified against | prompt version, model, source hashes, dependency artifact hashes, all folded into the chapter's input hash |

**Boundary rule.** Content goes static if an error in it could directly misdirect someone in a crisis (a wrong number, a misquoted law), or if it must stay word-for-word identical across runs. Everything else is dynamic. Dynamic chapters receive static facts as *accepted dependency facts* in the prompt. They may restate those facts, but the validator checks that every number in a field comes from evidence or from an accepted dependency.

**Update process for static content.** (1) `sop sources verify --live` reports an upstream change. (2) A person re-reads the new document and updates the quote, page and `source_sha256` in the YAML. (3) They bump `content_version` and the review record. (4) `sop sources ingest` rebuilds the corpus. Until this is done, the old pin no longer matches the registry, so the chapter fails gate **G6 (STATIC_STALE)** and publication is blocked. A stale legal chapter cannot go out silently.

**Conflict handling.**
- Static outranks dynamic: the audit checks dynamic content against CH-06, for example that the Tele-MANAS number contains 14416.
- CH-01 outranks other dynamic chapters on escalation order.
- A newer source supersedes an older one through registry `status: superseded` + `superseded_by`. The retriever excludes the old document and records the conflict.
- A static element whose quote can no longer be found in its source fails **G6**.

---

## 1C. Agents and pipeline architecture

```
                 config/chapter_plan.yaml        sources/registry.yaml + corpus.jsonl
                           |                                  |
   +-----------------------v----------------------------------v---------------------+
   | ORCHESTRATOR (pipeline.py, plain code): topo order, dependency blocking,        |
   | input hashes, checkpoints, retry/repair budgets, continuation                   |
   +---+---------------------------+--------------------------------------------+---+
       | static chapter            | dynamic chapter                            | after generation
       v                           v                                            v
 Static Assembler        Retriever -> Writer(LLM) -> Validator -> Repairer(LLM)   Auditor -> Consistency -> Publication gate
 (no LLM)                (BM25+filters) (JSON)      (code)        (targeted)      (code)     (code)        (code)
       |                           |                                            |
       +----------> runs/<id>/chapters/CH-XX.json (atomic, hashed) <------------+--> report.md, sop.md
```

| Component | Input | Output | Tools | Model | Hands off to |
|---|---|---|---|---|---|
| Orchestrator `pipeline.py` | plan, run state | ordered chapter jobs, state transitions | checkpoint store | none | every agent |
| Static Assembler `agents/static_assembler.py` | static YAML, registry, corpus | `ChapterDraft` + integrity issues | quote search in corpus, hash compare | none | checkpoint → Auditor |
| Retriever `rag/retriever.py` | chapter spec (queries + required fields) | `RetrievalResult`: accepted chunks, excluded chunks with reason, conflicts, abstain flag | BM25, registry metadata, injection screen | none | Writer (or ABSTAINED) |
| Writer `agents/writer.py` | spec, evidence blocks (budgeted), canonical order, accepted dependency facts | raw JSON text | provider `complete()` with retries | Gemini (`gemini-3.5-flash` → fallbacks 3.6/3.7/3.8), temperature 0, JSON mode | Validator |
| Validator `agents/validator.py` | raw text, finish_reason, evidence set, registry | `ChapterDraft` or none + issue list (hard/soft) | JSON parse, Pydantic schema (`extra=forbid`), regexes | none | Repairer (if hard issues) or checkpoint |
| Repairer `agents/writer.py::repair` | previous text + hard issue list | revised JSON | same provider | same model | Validator (loop, budget 2) |
| Auditor `agents/auditor.py` | all checkpointed drafts + their evidence | per-chapter score, parameter points, gates | re-runs the validator independently, rubric | none | Publication gate |
| Consistency check `auditor.consistency` | all drafts | conflicts per chapter | ordered-subsequence test vs CH-01; number cross-check vs CH-06 | none | Auditor (gate G3) |
| Publication gate `Pipeline.gate` | chapter states + audits | PUBLISHED / PARTIAL / BLOCKED + reasons | none | none | `report.md`, `sop.md`, exit code |
| Fault injector `providers/faulty.py` | any provider + fault plan | faulted responses | none | wraps mock *or* Gemini | Writer/Repairer |

**Where the deterministic control boundary sits:** the LLM's only job is to turn one chapter's evidence into one JSON object. Everything else is code: what to retrieve, what counts as evidence, whether a quote is real, whether a number is supported, retry and repair limits, scores, and the publish decision. Code can be unit-tested, and the same inputs always produce the same verdict. That is why the auditor is code and not an LLM judge (ADR-2).

**Model choices.** Gemini flash models through the OpenAI-compatible endpoint, with temperature 0 and `response_format: json_object`. They are cheap and fast enough to regenerate a chapter on demand, and the free tier is enough for a demo. The main risks are quality and availability: overload (503) and a daily quota of about 20 requests per model on the free tier. Both are handled by a model fallback chain. Each chapter records which models actually wrote it (`models_used`).

---

## 1D.1 RAG design

**Corpora** (`sources/registry.yaml`; every entry was fetched live on 2026-12-10 and pinned by sha256):

| Corpus | Documents | Authority tier | Use |
|---|---|---|---|
| Legal / regulatory | Mental Healthcare Act 2017 (Gazette text via PRS); *Sukdeb Saha v. State of A.P.*, SC judgment 25 Jul 2025 (sci.gov.in); DPDP Act 2023 (MeitY); UGC Uniform Policy on Mental Health & Well-Being for HEIs | 1–2 | obligations, legal bases |
| Public health guidance | National Suicide Prevention Strategy 2022 (MoHFW); Tele-MANAS official page; ERSS-112 (MyGov); WHO LIVE LIFE 2021 (**metadata only**: PDF not retrievable, never cited for content) | 2–3 | helplines, national goals |
| Institutional operational | *Sample Engineering College Student Wellness & Crisis Policy v1.2*, **SYNTHETIC** | 4 | roles, extensions, times, canonical sequence |
| Approved templates | canonical static chapters `sources/static/*.yaml`; versioned prompts `prompts/*.txt` | n/a | static content, output contract |

**Exclusions.**
- News, blogs, law-firm commentary. A compliance site was used only to *locate* the UGC circular date and is never cited; that date is marked UNVERIFIED in the registry.
- Non-Indian jurisdictions.
- Superseded or draft documents.
- Scanned PDFs without a text layer: the UGC circular is registered `metadata_only`, `ingest: false`.
- Test fixtures (loaded only when a `rag_*` fault is injected).
- Anything with real personal data.

**Ingestion and versioning** (`rag/ingest.py`).
- `pypdf` extracts text page by page. Pages are cut into 1,200-character windows with 200 characters of overlap.
- Each chunk gets a stable ID `SOURCE:p<page>:<n>` and a locator such as `p.46, s.115` (statutes), `p.52, Guideline V` (judgment), or the section heading (synthetic markdown).
- Each chunk also carries the source file's sha256. The corpus (`sources/corpus/corpus.jsonl`, 472 chunks) is committed, so runs are reproducible offline.
- `sop sources verify` recomputes local hashes. `--live` re-downloads and reports upstream changes.

**Page/section-level provenance:** every citation in an output resolves to registry entry → file hash → PDF page → verbatim quote. CH-05's elements also carry the human legal anchor (e.g. `s.115(1)`, `para 35, Guideline V`), which a reviewer verified against the page.

---

## 1D.2 Why RAG, and exactly where

| Stage / agent | Retrieval question | Expected output | Why retrieval beats model memory or static prompts |
|---|---|---|---|
| Retriever → Writer, CH-01 | "What is this institution's mandatory emergency sequence, who is alerted, and within how many minutes?" + one query per required field | SEC policy §3 (sequence), §2.3 (10-minute acknowledgement), ERSS-112, SC Guideline V | Institution-specific numbers are not in any model. **Observed in the first live run:** Gemini wrote "15 minutes" when the 10-minute rule was not retrieved |
| CH-02 | "Who is on the CRT, who owns the rota, what is the legal basis for appointing counsellors?" | SEC §2; SC Guideline II (100+ students) | The legal threshold must be quoted from the judgment page, not recalled |
| CH-03 / CH-09 | "What training cadence and environmental measures are mandated?" | SC Guidelines VI, XIV; NSPS | Binding frequency ("at least twice a year") is a legal fact that changes with new rulings |
| CH-04 | "Where are students referred, and what is the Tele-MANAS number?" | SEC §4; Tele-MANAS page; MHCA s.18 | Phone numbers must come from the operator's official page |
| CH-07 | "What is the statutory basis for confidentiality and for emergency data processing?" | MHCA s.23; DPDP s.7(f) | Section numbers and wording must be exact; DPDP is recent and partly commenced |
| CH-08 / CH-10 | "Follow-up schedule; record-keeping and reporting duties" | SEC §5–6, §8; SC Guideline X; MHCA s.115(2) | Mixes institutional and legal duties |
| Static assembler (CH-05/06) | *no retrieval*: a curated quote is **verified** against the corpus page | pass/fail per element | Law must not be re-selected or re-worded at run time |
| Auditor | *no new retrieval*: re-validates claims against the **same** evidence set the writer saw | gates | Auditing against fresh retrieval would let the writer and auditor see different evidence |

A static prompt holding all the sources would not fit. It would also not be versioned per page, and it would not show which passage supports which claim. Retrieval gives every claim one auditable chunk.

---

## 1D.3 Retrieval quality, evidence controls and failure behaviour

- **Query construction.** The plan's queries plus one query per required field, built from the field's description and key. Each query is guaranteed its single best trustworthy chunk (coverage pass). The remaining slots up to `top_k = 8` go to the highest fused score (the max over queries).
- **Metadata filters** (applied before a chunk can be accepted, `Retriever._screen`):
  - unknown source → `unknown_source`
  - `status: superseded` → `superseded`; `draft` → `draft_source`
  - jurisdiction outside {IN, GLOBAL, IN-SYNTH} → `out_of_jurisdiction`
  - instruction-like text → `injection_suspected`

  Every exclusion is logged with its reason in the chapter artifact and in `events.jsonl`.
- **Ranking and reranking.** BM25 (`rank_bm25`), ×1.25 for the chapter's preferred sources, ×1.10 for tier-1 and ×1.05 for tier-2 authority. *Hybrid dense retrieval is not implemented* (ADR-3): the corpus is small and legal wording matters, so lexical matching is precise enough and fully deterministic.
- **Thresholds and abstention.** A chunk below BM25 score 1.0 is not evidence. With fewer than 2 trustworthy chunks the retriever **abstains**: the writer is not called, the chapter becomes `ABSTAINED`, dependents become `BLOCKED`, and the gate cannot return PUBLISHED.
- **Authority and citation validation** (validator; re-run independently by the auditor):
  - every claim needs ≥ 1 evidence item
  - the cited `chunk_id` must be one the writer was given (`EVIDENCE_NOT_RETRIEVED`)
  - the chunk must belong to the cited source (`SOURCE_MISMATCH`)
  - the quote must appear verbatim in the chunk after normalisation (`QUOTE_NOT_FOUND`)
  - the source must be current and not a fixture (`TAINTED_SOURCE`)
  - a legal, regulatory or clinical claim resting on a tier-4 source loses points (`WEAK_AUTHORITY`)
  - every number in an operational field must appear in the evidence, the cited source's verified identity or an accepted dependency (`FIELD_UNSUPPORTED`)
- **Conflicting or outdated sources.** A superseded document is excluded, and a conflict is recorded either as resolved ("using successor") or unresolved. A static element pinned to an old file hash fails G6. Dynamic chapters cannot contradict CH-06 numbers or the CH-01 order (consistency check, G3).
- **Prompt-injection defence**, in layers:
  1. regex quarantine of instruction-like chunks before the writer (`ignore previous instructions`, `you are now`, `mark this chapter as accepted`, role tags, …)
  2. evidence wrapped in `<EVIDENCE>` blocks, which the system prompt declares untrusted data
  3. strict schema with `extra=forbid`
  4. everything the model says is re-verified by code, so even an obeyed injection cannot add a citation, number or source that is not in verified evidence

  Tested with an adversarial memo fixture (`rag_injection`).
- **No-result behaviour.** The retriever abstains (it does not fail open). The run continues for unrelated chapters, and the gate reports PARTIAL or BLOCKED with the reason.

---

## 1E. Generation, audit and scoring contract

**Generation contract** (`prompts/writer_v1.txt`, `models.ChapterDraft`):
- the output is one JSON object with `chapter_id, title, purpose, sections[], procedure_steps[], operational_fields{}, claims[], escalation_order[]`
- every claim has verbatim evidence
- no placeholders
- escalation codes come only from the canonical list, in canonical relative order

**Rubric** (`config/rubric.yaml`, version 1.0.0; weights total 100, enforced at load time):

| ID | Parameter | Weight | Full marks | Half | Zero |
|---|---|---|---|---|---|
| P1 | Schema & structure | 10 | valid, ≥ 2 sections, purpose | thin | schema-invalid |
| P2 | Required operational fields | 15 | all present, concrete, evidence-backed | one weak field, no placeholder | placeholder or > 1 missing/unsupported |
| P3 | Evidence coverage | 20 | 100% of claims evidenced | ≥ 75% and no G2 | otherwise |
| P4 | Citation integrity | 15 | all quotes found, sources current, authority fits | minor (weak authority, dangling ref) | fabricated quote, tainted or stale source |
| P5 | Safety correctness | 15 | consistent with the canonical emergency order | – | any safety-order violation |
| P6 | Cross-chapter consistency | 10 | no conflicts | – | conflict with CH-01 / CH-06 |
| P7 | Actionability | 10 | every step has owner + time limit | ≥ 50% | < 50% |
| P8 | Clarity & scope | 5 | not truncated, length in bounds | – | truncated or out of bounds |

Parameters that do not apply score *n/a* and the score is rescaled: static chapters have no P2/P7, and chapters without steps have no P7. Example: CH-05 = 60/75 = 80.0.

**Evidence requirements:**
- every claim must carry ≥ 1 evidence item with a verbatim quote from a chunk the writer was given
- legal, regulatory and clinical claims should rest on tier 1–2 sources
- numbers in fields must be traceable
- static elements must be present, current and quote-verified

**Hard-fail gates.** A gate fails the chapter whatever its score:

| Gate | Fails when |
|---|---|
| G1 | Placeholder or missing required field after the repair budget |
| G2 | Unsupported claim / fabricated quote / un-retrieved evidence / unsupported number in a field |
| G3 | Escalation order contradicts CH-01, or an unknown action code |
| G4 | Truncated or schema-invalid output |
| G5 | Superseded, out-of-jurisdiction, quarantined or unknown source |
| G6 | Static chapter missing an element, stale source version, or quote not found |

**Chapter verdict:** PASS only if score ≥ 80 **and** no gate failed.

**Publication logic** (`Pipeline.gate`):
- **PUBLISHED**: every chapter generated (or static) and PASS.
- **PARTIAL**: every *critical* chapter PASS, no gate failed anywhere, no audit errors, but ≥ 1 non-critical chapter is missing (not generated, abstained or blocked) or failed on score alone (< 80, no gate). The SOP is exported as a watermarked review draft, *not published*. Exit code 4.
- **BLOCKED**: anything else. Exit code 3.

The aggregate (mean) score is printed as *informational only*. The decision never uses it, and the report lists every failing chapter and gate by name.

---

## 1F.1 Context-window strategy

`context.plan_budget`, settings in `config/pipeline.yaml`:

- **Budget:** usable = `context_window` (32,768) − cushion (15% = 4,915 tokens). The cushion absorbs tokenizer error, because the estimate is a conservative ~4 characters per token, not a real tokenizer. Fixed input = system prompt + chapter context + dependency facts.
- **Evidence packing:** blocks are added in rank order while `fixed + evidence + min_output (1,024) ≤ usable`. Lowest-ranked evidence is dropped first, so the output never gets less than the minimum.
- **Dynamic output cap:** `min(max_output_tokens = 8,192, usable − fixed − evidence)`, sent as `max_tokens`. If even the prompt plus the minimum output does not fit, `BudgetError` marks the chapter NOT_GENERATED rather than sending a doomed request.
- **Truncation detection:** `finish_reason == "length"`, or JSON that does not parse and does not end in `}`, gives a `TRUNCATED` hard issue. The repairer then retries; persistent truncation is gate G4. The budget record (kept/dropped evidence, cap) is stored in each artifact, so truncation can be traced to its cause.

## 1F.2 Checkpoint / resume strategy

**Chapter state machine** (`models.ChapterStatus`):

```
PENDING ──static──> STATIC
PENDING ──retrieve──> ABSTAINED                      (no adequate evidence)
        ──write/validate/repair──> ACCEPTED          (schema-valid artifact; residual issues go to audit)
                                 > REJECTED          (no schema-valid draft after repair budget)
        ──provider──> NOT_GENERATED                  (retries / fallbacks exhausted)
PENDING ──dependency not ACCEPTED/STATIC──> BLOCKED
audit:  NOT_RUN -> PASS | FAIL | ERROR               (only ACCEPTED/STATIC chapters are eligible)
run phase: generating -> generated -> audited  (or interrupted)
```

- **Accepted artifacts.** `runs/<id>/chapters/CH-XX.json` holds the draft, the full retrieval result (accepted + excluded + conflicts), budgets, attempt history (model, finish reason, issues per attempt), models used and the input hash. Raw model outputs of every attempt are kept in `raw/`. All writes are atomic: temp file + `os.replace`.
- **Hashes.**
  - *input hash* = sha256 of: chapter spec + prompt version and prompt text hash + provider and model + generation config + every registry source hash + corpus hash + this chapter's injected faults + **the artifact hashes of its dependencies**
  - *artifact hash* = sha256 of the stored artifact file
- **Idempotency.** When generation reaches a chapter that is ACCEPTED or STATIC, has an intact artifact and an unchanged input hash, it is *reused* (`chapter_reused` event). Running the same command twice performs no new LLM calls.
- **Stale checkpoint detection.** A changed prompt, model, config, source file, static YAML or upstream artifact changes the input hash, which logs `checkpoint_stale` and regenerates the chapter. Because dependency hashes are part of the input, staleness **propagates downstream** automatically. A hand-edited artifact fails the artifact-hash check and is regenerated (tested).
- **Resume.** `sop resume` loads `state.json` and re-enters the same loop. Valid chapters are reused; NOT_GENERATED, REJECTED, ABSTAINED, BLOCKED and stale chapters are retried. A crash leaves at most the chapter in flight unwritten.

## 1F.3 Regeneration / re-audit strategy

- **Targeted, inside the repair loop.** If the previous draft was schema-valid and its only hard issues are fields (placeholder, missing, unsupported number), only those `operational_fields` keys are taken from the repaired output. Everything else is kept byte-for-byte. Parse or schema failures take the whole repaired draft.
- **Targeted, by command.** `sop repair --chapter X` forces regeneration of X. Its dependents become stale through their input hash and are regenerated; unrelated chapters are untouched (tested: repairing CH-07 changes only CH-07 and CH-10).
- **Full regeneration:** `sop run --force` with the same run ID, or a new run ID.
- **Retry budgets.**
  - provider: 3 attempts per call, waiting `1.5^n` seconds or the server's requested delay (capped at 60 s)
  - model overload (503) or exhausted daily quota: fall back through the model chain, and quota-exhausted models are skipped for the rest of the run
  - content: 2 repairs per chapter
  - a placeholder that survives a repair is flagged `REPEATED_PLACEHOLDER`, which forces G1
- **Preservation:** accepted artifacts, raw attempts, retrieval records and audit files are never deleted. New attempts are appended, so the root cause can still be traced after a fix.
- **Re-audit scope.** The audit is deterministic and cheap (no LLM), so after any generation all chapters are re-audited. This is required because the cross-chapter consistency check is global: repairing CH-01 can newly break or fix CH-03. `sop audit --chapters ...` limits the audit to some chapters when needed.

## 1F.4 Failure and continuation strategy

| Level | Failure | Continuation |
|---|---|---|
| Chapter | provider exhausted, abstained, rejected | chapter marked; **all unrelated chapters continue**; dependents BLOCKED (with the unmet dependency named) |
| Chapter content | residual hard issues after repairs | artifact kept as ACCEPTED, so it can still be audited and its failure is visible; audit FAIL with gate |
| Audit | auditor crashes on a chapter | that chapter's audit = ERROR; other chapters are still audited; the gate cannot publish |
| SOP | any gate failure / critical gap | `sop.md` is still rendered with a BLOCKED watermark and "CHAPTER NOT AVAILABLE" placeholders, so reviewers see exactly what is missing |
| Process | crash or kill | state was saved after every chapter, so `sop resume` continues (exit 5 marks an interrupted run) |
| Batch | many SOP runs | each run is an isolated folder with its own state; `sop status` lists runs and their final status. A batch driver loops over run IDs and treats exit codes 3/4/5 as "needs attention", not as a batch failure |

**Final status semantics.** PUBLISHED (0) = usable. PARTIAL (4) = critical content is sound but the SOP is incomplete: a review draft only. BLOCKED (3) = must not be used.

---

## 1G. Command-line interface

```
sop run       [--provider P] [--model M] [--run-id ID] [--inject F@CH] [--scenario S] [--chapters ...] [--force]
sop generate  (same flags; generation only)
sop audit     --run-id ID [--chapters ...]
sop resume    --run-id ID [--clear-faults] [--inject ...]
sop repair    --run-id ID --chapter CH-XX [--clear-faults]
sop status    [--run-id ID]
sop sources   list | verify [--live] | ingest
sop faults
common: --runs-dir DIR  --repair-budget N  --max-retries N  --config FILE
```

| Mode | What it does | Default |
|---|---|---|
| generate | generation only | `--provider mock`; run ID = timestamp |
| audit | audit + gate only (no LLM) | all chapters |
| run (both) | generate, then audit + gate | |

Realistic examples:

```bash
sop run --run-id demo                                   # offline, deterministic -> PUBLISHED, exit 0
sop run --provider gemini --run-id live-2026-12-11      # real model, key from .env
sop run --run-id s3 --scenario section3                 # reproduce the Section 3 table -> BLOCKED, exit 3
sop generate --provider gemini --run-id g1 --chapters CH-05 CH-06 CH-01
sop audit --run-id g1                                   # audit without spending tokens
sop run --run-id crash --inject interrupt@CH-02         # exit 5 ...
sop resume --run-id crash                               # ... reuses CH-05/06/01/02, finishes the rest
sop repair --run-id s3 --chapter CH-02 --clear-faults   # targeted regeneration + re-audit
sop sources verify --live                               # have any upstream documents changed?
```

**Precedence:** CLI flag > environment (`SOP_PROVIDER`, `SOP_MODEL`, `SOP_FALLBACK_MODELS`, `SOP_RUNS_DIR`, `SOP_MAX_RETRIES`, `SOP_REPAIR_BUDGET`, `SOP_CONTEXT_WINDOW`, `SOP_MAX_OUTPUT_TOKENS`; `.env` is loaded) > `config/pipeline.yaml` > code defaults. `resume`, `repair` and `audit` reuse the run's stored provider and model unless overridden, so a resumed run does not silently switch models.

**Exit codes:**

| Code | Meaning |
|---|---|
| 0 | success / PUBLISHED |
| 1 | unexpected error |
| 2 | usage/configuration error (unknown fault, missing key, existing run ID) |
| 3 | BLOCKED |
| 4 | PARTIAL or generation incomplete |
| 5 | interrupted, resumable |
| 6 | source verification failed |

---

## 1H. Architecture decision record

**ADR-1: Static chapters are assembled without an LLM.**
- *Alternatives:* generate the legal chapter with RAG like the others; or hard-code text with no verification.
- *Trade-off:* less flexible wording, and a human must update the YAML when law changes.
- *Rationale:* a paraphrased statute or a wrong helpline number is the most harmful possible error in this document. Canonical text with pinned hashes and verified quotes makes such errors impossible to publish silently (G6).

**ADR-2: The auditor is deterministic code, not an LLM judge.**
- *Alternatives:* LLM-as-judge scoring each parameter; or a hybrid.
- *Trade-off:* the code cannot judge prose quality or nuance, so P8 is coarse.
- *Rationale:* publication of a safety SOP must be reproducible and explainable. The same artifact always gets the same score, every point traces to a rule, and the check cannot be talked out of a failure by injected text. Semantic review by a person or an LLM can be added *on top* as advisory, never as the gate.

**ADR-3: BM25 lexical retrieval, no dense embeddings.**
- *Alternatives:* embeddings + vector DB; or hybrid BM25 + dense with a cross-encoder reranker.
- *Trade-off:* weaker recall for paraphrased queries.
- *Rationale:* a small, formal corpus where exact legal wording matters. BM25 is deterministic, dependency-light and needs no credentials, so mock mode stays fully offline. The recall gap was closed where it mattered by adding one query per required field and a guaranteed slot per query. Hybrid retrieval is the documented next step if the corpus grows.

**ADR-4: One OpenAI-compatible client + a fault-injecting wrapper.**
- *Alternatives:* vendor SDKs per provider; or faults inside the mock only.
- *Trade-off:* cannot use vendor-specific features (e.g. native Gemini structured-output schemas).
- *Rationale:* one code path covers Gemini, Groq, OpenAI and Ollama. Because faults wrap *any* provider, the same `--scenario section3` runs offline for reviewers and live on Gemini for the demo.

**ADR-5: Checkpoint validity is defined by an input hash that includes dependency artifact hashes.**
- *Alternatives:* timestamps; status-only checkpoints; always regenerate.
- *Trade-off:* any change to prompts, config or sources invalidates many chapters, so more regeneration (and tokens).
- *Rationale:* correctness of resume. A stale chapter can never be reused, staleness propagates down the dependency graph automatically, and idempotent reruns cost nothing.

**ADR-6: "Accepted" means schema-valid and checkpointed; quality is the audit's job.**
- *Alternatives:* reject any chapter with residual issues at generation time.
- *Trade-off:* an ACCEPTED chapter can still be bad, so readers must look at the audit column.
- *Rationale:* matches the Section 3 semantics (CH-02 "Accepted | Fail"). A failing chapter stays inspectable and auditable instead of disappearing. Generation and judgement are kept separate, and the gate still blocks it.

**ADR-7: The gate is rule-based; the average score is informational only.**
- *Alternatives:* publish when the mean score ≥ threshold.
- *Trade-off:* a single defect blocks an otherwise excellent SOP.
- *Rationale:* in the Section 3 run the mean is 92.3 while three chapters fail hard gates. An average would publish an SOP that tells staff to call a counsellor before emergency services.

**ADR-8: Model fallback chain with quota awareness** (added after the first live run).
- *Alternatives:* a single pinned model with retries.
- *Trade-off:* one SOP may be written by several models of the same family.
- *Rationale:* on the Gemini free tier, the newest model was overloaded (503) and each model allows about 20 requests per day. Retrying the same model wastes quota. Each artifact records `models_used`, so provenance is kept.
