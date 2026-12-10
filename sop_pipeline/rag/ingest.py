"""Ingest registry sources into a page-level chunk corpus (JSONL) with provenance.

Each chunk keeps source_id, PDF page number, a locator, and the source file hash, so every
citation can be traced to an exact page of an exact file version.
"""
from __future__ import annotations

import json
import logging
import re
from pathlib import Path

from ..models import Chunk, SourceRecord
from ..util import ROOT, atomic_write_text

logging.getLogger("pypdf").setLevel(logging.ERROR)

CHUNK_CHARS = 1200
OVERLAP = 200
SECTION_RE = re.compile(r"(?:^|\s)(\d{1,3})\.\s*(?:\(1\))?\s+[A-Z]")
GUIDELINE_RE = re.compile(r"(?:^|\n)\s*((?:X{0,1})(?:IX|IV|V?I{0,3}|XV|XIV|X{1,2}I{0,3}))\.\s+All")


def _windows(text: str) -> list[str]:
    text = re.sub(r"[ \t]+", " ", text).strip()
    if len(text) <= CHUNK_CHARS:
        return [text] if text else []
    out, i = [], 0
    while i < len(text):
        out.append(text[i : i + CHUNK_CHARS])
        if i + CHUNK_CHARS >= len(text):
            break
        i += CHUNK_CHARS - OVERLAP
    return out


def _hint(text: str, doc_type: str) -> str:
    g = GUIDELINE_RE.search(text)
    if g and g.group(1):
        return f", Guideline {g.group(1)}"
    m = SECTION_RE.search(text)
    if not m:
        return ""
    prefix = {"statute": "s.", "judgment": "para "}.get(doc_type, "item ")
    return f", {prefix}{m.group(1)}"


def _pages(path: Path) -> list[tuple[int | None, str]]:
    if path.suffix.lower() == ".pdf":
        from pypdf import PdfReader

        r = PdfReader(str(path))
        return [(i + 1, p.extract_text() or "") for i, p in enumerate(r.pages)]
    text = path.read_text(encoding="utf-8")
    if path.suffix.lower() == ".md":  # split markdown by "## Section" headings, keep the heading as locator
        parts = re.split(r"(?m)^## ", text)
        return [(None, ("## " + p) if i else p) for i, p in enumerate(parts) if p.strip()]
    return [(None, text)]


def ingest_source(src: SourceRecord) -> list[Chunk]:
    if not src.ingest or not src.local_file:
        return []
    chunks: list[Chunk] = []
    for page, text in _pages(ROOT / src.local_file):
        for j, win in enumerate(_windows(text)):
            if len(win) < 40:
                continue
            if page is not None:
                loc = f"p.{page}{_hint(win, src.doc_type)}"
                cid = f"{src.id}:p{page}:{j}"
            else:
                head = win.split("\n", 1)[0].lstrip("# ").strip()[:60]
                loc = head or "full text"
                cid = f"{src.id}:{len(chunks)}"
            chunks.append(Chunk(chunk_id=cid, source_id=src.id, page=page, locator=loc, text=win, source_sha256=src.sha256))
    return chunks


def build_corpus(registry: dict[str, SourceRecord], out: Path | None = None) -> Path:
    out = out or ROOT / "sources" / "corpus" / "corpus.jsonl"
    lines = []
    for src in registry.values():
        for c in ingest_source(src):
            lines.append(json.dumps(c.model_dump(), ensure_ascii=False))
    atomic_write_text(out, "\n".join(lines) + "\n")
    return out


def load_corpus(path: Path | None = None) -> list[Chunk]:
    path = path or ROOT / "sources" / "corpus" / "corpus.jsonl"
    return [Chunk(**json.loads(l)) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]
