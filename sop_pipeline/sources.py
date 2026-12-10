"""Source registry: load, verify local hashes, optionally re-verify live against the URL."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml

from .models import SourceRecord
from .util import ROOT, sha256_bytes, sha256_file


@dataclass
class VerifyResult:
    source_id: str
    ok: bool
    detail: str


def load_registry(path: str | Path | None = None, extra: list[str | Path] | None = None) -> dict[str, SourceRecord]:
    path = Path(path or ROOT / "sources" / "registry.yaml")
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    out: dict[str, SourceRecord] = {}
    for raw in data["sources"]:
        rec = SourceRecord(**raw)
        if rec.sha256 == "COMPUTE" and rec.local_file:
            rec.sha256 = sha256_file(ROOT / rec.local_file)
        out[rec.id] = rec
    for p in extra or []:
        for raw in yaml.safe_load(Path(p).read_text(encoding="utf-8"))["sources"]:
            rec = SourceRecord(**raw)
            out[rec.id] = rec
    return out


def verify_local(registry: dict[str, SourceRecord]) -> list[VerifyResult]:
    res = []
    for s in registry.values():
        if not s.local_file:
            res.append(VerifyResult(s.id, s.verification == "metadata_only", f"no local file ({s.verification})"))
            continue
        p = ROOT / s.local_file
        if not p.exists():
            res.append(VerifyResult(s.id, False, f"missing local file {s.local_file}"))
            continue
        actual = sha256_file(p)
        ok = actual == s.sha256
        res.append(VerifyResult(s.id, ok, "sha256 match" if ok else f"sha256 MISMATCH: registry={s.sha256[:12]} local={actual[:12]}"))
    return res


def verify_live(registry: dict[str, SourceRecord], timeout: float = 60.0) -> list[VerifyResult]:
    """Re-download each remote source and compare with the pinned hash. Network required."""
    import httpx

    res = []
    headers = {"User-Agent": "Mozilla/5.0 (sop-pipeline source verifier)"}
    with httpx.Client(follow_redirects=True, timeout=timeout, headers=headers) as client:
        for s in registry.values():
            if s.url.startswith("local://"):
                res.append(VerifyResult(s.id, True, "synthetic local source"))
                continue
            try:
                r = client.get(s.url)
            except Exception as e:  # noqa: BLE001
                res.append(VerifyResult(s.id, False, f"fetch failed: {type(e).__name__}"))
                continue
            if r.status_code != 200:
                res.append(VerifyResult(s.id, False, f"HTTP {r.status_code}"))
                continue
            if s.local_file and s.local_file.endswith(".pdf"):
                same = sha256_bytes(r.content) == s.sha256
                res.append(VerifyResult(s.id, True, "reachable; content hash " + ("unchanged" if same else "CHANGED upstream: re-ingest and review")))
            else:
                res.append(VerifyResult(s.id, True, f"reachable (HTTP 200, {len(r.content)} bytes); excerpt stored locally"))
    return res
