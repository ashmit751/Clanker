"""Structured JSON run logging under `./data/runs`."""

from __future__ import annotations

from pathlib import Path

from forge.config import ForgeConfig
from forge.models import RunLog


def save_run_log(cfg: ForgeConfig, run_log: RunLog) -> Path:
    runs_dir = cfg.resolve_path(cfg.pipeline.runs_dir)
    runs_dir.mkdir(parents=True, exist_ok=True)
    out_path = runs_dir / f"{run_log.run_id}.json"
    out_path.write_text(run_log.model_dump_json(indent=2), encoding="utf-8")
    return out_path
