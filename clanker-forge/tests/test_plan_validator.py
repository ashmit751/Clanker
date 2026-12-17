"""Unit tests for strict JSON execution plan validation."""

import pytest

from forge.pipeline.plan_validator import PlanValidationError, parse_and_validate_plan


def test_valid_json_plan_passes():
    raw = """{
      "steps": [
        {"id": 1, "goal": "Define Item Pydantic schemas", "done_when": "Models include validation and hints"},
        {"id": 2, "goal": "Implement POST /items route", "done_when": "Endpoint returns 201 on valid input"},
        {"id": 3, "goal": "Write pytest TestClient tests", "done_when": "Tests cover valid and invalid prices"}
      ]
    }"""
    plan = parse_and_validate_plan(raw, min_steps=3, max_steps=8)
    assert len(plan.steps) == 3
    assert plan.steps[0].id == 1
    assert plan.steps[1].goal == "Implement POST /items route"


def test_fenced_json_plan_extracts_cleanly():
    raw = """Sure, here is the plan:
```json
{
  "steps": [
    {"id": 1, "goal": "Inspect bug", "done_when": "Root cause isolated"},
    {"id": 2, "goal": "Patch function", "done_when": "Mutable default removed"},
    {"id": 3, "goal": "Verify with test", "done_when": "Two consecutive calls pass"}
  ]
}
```"""
    plan = parse_and_validate_plan(raw)
    assert len(plan.steps) == 3


def test_rejects_out_of_bounds_or_invalid_steps():
    too_short = '{"steps": [{"id": 1, "goal": "Only one", "done_when": "Done"}]}'
    with pytest.raises(PlanValidationError):
        parse_and_validate_plan(too_short, min_steps=3, max_steps=8)

    missing_done = """{"steps": [
      {"id": 1, "goal": "Step one", "done_when": "ok"},
      {"id": 2, "goal": "Step two", "done_when": ""},
      {"id": 3, "goal": "Step three", "done_when": "ok"}
    ]}"""
    with pytest.raises(PlanValidationError):
        parse_and_validate_plan(missing_done)

    with pytest.raises(PlanValidationError):
        parse_and_validate_plan("not json at all")
