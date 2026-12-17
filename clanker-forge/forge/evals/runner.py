"""Automated eval runner & comparison reporter for Clanker Forge."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

import yaml

from forge.config import ForgeConfig
from forge.models import RunLog
from forge.pipeline.engine import ForgePipeline
from forge.sandbox.runner import extract_code_blocks, run_sandbox_checks


def load_eval_tasks(cfg: ForgeConfig) -> list[dict[str, Any]]:
    tasks_path = cfg.evals_dir / "tasks.yaml"
    if not tasks_path.exists():
        return []
    raw = yaml.safe_load(tasks_path.read_text(encoding="utf-8")) or {}
    return list(raw.get("tasks", []))


def _run_extra_assertions(answer_text: str, extra_assert_py: str, timeout_s: float) -> tuple[bool, str]:
    py_blocks = [code for lang, code in extract_code_blocks(answer_text) if lang in ("python", "py", "")]
    if not py_blocks:
        return False, "No Python code block found for runtime assertion check"
    combined = "\n\n".join(py_blocks) + "\n\n" + extra_assert_py + "\n"
    with tempfile.TemporaryDirectory(prefix="forge-eval-assert-") as tmp:
        p = Path(tmp) / "eval_check.py"
        p.write_text(combined, encoding="utf-8")
        try:
            proc = subprocess.run(
                [sys.executable, str(p)],
                cwd=tmp,
                capture_output=True,
                text=True,
                timeout=timeout_s,
            )
            if proc.returncode == 0:
                return True, "ok"
            return False, (proc.stderr or proc.stdout or "assertion failed").strip()[:300]
        except Exception as exc:
            return False, str(exc)


def score_run(task: dict[str, Any], run_log: RunLog, cfg: ForgeConfig) -> dict[str, Any]:
    """Compute objective automated scores for a single evaluation run."""
    answer = run_log.final_answer or ""
    low_ans = answer.lower()
    category = task.get("category", "explain")
    lang = task.get("language", "python")

    plan_valid = True if run_log.fast_mode else (run_log.plan is not None and len(run_log.plan.steps) >= 3)
    citations_count = len(run_log.citations)

    sandbox_passed: Optional[bool] = None
    lint_clean: Optional[bool] = None
    assert_passed: Optional[bool] = None

    if category in ("code", "debug"):
        checks = run_sandbox_checks(answer, cfg.sandbox)
        if checks:
            sandbox_passed = all(c.passed for c in checks)
            lint_checks = [c for c in checks if c.tool in ("ruff", "py_compile", "node --check")]
            lint_clean = all(c.passed for c in lint_checks) if lint_checks else sandbox_passed
        elif lang in ("python", "javascript"):
            sandbox_passed = False
            lint_clean = False

        extra_assert = task.get("test_assert_python")
        if extra_assert and lang == "python":
            assert_passed, _ = _run_extra_assertions(answer, str(extra_assert), cfg.sandbox.timeout_s)

    req_kws = [str(k).lower() for k in (task.get("required_keywords") or [])]
    kw_hits = sum(1 for k in req_kws if k in low_ans)
    kw_ratio = (kw_hits / len(req_kws)) if req_kws else 1.0

    # Weighted 0..100 score based exclusively on automated checks
    points = 0.0
    max_points = 0.0

    max_points += 20.0
    if plan_valid:
        points += 20.0

    if category in ("code", "debug"):
        if sandbox_passed is not None:
            max_points += 40.0
            if sandbox_passed:
                points += 40.0
        if assert_passed is not None:
            max_points += 25.0
            if assert_passed:
                points += 25.0
        if req_kws:
            max_points += 20.0
            points += 20.0 * kw_ratio
    else:
        max_points += 60.0
        points += 60.0 * kw_ratio

    max_points += 20.0
    if len(answer.strip()) >= 80:
        points += 20.0

    score_pct = round((points / max_points) * 100.0, 1) if max_points > 0 else 0.0
    return {
        "task_id": task["id"],
        "category": category,
        "language": lang,
        "score_pct": score_pct,
        "plan_valid": plan_valid,
        "sandbox_passed": sandbox_passed,
        "lint_clean": lint_clean,
        "assert_passed": assert_passed,
        "keyword_ratio": round(kw_ratio, 2),
        "citations_count": citations_count,
        "duration_s": run_log.duration_s,
        "error": run_log.error,
    }


def run_eval_suite(
    cfg: ForgeConfig,
    model: Optional[str] = None,
    with_rag: bool = True,
    without_rag: bool = True,
    fast_mode: bool = False,
    limit: Optional[int] = None,
) -> dict[str, Any]:
    """Run starter eval tasks across requested RAG modes and persist comparison results."""
    tasks = load_eval_tasks(cfg)
    if limit is not None and limit > 0:
        tasks = tasks[:limit]

    modes: list[bool] = []
    if with_rag:
        modes.append(True)
    if without_rag:
        modes.append(False)
    if not modes:
        modes = [True]

    pipeline = ForgePipeline(cfg)
    results_by_mode: dict[str, list[dict[str, Any]]] = {}

    try:
        for rag_flag in modes:
            mode_key = "with_rag" if rag_flag else "without_rag"
            mode_rows: list[dict[str, Any]] = []
            for task in tasks:
                captured: list[RunLog] = []
                try:
                    for _ in pipeline.run_stream(
                        prompt=str(task["prompt"]).strip(),
                        model=model,
                        fast_mode=fast_mode,
                        use_rag=rag_flag,
                        on_log=lambda rl: captured.append(rl),
                    ):
                        pass
                except Exception as exc:
                    if not captured:
                        captured.append(
                            RunLog(
                                run_id="error",
                                timestamp=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                prompt=str(task["prompt"]),
                                model=model or cfg.ollama.chat_model,
                                fast_mode=fast_mode,
                                use_rag=rag_flag,
                                error=str(exc),
                            )
                        )
                row = score_run(task, captured[-1], cfg)
                mode_rows.append(row)
            results_by_mode[mode_key] = mode_rows
    finally:
        pipeline.close()

    report = {
        "timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "model": model or cfg.ollama.chat_model,
        "fast_mode": fast_mode,
        "task_count": len(tasks),
        "modes": results_by_mode,
        "summary": {
            mode_key: {
                "avg_score_pct": round(sum(r["score_pct"] for r in rows) / max(1, len(rows)), 1),
                "sandbox_pass_count": sum(1 for r in rows if r["sandbox_passed"] is True),
                "sandbox_total": sum(1 for r in rows if r["sandbox_passed"] is not None),
                "avg_citations": round(sum(r["citations_count"] for r in rows) / max(1, len(rows)), 2),
                "avg_duration_s": round(sum(r["duration_s"] for r in rows) / max(1, len(rows)), 2),
            }
            for mode_key, rows in results_by_mode.items()
        },
    }

    runs_dir = cfg.resolve_path(cfg.pipeline.runs_dir)
    runs_dir.mkdir(parents=True, exist_ok=True)
    out_file = runs_dir / f"eval_{int(time.time())}.json"
    out_file.write_text(json.dumps(report, indent=2), encoding="utf-8")
    report["report_path"] = str(out_file)
    return report
