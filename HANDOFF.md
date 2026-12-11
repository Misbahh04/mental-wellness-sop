# Handoff from the planning session (2026-12-10)

Read ASSESSMENT_BRIEF.md first: it is the real task, copied from the Google Form.
MASTER_ENGINEERING_PROMPT.txt is the user's earlier spec. It describes a crisis-triage chatbot, which is NOT the task. Reuse its good ideas only (mock provider, sources, audit log, safety rules).

## What we're building
A pipeline that GENERATES and AUDITS the "Engineering College Mental Wellness Crisis Response SOP", chapter by chapter.

- chapter_plan.yaml (~10 chapters, with IDs, dependencies and order). STATIC chapters (legal framework, helplines) are assembled from verified sources with no LLM. DYNAMIC chapters are written by the LLM using RAG.
- Dynamic chapter flow: Retriever (RAG with page/section provenance) -> Writer (strict JSON chapter schema) -> Validator (code checks: schema, placeholders, claim-evidence links, truncation) -> Repairer (targeted fix, with a retry budget).
- Checkpoint per chapter: artifact plus a sha256 of its inputs (prompt version, source versions, spec). Supports resume, idempotency and stale-checkpoint detection.
- Auditor: 100-point rubric with hard-fail gates. Then a cross-chapter consistency check (e.g. emergency sequencing in CH-01). Then a publication gate (PUBLISHED / BLOCKED / PARTIAL) with per-chapter scores, never only an average.
- The mock provider is deterministic and can inject faults (e.g. --inject timeout@CH-04, truncated_json@CH-02) so that all 13 fault-injection items on form page 3 can be tested and demoed offline. It should be able to reproduce the Section 3 scenario (CH-01..CH-05).
- CLI: sop generate | audit | run | resume | repair --chapter X | status | sources, with documented exit codes.
- Retrieval: BM25 by default (light, deterministic). Embeddings optional. One OpenAI-compatible provider class (works with OpenAI, Groq, Gemini's OpenAI-compatible endpoint, Ollama).
- Sources: verify each one live (Mental Healthcare Act 2017, National Suicide Prevention Strategy 2022, DPDP Act 2023, Tele-MANAS, UGC guidance, Supreme Court 2025 student mental-health guidelines, WHO LIVE LIFE). Record exact section, page and URL. Never cite from memory; mark anything unverified. The institutional policy is clearly marked SYNTHETIC.

## Decisions by the user
- Public GitHub repo under Misbahh04, plus a GitHub release for the ZIP link: YES.
- The user records the 2–3 min demo video; Claude writes the script and commands: YES.
- Build in D:\projects\mental-wellness-sop: YES.
- LLM provider for the live demo: NOT CHOSEN YET (ask).
- No Claude Co-Authored-By trailer in commits.

## Plan
- Dec 10: sources, chapter plan, rubric, models, mock provider, git init.
- Dec 11: agents, validator, repairer, checkpoint/resume, auditor, gate, full mock run.
- Dec 12: fault-injection tests, real LLM provider, consistency check.
- Dec 13: manuals, design doc (answers to Section 1), Section 3 answers, clean-install check, demo script.
- Dec 14: video, repo/ZIP/SHA, transcript export, fill the form.

## Form state
Pages 1–4 hold temporary "TBD" / example.com placeholders, and one page-3 checkbox (malformed JSON) is ticked. DO NOT SUBMIT. Page 1 has real candidate details. AI tools, transcript and chat-link fields are still to be done.
