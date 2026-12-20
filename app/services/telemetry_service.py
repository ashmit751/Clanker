"""
Performance Telemetry Service — tracks real-time inference latency, throughput, TTFT,
prompt evaluation speed, and pipeline health for all integrated models.
"""
import time
from collections import deque
from typing import Dict, Any, List, Optional
from datetime import datetime, timezone
import threading
from app.core.logging import get_logger

logger = get_logger(__name__)


class TelemetryService:
    def __init__(self, max_history: int = 50):
        self._lock = threading.Lock()
        self._max_history = max_history
        self._history: deque = deque(maxlen=max_history)
        self._last_metrics: Dict[str, Any] = {}

    def record_inference(
        self,
        model: str,
        total_duration_s: float,
        prompt_eval_duration_s: float,
        prompt_eval_count: int,
        eval_duration_s: float,
        eval_count: int,
        ttft_s: Optional[float] = None,
        load_duration_s: float = 0.0,
        context_tokens: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Record timing metrics for a completed generation turn."""
        # Guard against sub-millisecond timer rounding (e.g. 1-token stop reporting fake 1,000,000 tok/s)
        eval_tps = round(eval_count / eval_duration_s, 2) if eval_duration_s >= 0.001 and eval_count > 1 else 0.0
        prompt_tps = round(prompt_eval_count / prompt_eval_duration_s, 2) if prompt_eval_duration_s >= 0.001 else 0.0

        metrics = {
            "model": model,
            "total_duration_s": round(total_duration_s, 3),
            "load_duration_s": round(load_duration_s, 3),
            "ttft_s": round(ttft_s, 3) if ttft_s is not None else None,
            "prompt_eval_count": prompt_eval_count,
            "prompt_eval_duration_s": round(prompt_eval_duration_s, 3),
            "prompt_eval_tps": prompt_tps,
            "eval_count": eval_count,
            "eval_duration_s": round(eval_duration_s, 3),
            "tokens_per_second": eval_tps,
            "context_tokens": context_tokens,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }

        with self._lock:
            self._last_metrics = metrics
            self._history.append(metrics)

        logger.info(
            f"⚡ Inference Performance [{model}]: "
            f"TTFT={metrics['ttft_s']}s | "
            f"Prompt Eval={prompt_eval_count} tokens in {metrics['prompt_eval_duration_s']}s ({prompt_tps} tok/s) | "
            f"Gen={eval_count} tokens in {metrics['eval_duration_s']}s ({eval_tps} tok/s) | "
            f"Total={metrics['total_duration_s']}s"
        )
        return metrics

    def get_latest(self) -> Dict[str, Any]:
        """Get most recent inference performance metrics."""
        with self._lock:
            return dict(self._last_metrics)

    def get_diagnostics(self) -> Dict[str, Any]:
        """Get aggregate performance summary and recent history."""
        with self._lock:
            history_list = list(self._history)
            if not history_list:
                return {
                    "status": "ready",
                    "total_generations_recorded": 0,
                    "latest": None,
                    "averages": {
                        "tokens_per_second": 0.0,
                        "ttft_s": 0.0,
                        "prompt_eval_duration_s": 0.0,
                        "total_duration_s": 0.0,
                    },
                    "recent_history": [],
                }

            avg_tps = round(sum(m["tokens_per_second"] for m in history_list) / len(history_list), 2)
            ttfts = [m["ttft_s"] for m in history_list if m.get("ttft_s") is not None]
            avg_ttft = round(sum(ttfts) / len(ttfts), 3) if ttfts else 0.0
            avg_prompt_eval = round(sum(m["prompt_eval_duration_s"] for m in history_list) / len(history_list), 3)
            avg_total = round(sum(m["total_duration_s"] for m in history_list) / len(history_list), 3)

            return {
                "status": "active",
                "total_generations_recorded": len(history_list),
                "latest": dict(self._last_metrics),
                "averages": {
                    "tokens_per_second": avg_tps,
                    "ttft_s": avg_ttft,
                    "prompt_eval_duration_s": avg_prompt_eval,
                    "total_duration_s": avg_total,
                },
                "recent_history": history_list[-10:],
            }

    def clear(self):
        """Clear recorded telemetry."""
        with self._lock:
            self._history.clear()
            self._last_metrics.clear()


telemetry_service = TelemetryService()

