"""Strict JSON plan parser and schema validator."""

from __future__ import annotations

import json
import re
from typing import Any

from pydantic import ValidationError

from forge.models import ExecutionPlan, PlanStep


class PlanValidationError(ValueError):
    """Raised when planner model output is not valid plan JSON."""


_JSON_FENCE_RE = re.compile(r"```(?:json)?\s*(\{.*\})\s*```", re.DOTALL)


def extract_json_object(raw_text: str) -> dict[str, Any]:
    """Extract and parse a JSON object cleanly from LLM output."""
    text = (raw_text or "").strip()
    if not text:
        raise PlanValidationError("Empty response when JSON object was expected.")

    fence = _JSON_FENCE_RE.search(text)
    if fence:
        text = fence.group(1).strip()

    # Locate outermost braces if text has leading/trailing prose
    if not text.startswith("{"):
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end > start:
            text = text[start : end + 1]

    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as exc:
        raise PlanValidationError(f"Malformed JSON: {exc}") from exc

    if not isinstance(parsed, dict):
        raise PlanValidationError("Root JSON value must be an object containing 'steps'.")
    return parsed


def parse_and_validate_plan(
    raw_text: str,
    min_steps: int = 3,
    max_steps: int = 8,
) -> ExecutionPlan:
    """Validate `{steps: [{id, goal, done_when}]}` against count and non-empty rules."""
    obj = extract_json_object(raw_text)
    raw_steps = obj.get("steps")
    if not isinstance(raw_steps, list):
        raise PlanValidationError("JSON object must contain a 'steps' array.")

    if len(raw_steps) < min_steps or len(raw_steps) > max_steps:
        raise PlanValidationError(
            f"Plan must have between {min_steps} and {max_steps} steps (got {len(raw_steps)})."
        )

    validated_steps: list[PlanStep] = []
    for idx, item in enumerate(raw_steps, start=1):
        if not isinstance(item, dict):
            raise PlanValidationError(f"Step #{idx} must be an object with id, goal, done_when.")
        try:
            step = PlanStep(
                id=int(item.get("id", idx)),
                goal=str(item.get("goal", "")).strip(),
                done_when=str(item.get("done_when", "")).strip(),
            )
        except (TypeError, ValueError, ValidationError) as exc:
            raise PlanValidationError(f"Invalid step #{idx}: {exc}") from exc
        validated_steps.append(step)

    return ExecutionPlan(steps=validated_steps)
