# Operator manual

This manual is for the person who **runs** the pipeline, reads its results and decides what happens next. For the internals, see `DEVELOPER_MANUAL.md`; for the design rationale, see `DESIGN.md`.

> **Safety notice.** The output is a *draft* SOP for a **synthetic** engineering college. It is not clinical or legal advice. Before any real use, the institution's counsellors, medical officer and legal counsel must review it, and every synthetic contact (campus extensions, roles) must be replaced with verified real ones. National numbers (112, Tele-MANAS 14416 / 1-800-891-4416) were verified on 2026-12-10. Re-verify them before use.

## 1. Setup from a clean checkout or ZIP

Requirements: Python 3.11+ (tested on 3.12.3) and git. No API key is needed for mock mode.

**Windows (PowerShell)**

```powershell
cd mental-wellness-sop
py -3.12 -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m pip install -e .
pytest -q
sop sources verify
sop run --run-id demo
```

**macOS / Linux**

```bash
cd mental-wellness-sop
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt && pip install -e .
pytest -q && sop sources verify && sop run --run-id demo
```

Expected: `65 passed`; 10 `OK` lines from `sources verify`; the run prints a chapter table ending in `PUBLICATION: PUBLISHED`, with exit code 0.

If the `sop` command is not found, use `python -m sop_pipeline` instead (for example `python -m sop_pipeline run --run-id demo`).

## 2. Live mode (Gemini)

1. Create a key in Google AI Studio.
2. `copy .env.example .env` (Windows) or `cp .env.example .env`.
3. Put the key after `GEMINI_API_KEY=` and save.
4. `sop run --provider gemini --run-id live1`

The default model is `gemini-3.5-flash`. If it is overloaded (HTTP 503) or its daily quota is used up, the pipeline falls back to `gemini-3.6-flash`, `gemini-3.7-flash` and then `gemini-3.8-flash`. To change this, set `SOP_MODEL` / `SOP_FALLBACK_MODELS` in `.env` or pass `--model`.

**Free-tier budget.** A full run needs about 8 writer calls plus any repairs. The free tier allows about 20 requests per model per day, resetting around 13:30 IST (midnight US Pacific). If every model is out of quota, the affected chapters become `NOT_GENERATED` and the run ends PARTIAL or BLOCKED. Run `sop resume --run-id <id>` after the reset; finished chapters are reused and cost nothing.

Other providers use the same client: `--provider groq | openai | ollama` with `GROQ_API_KEY` / `OPENAI_API_KEY` (Ollama needs a local server and no key).

## 3. Everyday commands

| Goal | Command |
|---|---|
| Full pipeline | `sop run --run-id <id> [--provider gemini]` |
| Generate only | `sop generate --run-id <id>` |
| Audit only (free, no LLM) | `sop audit --run-id <id>` |
| Continue after a crash or failure | `sop resume --run-id <id>` |
| Regenerate one chapter (+ its dependents) | `sop repair --run-id <id> --chapter CH-02` |
| See a run / list runs | `sop status --run-id <id>` / `sop status` |
| Check source files | `sop sources verify` (local hashes) / `sop sources verify --live` (upstream changes) |
| List sources | `sop sources list` |
| List fault-injection options | `sop faults` |

Run IDs must be new for `run`/`generate`. Use `--force` to overwrite an existing run, or `resume` to continue it.

## 4. Reading the results

Everything for a run is in `runs/<run-id>/`:

| File | What to look at |
|---|---|
| `report.md` | **Start here.** Publication decision and reasons, the chapter table (generation status, audit, score, gates), parameter points, and every hard finding |
| `sop.md` | The SOP document. Banner shows PUBLISHED / PARTIAL / BLOCKED; failing chapters are flagged inline; missing chapters show "CHAPTER NOT AVAILABLE" |
| `state.json` | Machine-readable run state (statuses, hashes) |
| `chapters/CH-XX.json` | The chapter artifact: draft, retrieved evidence, *excluded* evidence with reasons, budgets, every attempt's issues, models used |
| `audit/CH-XX.json` | Score breakdown, gates, issues |
| `raw/CH-XX.attemptN.txt` | Exactly what the model returned on each attempt |
| `events.jsonl` | Timeline: retrievals, repairs, provider failures, reuse, stale checkpoints, publication |

**Status meanings**

- **Generation status:**
  - ACCEPTED: schema-valid draft stored. It may still fail audit.
  - STATIC: assembled from canonical content.
  - NOT_GENERATED: provider failure after retries and fallbacks.
  - ABSTAINED: not enough trustworthy evidence, so the model was not asked.
  - REJECTED: no valid JSON after repairs.
  - BLOCKED: a chapter it depends on is missing.
- **Audit:** PASS (score ≥ 80 and no gate failed), FAIL, ERROR (the auditor crashed on this chapter; other chapters were still audited), NOT_RUN.
- **Publication:**
  - **PUBLISHED** (exit 0): usable after human review.
  - **PARTIAL** (exit 4): critical chapters are sound but something non-critical is missing. Review draft only.
  - **BLOCKED** (exit 3): do not use.

  The "aggregate score" in the report is informational only; it never decides publication.

**Gates**

| Gate | What failed | What to do |
|---|---|---|
| G1 | Placeholder / missing field | Check the chapter's evidence for that field, then `sop repair` |
| G2 | Unsupported claim, invented quote or number | Same: see 3B in `SECTION3.md` |
| G3 | Contradicts the CH-01 emergency order | Repair the contradicting chapter |
| G4 | Truncated output | Raise `SOP_MAX_OUTPUT_TOKENS` or reduce evidence |
| G5 | Cites an excluded source | Repair |
| G6 | Static chapter integrity | Fix `sources/static/CH-0X.yaml` (section 6) |

## 5. Exit codes (for scripts and CI)

| Code | Meaning | Typical action |
|---|---|---|
| 0 | success / PUBLISHED | – |
| 1 | unexpected error | read the traceback; report a bug |
| 2 | usage/config error (unknown fault, missing key, run ID exists) | fix the command or `.env` |
| 3 | BLOCKED | read `report.md`, repair |
| 4 | PARTIAL / generation incomplete | `sop resume` later, or repair |
| 5 | interrupted | `sop resume --run-id <id>` |
| 6 | source verification failed | re-ingest / re-review sources |

## 6. Maintaining sources

- **Routine:** `sop sources verify --live` weekly. "CHANGED upstream" means the official document changed.
- **When a source changes:**
  1. Download the new file into `sources/raw/`.
  2. Update `sha256` (and date) in `sources/registry.yaml`.
  3. `sop sources ingest`.
  4. For every element of `sources/static/CH-05.yaml` / `CH-06.yaml` that cites the source, re-read the page, then update `quote`, `page` and `source_sha256`.
  5. Bump `content_version` and the review record.

  Until this is done, CH-05/CH-06 fail gate G6 on purpose.
- **Adding a source:** add a registry entry with exact title, issuer, date, URL, local file and hash, then ingest. Never add news, blogs or other secondary commentary as citable sources.

## 7. Demonstrating failure handling (offline)

| Command | Shows |
|---|---|
| `sop run --run-id s3 --scenario section3` | the assessment's Section 3 table → BLOCKED |
| `sop run --run-id rag --scenario rag` | superseded / out-of-jurisdiction / injected documents excluded; no-evidence abstention → PARTIAL |
| `sop run --run-id rec --scenario recoverable` | malformed JSON, truncation, transient placeholder and timeout all recovered → PUBLISHED |
| `sop run --run-id crash --inject interrupt@CH-02` then `sop resume --run-id crash` | crash + resume with checkpoint reuse |
| `sop repair --run-id s3 --chapter CH-04 --clear-faults` | targeted regeneration after the provider "recovers"; CH-08 is unblocked |

Any single fault can be injected with `--inject NAME@CH-XX`; `sop faults` lists them all. Faults also work with `--provider gemini`.

## 8. Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `GEMINI_API_KEY is not set` (exit 2) | `.env` missing or not saved | section 2 |
| Chapters NOT_GENERATED with `HTTP 429 quota exhausted` | daily free-tier quota | wait for the reset, then `sop resume` |
| `HTTP 503` in events | model overloaded | handled by fallback; if all fail, resume later |
| `run X already exists` (exit 2) | run ID reused | new ID, `--force`, or `sop resume` |
| `sha256 MISMATCH` in `sources verify` | a source file was changed locally | restore it from git, or follow section 6 |
| Garbled characters in a Windows console | console code page | the CLI forces UTF-8; use Windows Terminal if needed |
