# Mental Wellness Crisis Response SOP Pipeline

This pipeline generates and audits the **Engineering College Mental Wellness Crisis Response SOP** one chapter at a time:

- **Static chapters** (legal framework, helpline directory) are assembled from verified sources without an LLM.
- **Dynamic chapters** go through Retriever (BM25 RAG with page-level provenance), then Writer (LLM, strict JSON), then Validator (deterministic), then Repairer (targeted, budgeted).
- Every chapter is checkpointed with a hash of its inputs.
- An **Auditor** scores each chapter on a 100-point rubric with hard-fail gates, then checks consistency across chapters.
- A **publication gate** then decides PUBLISHED, PARTIAL or BLOCKED.

A deterministic **mock provider** with fault injection runs the whole pipeline offline, with no credentials. Real runs use one OpenAI-compatible client that works with OpenAI, Groq, Gemini and Ollama.

> All institution-specific content describes a **synthetic** college. No real student, patient or personal data is used.

## Quick start (mock mode, no credentials)

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate    macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
pip install -e .
pytest -q                                   # 65 tests, offline
sop sources verify                          # local source files match pinned sha256
sop run --run-id demo                       # full pipeline -> PUBLISHED, exit 0
sop run --run-id s3 --scenario section3     # reproduces the assessment's Section 3 table -> BLOCKED, exit 3
sop status --run-id s3
```

Outputs are written to `runs/<run-id>/`: `sop.md`, `report.md`, `report.json`, `state.json`, `events.jsonl`, `chapters/`, `audit/` and `raw/`.

## Commands

| Command | Purpose |
|---|---|
| `sop run` | generate + audit + publication gate |
| `sop generate` | generation only |
| `sop audit --run-id X` | audit only (deterministic, no LLM) |
| `sop resume --run-id X [--clear-faults]` | continue a run: valid checkpoints are reused, stale or failed chapters are regenerated |
| `sop repair --run-id X --chapter CH-07` | targeted regeneration of one chapter and its dependents, then re-audit |
| `sop status [--run-id X]` | show a run (or list runs) |
| `sop sources list / verify [--live] / ingest` | source registry and corpus |
| `sop faults` | list injectable faults and scenarios |

Common flags: `--provider mock|openai|groq|gemini|ollama`, `--model`, `--inject FAULT@CH-XX` (repeatable), `--scenario section3|rag|recoverable`, `--runs-dir`, `--repair-budget`, `--max-retries`.

Settings are applied in this order of precedence: CLI flag, then environment variable (`SOP_*`, `.env`), then `config/pipeline.yaml`, then the code default.

**Exit codes**

| Code | Meaning |
|---|---|
| 0 | success / PUBLISHED |
| 1 | unexpected error |
| 2 | usage or configuration error |
| 3 | BLOCKED |
| 4 | PARTIAL, or generation incomplete |
| 5 | interrupted (resumable) |
| 6 | source verification failed |

## Real LLM

```bash
cp .env.example .env      # set GEMINI_API_KEY (free key from Google AI Studio)
sop run --provider gemini --run-id live1                         # gemini-3.5-flash, falls back to 3.6/3.7/3.8 when overloaded or out of quota
sop run --provider gemini --run-id live-s3 --scenario section3   # the same fault injection, applied around the real model
```

A real Gemini run (free tier, interrupted by the daily quota and finished with `sop resume`) is kept in
[examples/live_gemini_run/](examples/README.md): **PUBLISHED**, nine chapters at 100 and CH-09 at 92.5.

## Layout

| Path | Contents |
|---|---|
| `config/` | `chapter_plan.yaml` (10 chapters), `rubric.yaml` (weights total 100, gates), `pipeline.yaml` |
| `sources/` | `registry.yaml` (exact source identity, date, URL, sha256), `raw/` (verified PDFs), `web/` (verified page excerpts), `static/` (canonical static chapters), `institutional/` (SYNTHETIC policy), `corpus/` (page-level chunks), `fixtures/` (adversarial RAG docs, tests only) |
| `prompts/` | versioned writer and repair prompts |
| `sop_pipeline/` | the code: `pipeline.py` orchestrator, `agents/`, `rag/`, `providers/`, `checkpoint.py`, `report.py`, `cli.py` |
| `tests/` | unit + end-to-end tests, one per fault-injection requirement |
| `examples/` | a complete live Gemini run (SOP, report, checkpoints, audits, raw responses) |

## Documentation

| Document | Contents |
|---|---|
| [docs/OPERATOR_MANUAL.md](docs/OPERATOR_MANUAL.md) | setup, live mode, commands, reading results, exit codes, source maintenance, troubleshooting |
| [docs/DEVELOPER_MANUAL.md](docs/DEVELOPER_MANUAL.md) | code map, data flow, invariants, how to extend, test map, known limitations |
| [docs/DESIGN.md](docs/DESIGN.md) | Section 1 answers: chapter plan, static/dynamic, agents, RAG, scoring contract, context/checkpoint/regeneration/continuation, CLI, ADRs |
| [docs/SECTION3.md](docs/SECTION3.md) | Section 3 answers: run-state decisions, root-cause order, scoring and publication, metrics over 100 runs |
| [docs/DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md) | shot list and rehearsed commands for the 2–3 minute demo video |
