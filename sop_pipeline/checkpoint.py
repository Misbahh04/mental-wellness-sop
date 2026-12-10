"""Run directory + checkpoint store. All writes are atomic; every event is appended to events.jsonl.

runs/<run_id>/
  state.json            run state machine (per-chapter status, input/artifact hashes)
  chapters/<ID>.json    accepted artifact: draft + retrieval provenance + budget + issues + input hash
  raw/<ID>.attempt<N>.txt  raw model outputs (for root-cause analysis)
  audit/<ID>.json       per-chapter audit result
  report.json / report.md / sop.md
  events.jsonl
"""
from __future__ import annotations

import json
from pathlib import Path

from .models import RunState
from .util import atomic_write_json, atomic_write_text, now_iso, sha256_file


class RunStore:
    def __init__(self, runs_dir: str | Path, run_id: str):
        self.dir = Path(runs_dir) / run_id
        self.run_id = run_id

    def exists(self) -> bool:
        return (self.dir / "state.json").exists()

    def load(self) -> RunState:
        return RunState.model_validate_json((self.dir / "state.json").read_text(encoding="utf-8"))

    def save(self, state: RunState) -> None:
        state.updated = now_iso()
        atomic_write_json(self.dir / "state.json", state.model_dump(mode="json"))

    def event(self, kind: str, **data) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        with open(self.dir / "events.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps({"ts": now_iso(), "event": kind, **data}, ensure_ascii=False, default=str) + "\n")

    def chapter_path(self, cid: str) -> Path:
        return self.dir / "chapters" / f"{cid}.json"

    def write_chapter(self, cid: str, payload: dict) -> tuple[str, str]:
        p = self.chapter_path(cid)
        atomic_write_json(p, payload)
        return str(p.relative_to(self.dir)), sha256_file(p)

    def read_chapter(self, cid: str) -> dict | None:
        p = self.chapter_path(cid)
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None

    def write_raw(self, cid: str, attempt: int, text: str) -> None:
        atomic_write_text(self.dir / "raw" / f"{cid}.attempt{attempt}.txt", text)

    def write_audit(self, cid: str, payload: dict) -> None:
        atomic_write_json(self.dir / "audit" / f"{cid}.json", payload)

    def read_audit(self, cid: str) -> dict | None:
        p = self.dir / "audit" / f"{cid}.json"
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None

    def artifact_intact(self, cid: str, expected_hash: str | None) -> bool:
        p = self.chapter_path(cid)
        return bool(expected_hash) and p.exists() and sha256_file(p) == expected_hash
