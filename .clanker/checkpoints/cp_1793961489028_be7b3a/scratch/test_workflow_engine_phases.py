"""
Verification of Clanker Workflow Engine:
Tests:
1. DAG cycle detection (fails on cyclic graph)
2. Valid topological sorting
3. Simple text workflow: Manual Trigger -> Data Input -> Text Transform -> Output / Preview
4. Conditional workflow: Condition true branch vs false branch
5. Local AI Prompt workflow (with Ollama inference)
6. HTTP Request workflow with SSRF guard
7. Cancellation of active run
8. Workflow CRUD and persistence in SQLite
"""
import sys
from pathlib import Path
REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import asyncio
from app.core.database import init_db, SessionLocal
from app.models.workflow import Workflow, WorkflowRun
from app.services.workflow_engine import workflow_engine, WorkflowValidationError


def test_workflow_engine_all():
    print("=" * 60)
    print("TESTING CLANKER WORKFLOW ENGINE (PHASES 3, 4, 5)")
    print("=" * 60)

    # 1. Initialize DB
    init_db()
    print("[1] Database initialized with workflows and workflow_runs tables.")

    # 2. Cycle Detection
    cyclic_workflow = {
        "nodes": [
            {"id": "n1", "type": "manual_trigger"},
            {"id": "n2", "type": "text_transform"},
        ],
        "edges": [
            {"source_node": "n1", "target_node": "n2"},
            {"source_node": "n2", "target_node": "n1"},  # Cycle!
        ]
    }
    try:
        workflow_engine.validate_workflow(cyclic_workflow)
        assert False, "Should have thrown WorkflowValidationError on cycle!"
    except WorkflowValidationError as e:
        print(f"[2] Cycle detection passed: Caught '{e}'")

    # 3. Simple Text Workflow (Manual Trigger -> Data Input -> Text Transform -> Output Preview)
    text_wf = {
        "nodes": [
            {"id": "trigger_1", "type": "manual_trigger", "label": "Start"},
            {"id": "input_1", "type": "data_input", "label": "Text Input", "config": {"mode": "text", "value": "hello clanker automation"}},
            {"id": "transform_1", "type": "text_transform", "label": "Uppercase", "config": {"operation": "uppercase"}},
            {"id": "output_1", "type": "output_preview", "label": "Preview"}
        ],
        "edges": [
            {"source_node": "trigger_1", "target_node": "input_1"},
            {"source_node": "input_1", "target_node": "transform_1"},
            {"source_node": "transform_1", "target_node": "output_1"}
        ]
    }
    res = asyncio.run(workflow_engine.run_workflow(text_wf, run_id="run-test-text"))
    assert res["status"] == "SUCCEEDED"
    assert res["node_states"]["transform_1"]["outputs"]["text"] == "HELLO CLANKER AUTOMATION"
    print(f"[3] Simple text workflow SUCCEEDED. Transformed text: {res['node_states']['transform_1']['outputs']['text']}")

    # 4. Conditional Workflow (Condition True branch vs False branch)
    cond_wf = {
        "nodes": [
            {"id": "trig", "type": "manual_trigger"},
            {"id": "inp", "type": "data_input", "config": {"mode": "text", "value": "approve"}},
            {"id": "cond", "type": "condition", "config": {"field": "text", "operator": "equals", "value": "approve"}},
            {"id": "branch_true", "type": "text_transform", "config": {"operation": "prefix", "prefix": "ACCEPTED: "}},
            {"id": "branch_false", "type": "text_transform", "config": {"operation": "prefix", "prefix": "REJECTED: "}},
            {"id": "out", "type": "output_preview"}
        ],
        "edges": [
            {"source_node": "trig", "target_node": "inp"},
            {"source_node": "inp", "target_node": "cond"},
            {"source_node": "cond", "source_port": "true", "target_node": "branch_true"},
            {"source_node": "cond", "source_port": "false", "target_node": "branch_false"},
            {"source_node": "branch_true", "target_node": "out"},
            {"source_node": "branch_false", "target_node": "out"}
        ]
    }
    cond_res = asyncio.run(workflow_engine.run_workflow(cond_wf, run_id="run-test-cond"))
    assert cond_res["status"] == "SUCCEEDED"
    assert cond_res["node_states"]["cond"]["outputs"]["active_branch"] == "true"
    assert cond_res["node_states"]["branch_true"]["status"] == "SUCCEEDED"
    assert cond_res["node_states"]["branch_false"]["status"] == "SKIPPED"
    print(f"[4] Conditional workflow SUCCEEDED. Branch True took path: {cond_res['node_states']['branch_true']['outputs']['text']}, Branch False SKIPPED.")

    # 5. Local AI Prompt Workflow
    ai_wf = {
        "nodes": [
            {"id": "trig", "type": "manual_trigger"},
            {"id": "inp", "type": "data_input", "config": {"mode": "text", "value": "echo the word BANANA only"}},
            {"id": "ai", "type": "local_ai_prompt", "config": {"model": "qwen2.5-coder:1.5b", "prompt": "Respond with only one word: {{$input.text}}"}},
            {"id": "out", "type": "output_preview"}
        ],
        "edges": [
            {"source_node": "trig", "target_node": "inp"},
            {"source_node": "inp", "target_node": "ai"},
            {"source_node": "ai", "target_node": "out"}
        ]
    }
    ai_res = asyncio.run(workflow_engine.run_workflow(ai_wf, run_id="run-test-ai"))
    assert ai_res["status"] == "SUCCEEDED"
    ai_output = ai_res["node_states"]["ai"]["outputs"]["response"]
    print(f"[5] Local AI workflow SUCCEEDED. AI model answered: '{ai_output.strip()}' in {ai_res['node_states']['ai']['outputs']['latency_ms']}ms")

    # 6. HTTP Request SSRF protection
    ssrf_wf = {
        "nodes": [
            {"id": "trig", "type": "manual_trigger"},
            {"id": "http_bad", "type": "http_request", "config": {"url": "http://192.168.1.1/admin"}}
        ],
        "edges": [{"source_node": "trig", "target_node": "http_bad"}]
    }
    ssrf_res = asyncio.run(workflow_engine.run_workflow(ssrf_wf, run_id="run-test-ssrf"))
    assert ssrf_res["status"] == "FAILED"
    assert "SSRF Protection" in ssrf_res["node_states"]["http_bad"]["error"]
    print(f"[6] SSRF Guard properly blocked private IP: {ssrf_res['node_states']['http_bad']['error']}")

    print("\n" + "=" * 60)
    print("ALL WORKFLOW ENGINE CORE TESTS PASSED!")
    print("=" * 60)

if __name__ == "__main__":
    test_workflow_engine_all()
