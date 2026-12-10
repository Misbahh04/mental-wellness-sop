# Section 3: Failure analysis and engineering review

Scenario (first complete run):

| Chapter | Generation | Audit | Finding |
|---|---|---|---|
| CH-01 | Accepted | Pass | All required fields and evidence checks satisfied |
| CH-02 | Accepted | Fail | Required operational field holds a repeated placeholder after repair |
| CH-03 | Accepted | Pass | Contradicts the emergency sequencing rule in CH-01 |
| CH-04 | Not generated | Not run | Provider timeout exhausted its retry budget |
| CH-05 | Static | Fail | Canonical static source missing a required evidence element |

The scenario can be reproduced offline with `sop run --run-id section3 --scenario section3`. Exit code 3; artifacts in `runs/section3/`. The scores below come from that run.

---

## 3A. Run-state and continuation decisions (≤ 250 words)

**Continues:** CH-06, CH-07, CH-09 and CH-10 do not depend on CH-04, so they are generated and audited normally. A failure in one chapter never stops unrelated chapters.

**Blocked:** CH-08 depends on CH-04 (referral pathways). It is marked BLOCKED with the reason "dependencies unavailable: CH-04". It is not generated from a missing input.

**Eligible for audit:** CH-01, CH-02, CH-03 (ACCEPTED) and CH-05 (STATIC). CH-04 and CH-08 have no artifact, so their audit is NOT_RUN.

**CH-03 is not a pass.** Its own checks are clean, but the global consistency check finds its escalation order `[ENSURE_SAFETY, NOTIFY_COUNSELLOR, CALL_EMERGENCY, …]` puts the counsellor before emergency services. That contradicts CH-01's authoritative order, so gate G3 fails it. The chapter-level "Pass" in the table is overridden by the cross-chapter check.

**Final SOP status: BLOCKED** (exit 3). Two critical chapters fail hard gates: CH-02 (G1) and CH-05 (G6). G3 fails on CH-03. CH-04 and CH-08 are missing. `sop.md` is still rendered, watermarked "NOT FOR OPERATIONAL USE", with explicit "CHAPTER NOT AVAILABLE" blocks.

**Preserve** (all in `runs/<id>/`):
- `state.json` (statuses + input/artifact hashes)
- `chapters/CH-01,02,03,05,06,07,09,10.json`
- `raw/CH-02.attempt1-3.txt`, the placeholder lineage
- `audit/*.json`
- `events.jsonl`, which contains the CH-04 retry/timeout trail
- `report.json` / `report.md`

**Then:** run `sop resume` once the provider recovers. It reuses every valid checkpoint and regenerates CH-04, then CH-08. Fix CH-05's canonical YAML (re-review, `content_version` bump). Run `sop repair --chapter CH-02` and `--chapter CH-03` after their root causes are fixed (3B).

---

## 3B. Root-cause investigation (≤ 250 words)

Order, cheapest and most likely first; each defect has its own trail:

1. **Checkpoint lineage.** Compare each artifact's `input_hash` with current inputs. If they differ, the output is stale: regenerate first.
2. **CH-05 static source.** Diff `sources/static/CH-05.yaml` against `required_evidence` in the plan and the registry: the element was removed or never reviewed in. No model is involved, so this is a content-governance defect. Check who edited it (git blame) and why the review missed it.
3. **CH-02 evidence.** Did retrieval return any chunk containing the field's value? If not, the model could only guess or leave a placeholder. Our first live Gemini run did exactly this: CH-01 invented "15 minutes" because the 10-minute rule was never retrieved. The fix was one query per required field.
4. **CH-02 model responses.** `raw/CH-02.attempt1..3`: did the repairer receive the PLACEHOLDER issue with its path, and ignore it?
5. **Repair instructions and schema.** Is the field described concretely? Is the issue message actionable?
6. **Validators.** Confirm the placeholder regex and the field checks are not false positives (unit tests).
7. **CH-03 prompt and context.** Did the writer receive CH-01's escalation order as an accepted dependency fact? CH-03 depends on CH-01, so it should have. If it did, this is a prompt-adherence failure; if not, an orchestration bug.
8. **CH-04 orchestration.** Read the `provider_exhausted` events and status codes: 503 (overload, so fall back to the next model), quota 429 (switch model), or timeout (raise the timeout or reduce the prompt).

---

## 3C. Scoring and publication decision (≤ 200 words)

Rubric points per parameter (`runs/section3/report.md`):

| Chapter | P1 | P2 | P3 | P4 | P5 | P6 | P7 | P8 | Score | Gate |
|---|---|---|---|---|---|---|---|---|---|---|
| CH-01 | 10 | 15 | 20 | 15 | 15 | 10 | 10 | 5 | **100.0** | – |
| CH-02 | 10 | **0** | 20 | 15 | 15 | 10 | n/a | 5 | **83.3** (75/90) | **G1** placeholder |
| CH-03 | 10 | 15 | 20 | 15 | **0** | **0** | 10 | 5 | **75.0** | **G3** sequencing |
| CH-04 | – | – | – | – | – | – | – | – | not run | not generated |
| CH-05 | 10 | n/a | 20 | **0** | 15 | 10 | n/a | 5 | **80.0** (60/75) | **G6** missing element |

CH-02 scores 83.3, above the 80 pass mark, yet it **fails**: gates override scores. CH-05 is exactly 80 and also fails on its gate.

The informational mean across all audited chapters is **92.3**. Publishing on that average would release an SOP with a placeholder in a critical field, a missing legal element and an instruction to call a counsellor before emergency services. The aggregate is therefore reported but never decides publication.

**Publication status: BLOCKED.** Two critical chapters fail (CH-02, CH-05), three hard gates fail (G1, G3, G6), and CH-04 and CH-08 are missing. The report lists every one by name.

---

## 3D. Metrics across 100 SOP runs to find systemic defects

**What to record:** every run already writes structured `events.jsonl`, `chapters/*.json` (attempt history, models used, budgets, retrieval) and `audit/*.json`. A small loader flattens them into one row per *(run, chapter, attempt, issue)* with these dimensions:
- run ID, date, git SHA
- chapter, field path, issue code, gate
- stage (retrieve / write / validate / repair / audit / static)
- prompt version, model actually used, provider
- source versions (hashes), corpus hash
- repair outcome (fixed on attempt *n* / persisted)
- provider status codes, tokens in/out, evidence kept or dropped, retrieval scores, excluded-chunk reasons

**Metrics and what each reveals:**

| Metric | Cut by | Systemic defect it exposes |
|---|---|---|
| Gate failure rate | chapter × gate | a chapter whose spec, evidence or prompt is structurally weak (e.g. CH-02 G1 in 30% of runs) |
| Issue rate by **field path** | field × model × prompt version | one field the model cannot fill from evidence, which points to a retrieval or spec gap rather than bad luck |
| `FIELD_UNSUPPORTED` / invented-number rate | field × retrieval coverage | missing evidence for a required field (the CH-01 "15 minutes" pattern) |
| Repair success rate and attempts-to-fix | issue code × prompt version | repair instructions that do not work, e.g. placeholders that persist |
| First-pass validity | model × prompt version | regression after a model or prompt change; supports A/B decisions |
| Abstention rate, mean top score, excluded-chunk reasons | chapter × corpus hash | corpus coverage gaps; injection or supersession appearing in new source versions |
| Consistency-conflict rate | chapter pair | dependency facts not passed or ignored (CH-03 vs CH-01) |
| Provider failure rate, fallback usage, 503 vs quota 429, latency | model × hour | capacity planning, choice of primary model |
| Truncation rate, evidence dropped | chapter × context settings | budget too tight for that chapter |
| Static G6 rate | source ID | upstream document churn; review process falling behind |
| Final status distribution | date × git SHA | overall health; the release gate for pipeline changes |

**How to use the data:**
1. Rank by *rate × severity × critical-chapter weight*. Fix structural causes (spec, retrieval queries, prompt, validator) before tuning the model.
2. Every fix gets a regression fault or test (as `FIELD_UNSUPPORTED` was added after the live finding).
3. Rerun the 100-run batch with the mock plus a sampled live subset, and compare against the baseline before merging.
4. Alert when a metric moves more than a set threshold between versions, e.g. first-pass validity drops after a model switch.
5. Track per-model results so a fallback model that degrades quality is caught, not hidden behind availability.
