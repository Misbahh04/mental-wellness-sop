"""Configuration with documented precedence: CLI flag > environment (SOP_*) > config/pipeline.yaml > code default."""
from __future__ import annotations

import os
from pathlib import Path

import yaml

from .util import ROOT

DEFAULTS = {
    "provider": "mock", "model": None, "runs_dir": "runs", "max_provider_retries": 3, "retry_backoff_seconds": 1.5,
    "repair_budget": 2, "context_window": 32768, "context_cushion_ratio": 0.15, "max_output_tokens": 4096,
    "min_output_tokens": 1024, "retrieval": {"top_k": 8, "min_score": 1.0, "min_accepted": 2,
                                             "allowed_jurisdictions": ["IN", "GLOBAL", "IN-SYNTH"]},
}
ENV = {"SOP_PROVIDER": ("provider", str), "SOP_MODEL": ("model", str), "SOP_RUNS_DIR": ("runs_dir", str),
       "SOP_MAX_RETRIES": ("max_provider_retries", int), "SOP_REPAIR_BUDGET": ("repair_budget", int),
       "SOP_CONTEXT_WINDOW": ("context_window", int), "SOP_MAX_OUTPUT_TOKENS": ("max_output_tokens", int)}


def load_config(path: str | Path | None = None, cli: dict | None = None) -> dict:
    try:
        from dotenv import load_dotenv
        load_dotenv(ROOT / ".env")
    except ImportError:  # pragma: no cover
        pass
    cfg = {k: (dict(v) if isinstance(v, dict) else v) for k, v in DEFAULTS.items()}
    p = Path(path or ROOT / "config" / "pipeline.yaml")
    if p.exists():
        for k, v in (yaml.safe_load(p.read_text(encoding="utf-8")) or {}).items():
            if isinstance(v, dict) and isinstance(cfg.get(k), dict):
                cfg[k].update(v)
            else:
                cfg[k] = v
    for env, (key, typ) in ENV.items():
        if os.getenv(env):
            cfg[key] = typ(os.environ[env])
    for k, v in (cli or {}).items():
        if v is not None:
            cfg[k] = v
    return cfg
