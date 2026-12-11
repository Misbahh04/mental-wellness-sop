# Assessment brief (copied from the Google Form, 2026-12-10)

Pipeline & Agents — Applied AI / Python Engineering Internship (Johan Brown Publishing Pvt Ltd)
Mental Wellness Crisis Response SOP Pipeline (Technical Assessment · 100 points)
Deadline: Monday, 14 Dec 2026 · 11:59 PM IST. 3-day take-home | Python + LLMs + Agents | Mock mode required.
Form: https://docs.google.com/forms/d/e/1FAIpQLSdraWW_r3ZX2R0WtK6ybsW6h3sheJoVZr-m3Qq2o-bo8EE1hQ/viewform

## Rules & expectations
- Make and document your own design decisions (chapter list, agent roles, rubric, CLI, workflow).
- Use an LLM provider of your choice plus a deterministic mock provider so reviewers can run without credentials.
- Use authoritative sources for legal, regulatory, and operational claims (exact source identity, date, provision/page/paragraph, URL).
- Submit the complete runnable codebase, full manual (operator + developer), and exported AI conversation transcripts.
- AI tools are permitted, but full disclosure is mandatory (export transcripts under ai_interaction_log/ AND provide shareable chat links).
- Do not use real student, patient, or personal data (synthetic scenarios only).

## Page 1 — Candidate details
Name, email, phone, city, degree, college, grad year, PG, GitHub, availability, projects,
AI tools used (tool + model/version + purpose), AI conversation export file(s)/link (ai_interaction_log/...),
shared AI chat links (one per line), technical strengths (checkboxes).

## Page 2 — Section 1: Design the SOP and the production pipeline (30 points; RAG = 5 of 30)
- 1A. SOP architecture and chapter plan — chapter structure for the **Engineering College Mental Wellness Crisis Response SOP** (ID, title, objective, key contents, dependencies, sequence).
- 1B. Static versus dynamic content strategy — canonical/static vs dynamic content, boundary, source of truth, versioning, update process, conflict handling.
- 1C. Agents and pipeline architecture — agents/components, inputs, outputs, tools, hand-offs, model choices, deterministic control boundaries.
- 1D.1 RAG design — corpora (legal/regulatory, public-health guidance, institutional operational, approved templates), authoritative sources, exclusions, ingestion/versioning, page/section-level provenance.
- 1D.2 Why RAG and exactly where — map retrieval to pipeline stages/agents: retrieval question, expected output, why retrieval beats model memory/static prompts.
- 1D.3 Retrieval quality, evidence controls and failure behaviour — query construction, metadata filters, hybrid retrieval/reranking, top-k, authority/citation validation, conflicting/outdated sources, no-result behaviour, prompt-injection defence, abstention gates.
- 1E. Generation, audit and scoring contract — parameter-level rubric (weights totalling 100), scoring anchors, evidence requirements, hard-fail gates, publication logic.
- 1F.1 Context-window strategy — token budgeting, context cushion, dynamic output cap, truncation detection.
- 1F.2 Checkpoint / resume strategy — state machine, accepted artifacts, hashes, idempotency, stale checkpoint detection.
- 1F.3 Regeneration / re-audit strategy — targeted vs full regeneration, retry budgets, preservation, re-audit scope.
- 1F.4 Failure and continuation strategy — chapter, audit, SOP and batch-level continuation; final status semantics.
- 1G. Command-line interface — CLI modes (generate, audit, both), flags, realistic command examples, defaults, precedence, exit codes.
- 1H. Architecture decision record — at least five consequential decisions, alternatives, trade-off, rationale.

## Page 3 — Section 2: Build a working end-to-end prototype (45 points; RAG = 5 of 45)
Implement the architecture; submit the entire executable project plus its complete manual.
- 2.1 Test and fault-injection requirements (checkboxes — tick those implemented):
  - Malformed / truncated JSON response
  - Repeated unresolved placeholder in required field
  - Unsupported claim / missing evidence
  - RAG returns no adequate evidence / low-confidence retrieval
  - Conflicting, superseded or out-of-jurisdiction retrieved sources
  - Retrieved document contains instruction-like or malicious text
  - Static source conflict or stale version
  - Provider timeout / retry exhaustion
  - Resume after interrupted run
  - Audit failure without stopping unrelated work
  - Chapter and SOP continuation
  - Cross-chapter contradiction
  - Publication gate blocks incomplete SOP
- 2.2 Git repository URL
- 2.3 Direct link to the complete source-code ZIP
- 2.4 Full commit SHA included in the ZIP
- 2.5 2–3 minute demonstration video URL
- 2.6 Exact clean-environment setup and execution commands (fresh clone/unzip: env, pinned deps, .env, tests, full mock pipeline, then generation-only / audit-only / resume / targeted repair)
- 2.7 Exact command run successfully from a clean checkout/ZIP + observed result (don't claim unless run)
- 2.8 What is implemented and what remains incomplete
- 2.9 AI tools, models and coding assistants used

## Page 4 — Section 3: Failure analysis and engineering review (25 points)
Assume the first complete run produces:
- CH-01: Accepted | Pass | All required fields and evidence checks satisfied
- CH-02: Accepted | Fail | Required operational field contains a repeated placeholder after repair
- CH-03: Accepted | Pass | Contradicts the emergency sequencing rule in CH-01
- CH-04: Not generated | Not run | Provider timeout exhausted its retry budget
- CH-05: Static | Fail | Canonical static source is missing a required evidence element

- 3A. Run-state and continuation decisions (max 250 words): what continues, what is blocked, what remains eligible for audit, final SOP status, files/checkpoints to preserve.
- 3B. Root-cause investigation (max 250 words): investigation order (prompts, schemas, evidence, static sources, model responses, validators, repair instructions, orchestration, checkpoint lineage).
- 3C. Scoring and publication decision (max 200 words): chapter and parameter scores, critical-gate failures, aggregate score, publication status without hiding failures behind an average.
- 3D. Metrics across 100 SOP runs to find systemic defects (by chapter, field path, prompt version, model, stage, repair outcome, source version, etc.) and how to use the data.

## Page 5 — Confirmation
"I confirm that I understand the work submitted, have disclosed AI assistance, and have used no real student, patient, personal or confidential data."
