"""Command-line interface. Run `sop --help` or `python -m sop_pipeline --help`.

Exit codes: 0 success / PUBLISHED, 1 unexpected error, 2 usage or configuration error, 3 BLOCKED,
4 PARTIAL or generation incomplete, 5 interrupted (resumable), 6 source verification failed.
"""
from __future__ import annotations

import argparse
import sys
from datetime import datetime
from pathlib import Path

from .checkpoint import RunStore
from .config import load_config
from .faults import KNOWN, SCENARIOS, FaultPlan
from .models import ChapterStatus
from .pipeline import Pipeline, SimulatedInterrupt
from .providers.base import ProviderError
from .util import ROOT

EXIT = {"PUBLISHED": 0, "PARTIAL": 4, "BLOCKED": 3}


def make_provider(name: str, model: str | None, faults: FaultPlan):
    from .providers.faulty import FaultInjectingProvider
    if name == "mock":
        from .providers.mock import MockProvider
        inner = MockProvider()
    else:
        from .providers.openai_compat import OpenAICompatProvider
        inner = OpenAICompatProvider(name, model)
    return FaultInjectingProvider(inner, faults)


def _faults(args, stored: list[str] | None = None) -> FaultPlan:
    specs = list(stored or [])
    if getattr(args, "clear_faults", False):
        specs = []
    elif stored is not None:
        specs = [s for s in specs if not s.startswith("interrupt")]  # a resumed run must not crash again
    specs += args.inject or []
    if getattr(args, "scenario", None):
        specs.append(f"scenario:{args.scenario}")
    return FaultPlan(specs)


def _pipeline(args, cfg, faults, provider_name=None, model=None) -> Pipeline:
    runs_dir = ROOT / cfg["runs_dir"] if not Path(cfg["runs_dir"]).is_absolute() else Path(cfg["runs_dir"])
    run_id = args.run_id or datetime.now().strftime("run-%Y%m%d-%H%M%S")
    provider = make_provider(provider_name or cfg["provider"], model or cfg.get("model"), faults)
    return Pipeline(cfg, provider, faults, RunStore(runs_dir, run_id))


def _print_status(p: Pipeline) -> None:
    st = p.store.load()
    print(f"run {st.run_id} | phase {st.phase} | {st.provider}/{st.model} | faults: {', '.join(st.faults) or 'none'}")
    print(f"{'chapter':8} {'kind':8} {'generation':14} {'audit':8} {'score':>6}  gates / note")
    for spec in sorted(p.plan.chapters, key=lambda c: c.sequence):
        cs = st.chapters[spec.id]
        extra = ", ".join(cs.gates_failed) or cs.note
        print(f"{spec.id:8} {spec.kind:8} {cs.status.value:14} {cs.audit.value:8} {'' if cs.score is None else cs.score:>6}  {extra}")
    if st.publication:
        print(f"PUBLICATION: {st.publication['status']}")
        for r in st.publication["reasons"]:
            print(f"  - {r}")
    print(f"artifacts: {p.store.dir}")


def cmd_generate(args, cfg, audit_after: bool) -> int:
    faults = _faults(args)
    p = _pipeline(args, cfg, faults)
    if p.store.exists() and not args.force:
        print(f"run {p.store.run_id} already exists: use `sop resume --run-id {p.store.run_id}` or --force", file=sys.stderr)
        return 2
    try:
        st = p.generate(only=args.chapters)
    except SimulatedInterrupt as e:
        print(f"INTERRUPTED: {e}. Resume with: sop resume --run-id {p.store.run_id}")
        return 5
    if audit_after:
        st = p.audit()
        _print_status(p)
        return EXIT[st.publication["status"]]
    _print_status(p)
    return 0 if all(c.status in (ChapterStatus.ACCEPTED, ChapterStatus.STATIC) for c in st.chapters.values()) else 4


def _existing(args, cfg, override_faults=True) -> Pipeline | None:
    runs_dir = ROOT / cfg["runs_dir"] if not Path(cfg["runs_dir"]).is_absolute() else Path(cfg["runs_dir"])
    store = RunStore(runs_dir, args.run_id)
    if not store.exists():
        print(f"no run {args.run_id} in {runs_dir}", file=sys.stderr)
        return None
    st = store.load()
    faults = _faults(args, st.faults)
    prov = args.provider or st.provider
    model = args.model or (st.model if prov == st.provider else None)
    p = Pipeline(cfg, make_provider(prov, model, faults), faults, store)
    st.faults = faults.specs()
    store.save(st)
    return p


def cmd_resume(args, cfg) -> int:
    p = _existing(args, cfg)
    if p is None:
        return 2
    p.store.event("resume", faults=p.faults.specs())
    try:
        p.generate()
    except SimulatedInterrupt as e:
        print(f"INTERRUPTED: {e}")
        return 5
    st = p.audit()
    _print_status(p)
    return EXIT[st.publication["status"]]


def cmd_audit(args, cfg) -> int:
    p = _existing(args, cfg)
    if p is None:
        return 2
    st = p.audit(only=args.chapters)
    _print_status(p)
    return EXIT[st.publication["status"]]


def cmd_repair(args, cfg) -> int:
    p = _existing(args, cfg)
    if p is None:
        return 2
    try:
        p.repair_chapter(args.chapter)
    except KeyError:
        print(f"unknown chapter {args.chapter}", file=sys.stderr)
        return 2
    st = p.audit()
    _print_status(p)
    return EXIT[st.publication["status"]]


def cmd_status(args, cfg) -> int:
    runs_dir = ROOT / cfg["runs_dir"]
    if not args.run_id:
        for d in sorted(runs_dir.glob("*/state.json")):
            import json
            s = json.loads(d.read_text(encoding="utf-8"))
            print(f"{s['run_id']:28} {s['phase']:12} {s.get('publication', {}).get('status', '-'):10} {s['provider']}/{s['model']}")
        return 0
    store = RunStore(runs_dir, args.run_id)
    if not store.exists():
        print(f"no run {args.run_id}", file=sys.stderr)
        return 2
    p = Pipeline(cfg, make_provider("mock", None, FaultPlan()), FaultPlan(), store)
    _print_status(p)
    return 0


def cmd_sources(args, cfg) -> int:
    from .rag.ingest import build_corpus, load_corpus
    from .sources import load_registry, verify_live, verify_local
    reg = load_registry()
    if args.action == "list":
        for s in reg.values():
            print(f"{s.id:20} tier{s.authority_tier} {s.jurisdiction:8} {s.status:10} {s.verification:14} {s.date}  {s.title[:70]}")
        return 0
    if args.action == "ingest":
        out = build_corpus(reg)
        print(f"corpus written: {out} ({len(load_corpus(out))} chunks)")
        return 0
    results = verify_live(reg) if args.live else verify_local(reg)
    bad = 0
    for r in results:
        bad += not r.ok
        print(f"{'OK ' if r.ok else 'BAD'} {r.source_id:20} {r.detail}")
    return 6 if bad else 0


def cmd_faults(args, cfg) -> int:
    for k, v in KNOWN.items():
        print(f"{k:18} {v}")
    print("\nscenarios (use --scenario NAME):")
    for k, v in SCENARIOS.items():
        print(f"  {k:12} {', '.join(v)}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="sop", description="Generate and audit the Engineering College Mental Wellness Crisis Response SOP.")
    ap.add_argument("--config", help="pipeline config YAML (default config/pipeline.yaml)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def common(sp, new_run=True):
        sp.add_argument("--provider", choices=["mock", "openai", "groq", "gemini", "ollama"], help="LLM provider (default: mock)")
        sp.add_argument("--model", help="model name for the provider (default: preset)")
        sp.add_argument("--runs-dir", dest="runs_dir", help="where run folders live (default: runs)")
        sp.add_argument("--inject", action="append", metavar="FAULT[@CH-XX]", help="inject a fault (repeatable, comma-separated ok)")
        sp.add_argument("--run-id", dest="run_id", required=not new_run, help="run identifier")
        sp.add_argument("--repair-budget", dest="repair_budget", type=int)
        sp.add_argument("--max-retries", dest="max_provider_retries", type=int)

    for name, help_ in (("run", "generate + audit + publication gate (full pipeline)"), ("generate", "generation only")):
        sp = sub.add_parser(name, help=help_)
        common(sp)
        sp.add_argument("--scenario", choices=sorted(SCENARIOS), help="preset fault set (section3 reproduces the assessment table)")
        sp.add_argument("--chapters", nargs="+", metavar="CH-XX", help="limit to these chapters")
        sp.add_argument("--force", action="store_true", help="overwrite an existing run id")
    sp = sub.add_parser("audit", help="audit an existing run (no generation)")
    common(sp, new_run=False)
    sp.add_argument("--chapters", nargs="+", metavar="CH-XX")
    sp.add_argument("--scenario", choices=sorted(SCENARIOS))
    for name, help_ in (("resume", "continue an interrupted/failed run; reuses valid checkpoints, regenerates stale ones"),
                        ("repair", "targeted regeneration of one chapter (and its dependents), then re-audit")):
        sp = sub.add_parser(name, help=help_)
        common(sp, new_run=False)
        sp.add_argument("--clear-faults", action="store_true", help="drop the run's stored injected faults (e.g. provider recovered)")
        sp.add_argument("--scenario", choices=sorted(SCENARIOS))
        if name == "repair":
            sp.add_argument("--chapter", required=True)
    sp = sub.add_parser("status", help="show a run (or list runs)")
    sp.add_argument("--run-id", dest="run_id")
    sp.add_argument("--runs-dir", dest="runs_dir")
    sp = sub.add_parser("sources", help="list / verify / ingest sources")
    sp.add_argument("action", choices=["list", "verify", "ingest"])
    sp.add_argument("--live", action="store_true", help="re-download and compare with pinned hashes (network)")
    sub.add_parser("faults", help="list injectable faults and scenarios")
    return ap


def main(argv: list[str] | None = None) -> int:
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8")
        except AttributeError:  # pragma: no cover
            pass
    args = build_parser().parse_args(argv)
    cli_cfg = {k: getattr(args, k, None) for k in ("provider", "model", "runs_dir", "repair_budget", "max_provider_retries")}
    if args.cmd in ("resume", "repair", "audit"):
        cli_cfg.pop("provider")
        cli_cfg.pop("model")
    cfg = load_config(args.config, cli_cfg)
    try:
        return {"run": lambda: cmd_generate(args, cfg, True), "generate": lambda: cmd_generate(args, cfg, False),
                "audit": lambda: cmd_audit(args, cfg), "resume": lambda: cmd_resume(args, cfg), "repair": lambda: cmd_repair(args, cfg),
                "status": lambda: cmd_status(args, cfg), "sources": lambda: cmd_sources(args, cfg),
                "faults": lambda: cmd_faults(args, cfg)}[args.cmd]()
    except (ProviderError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
