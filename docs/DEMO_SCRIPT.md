# Demo video script (2–3 minutes)

Everything below runs offline with the mock provider, so it works without an API key or internet.
Each command and output in this script was rehearsed on 2026-12-11; the outputs shown are the real ones.

## Before recording

```bash
cd mental-wellness-sop
.venv\Scripts\activate            # Windows (macOS/Linux: source .venv/bin/activate)
set PYTHONIOENCODING=utf-8        # Windows only, so box characters print correctly
rm -rf runs/demo runs/s3 runs/crash   # (PowerShell: Remove-Item -Recurse runs\demo, runs\s3, runs\crash)
```

- Make the terminal font large (at least 16 pt) and maximise the window.
- Have `docs/DESIGN.md` and `examples/live_gemini_run/report.md` open in an editor tab.
- Run `pytest -q` once before recording, so the cached run during the take is fast.

## Shot list

| Time | Show | Say (roughly) |
|---|---|---|
| 0:00–0:15 | README on GitHub | "This pipeline generates and audits a 10-chapter Mental Wellness Crisis Response SOP for an engineering college. Legal and helpline chapters are assembled from verified sources with no LLM; the rest are written by an LLM from retrieved evidence, then validated, scored and gated." |
| 0:15–0:30 | `pytest -q` → `65 passed` | "65 tests, including one for each of the 13 fault-injection requirements." |
| 0:30–0:45 | `sop sources verify` → 10 `OK` lines | "Every source is pinned by sha256: the Mental Healthcare Act, the 2025 Supreme Court guidelines, DPDP, the suicide prevention strategy, Tele-MANAS and 112. The institution policy is synthetic." |
| 0:45–1:05 | `sop run --run-id demo` → table, `PUBLICATION: PUBLISHED` | "A full mock run: retrieve, write, validate, repair, audit against a 100-point rubric, then the publication gate. All ten chapters pass." |
| 1:05–1:45 | `sop run --run-id s3 --scenario section3` | "Now the Section 3 scenario. CH-02 scores 83 — above the pass mark — but fails the placeholder gate. CH-03 contradicts the emergency order in CH-01. CH-04 timed out after three attempts, so CH-08, which depends on it, is blocked, but unrelated chapters 7, 9 and 10 still finished. CH-05's static source is missing an element. The average is over 90, but the SOP is BLOCKED with exit code 3: an average never hides a gate." |
| 1:45–2:00 | `sop repair --run-id s3 --chapter CH-04 --clear-faults` | "Targeted repair: only CH-04 is regenerated, and its dependent CH-08 is now unblocked. The other failures are still reported." |
| 2:00–2:20 | `sop run --run-id crash --inject interrupt@CH-02` (exit 5), then `sop resume --run-id crash` | "A simulated crash after CH-02. Resume reuses the four checkpointed chapters by their input hashes and finishes the run." Optionally: `grep chapter_reused runs/crash/events.jsonl`. |
| 2:20–2:45 | `examples/live_gemini_run/report.md` | "Here is a real run on Gemini's free tier. It hit the daily quota after four chapters, finished with resume the next day, and published. In an earlier live run Gemini wrote a 15-minute response time where the policy says 10; that is why every number in a field must now appear in the retrieved evidence." |
| 2:45–3:00 | `docs/` folder | "Design answers, operator and developer manuals, and full AI transcripts are in the repo. Thanks." |

## Commands only (copy-paste order)

```bash
pytest -q
sop sources verify
sop run --run-id demo
sop run --run-id s3 --scenario section3
sop repair --run-id s3 --chapter CH-04 --clear-faults
sop run --run-id crash --inject interrupt@CH-02
sop resume --run-id crash
```

Expected exit codes: 0, 0, 0, 3, 3, 5, 0. If `sop` is not on PATH, use `python -m sop_pipeline`.

## Optional extras (if time allows)

- `sop run --run-id rag --scenario rag`: superseded, out-of-jurisdiction and injected documents excluded; CH-07 abstains → PARTIAL (exit 4).
- `sop status --run-id s3`: shows the saved state without re-running.
