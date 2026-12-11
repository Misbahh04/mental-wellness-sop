# Example output: live Gemini run (2026-12-11)

`live_gemini_run/` is a copy of `runs/live2`, a real run against Google Gemini (free tier,
OpenAI-compatible endpoint). Nothing in it was edited by hand.

- Command: `sop run --provider gemini --run-id live2`. The daily free quota ran out after CH-04 on
  2026-12-10 (those chapters were marked NOT_GENERATED, not failed), and the run was finished with
  `sop resume --run-id live2` on 2026-12-11 after the quota reset. The resume reused the six
  checkpointed chapters and generated only CH-07..CH-10.
- Models: gemini-3.5-flash for most chapters; CH-04 fell back to gemini-3.6-flash and CH-07 to
  gemini-3.7-flash (see `models_used` in each `chapters/CH-xx.json`).
- Result: **PUBLISHED**. 9 chapters scored 100; CH-09 scored 92.5 (soft WEAK_AUTHORITY: a
  regulatory-sounding claim rests on the synthetic institutional policy, tier 4).
- Spot check, CH-01 operational fields: emergency number `112`, CRT alert via Control Room
  `ext 2100`, acknowledgement within `10 minutes` (the same field Gemini got wrong as "15" in an
  earlier run, before per-field retrieval and the FIELD_UNSUPPORTED number check were added).

Files: `sop.md` (the assembled SOP), `report.md` / `report.json` (scores, gates, publication
status), `state.json` (run state machine), `chapters/` (accepted artifacts with input hashes),
`audit/` (per-chapter rubric results), `raw/` (raw model responses), `events.jsonl` (event log).
All institutional data is SYNTHETIC.
