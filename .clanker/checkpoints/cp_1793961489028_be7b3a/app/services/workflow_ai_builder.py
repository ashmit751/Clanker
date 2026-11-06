"""
AI Workflow Builder for Clanker Automation Studio.
Transforms natural language descriptions into valid, executable DAG workflow graphs
using local Ollama models.
"""
import json
import re
from typing import Dict, Any, Optional

from app.core.config import settings
from app.core.logging import get_logger
from app.services.ollama_service import ollama_service
from app.services.workflow_engine import workflow_engine, WorkflowValidationError

logger = get_logger(__name__)

SYSTEM_PROMPT = """You are Clanker's Automation Architect.
Given a user's natural language automation goal, construct a valid visual workflow DAG.

You MUST output ONLY a valid JSON object with the following schema:
{
  "name": "Short Descriptive Title",
  "description": "One sentence summary of what this automation does",
  "nodes": [
    {
      "id": "node_1",
      "type": "<one of supported types>",
      "label": "Human Readable Name",
      "x": 80,
      "y": 140,
      "config": {}
    }
  ],
  "edges": [
    {
      "source_node": "node_1",
      "source_port": "out",
      "target_node": "node_2",
      "target_port": "in"
    }
  ],
  "settings": {
    "failure_policy": "stop_on_failure",
    "timeout_seconds": 300
  }
}

SUPPORTED NODE TYPES AND PORTS:
1. Triggers:
   - "manual_trigger": (no input ports, source_port "out")
   - "schedule_trigger": config: {"mode": "interval"|"cron", "unit": "hours"|"minutes", "value": 1, "cron_expression": "0 9 * * *"}
   - "webhook_trigger": (source_port "out")
   - "file_watch_trigger": config: {"file_path": "path"}
2. Flow Control:
   - "condition": config: {"field": "text", "operator": "equals"|"contains"|"is_not_empty", "value": "val"}, source_ports: "true", "false"
   - "switch": config: {"field": "status", "cases": [{"value": "val1", "port": "case_1"}], "default_port": "default"}
   - "merge": config: {"mode": "combine"|"array"}
   - "loop": config: {"max_items": 50, "batch_size": 10}
   - "delay": config: {"seconds": 5}
   - "human_approval": config: {"prompt": "Approval prompt message", "action_type": "publish"}
3. Data & Transformations:
   - "data_input": config: {"mode": "text"|"json", "value": "..."}
   - "set_variables": config: {"variables": {"key": "val"}}
   - "text_transform": config: {"operation": "uppercase"|"lowercase"|"trim"|"replace"|"json_parse"|"json_stringify"}
   - "filter_items": config: {"field": "key", "operator": "equals", "value": "val"}
   - "aggregate": config: {"operation": "count"|"sum"|"avg"|"join"}
   - "crypto_hash": config: {"algorithm": "sha256"|"md5"|"uuid"}
4. Network & Integrations:
   - "http_request": config: {"method": "GET"|"POST", "url": "https://...", "body": "{}"}
   - "webhook_response": config: {"status_code": 200, "response_data": "{}"}
   - "rss_feed_read": config: {"feed_url": "https://..."}
   - "discord_webhook": config: {"content": "..."}
   - "slack_webhook": config: {"text": "..."}
   - "github_action": config: {"owner": "...", "repo": "...", "action": "get_repo"|"list_commits"}
   - "email_smtp": config: {"to": "...", "subject": "...", "body": "..."}
5. Filesystem & System:
   - "file_op": config: {"action": "read"|"write", "file_path": "data/output.txt", "allow_write": true}
   - "list_directory": config: {"dir_path": "data"}
   - "run_command": config: {"command": "dir"}
6. Local AI:
   - "local_ai_prompt": config: {"prompt": "Prompt with {{$input.text}}"}
   - "local_ai_summarize": config: {"length": "concise"|"bullet_points"}
   - "local_ai_classify": config: {"labels": ["tag1", "tag2"]}
   - "local_ai_extract_json": config: {"fields": ["title", "summary"]}
7. Utilities:
   - "date_time": config: {"format": "%Y-%m-%d %H:%M:%S"}
   - "uuid_generator": {}
   - "output_preview": {}

Position nodes with x spacing of ~260px (e.g. x=80, 340, 600, 860) and y=140.
Ensure all referenced node IDs in edges exist. Do not create cycles.
Return ONLY valid JSON.
"""


async def generate_workflow_from_prompt(prompt_text: str, model_name: Optional[str] = None) -> Dict[str, Any]:
    """Generates and validates a full workflow graph from natural language."""
    model = model_name or settings.OLLAMA_MODEL
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": f"Create an automation workflow for this requirement:\n{prompt_text}"}
    ]

    try:
        raw_res = await ollama_service.chat_complete(
            model=model,
            messages=messages,
            options={"temperature": 0.2}
        )
    except Exception as e:
        logger.error(f"AI Generation model call failed: {e}")
        # Fallback to intelligent rule-based template matching
        return _fallback_generate(prompt_text)

    # Clean markdown fences
    cleaned = re.sub(r"^```(?:json)?|```$", "", raw_res.strip(), flags=re.MULTILINE).strip()
    try:
        wf_dict = json.loads(cleaned)
    except Exception as je:
        logger.warning(f"Could not parse LLM output as JSON: {je}. Raw: {raw_res[:200]}")
        return _fallback_generate(prompt_text)

    # Validate with workflow_engine
    try:
        workflow_engine.validate_workflow(wf_dict)
        return {
            "success": True,
            "generated_by": model,
            "workflow": wf_dict
        }
    except WorkflowValidationError as ve:
        logger.warning(f"Generated workflow had validation errors ({ve}), attempting repair...")
        # Auto-repair positions and missing edge properties
        fixed = _repair_workflow(wf_dict)
        try:
            workflow_engine.validate_workflow(fixed)
            return {"success": True, "generated_by": model, "workflow": fixed, "repaired": True}
        except Exception:
            return _fallback_generate(prompt_text)


def _repair_workflow(wf: Dict[str, Any]) -> Dict[str, Any]:
    """Ensures coordinates, ids, and edges adhere to schema."""
    nodes = wf.get("nodes", [])
    edges = wf.get("edges", [])
    x = 80
    node_ids = set()

    for idx, n in enumerate(nodes):
        if not n.get("id"):
            n["id"] = f"node_{idx+1}"
        node_ids.add(n["id"])
        if not n.get("x"):
            n["x"] = x
            n["y"] = 140
            x += 260
        if not n.get("config"):
            n["config"] = {}

    clean_edges = []
    for e in edges:
        src = e.get("source_node") or e.get("source")
        tgt = e.get("target_node") or e.get("target")
        if src in node_ids and tgt in node_ids and src != tgt:
            clean_edges.append({
                "source_node": src,
                "source_port": e.get("source_port") or e.get("from_port") or "out",
                "target_node": tgt,
                "target_port": e.get("target_port") or e.get("to_port") or "in"
            })

    wf["nodes"] = nodes
    wf["edges"] = clean_edges
    return wf


def _fallback_generate(prompt_text: str) -> Dict[str, Any]:
    """Generates a robust workflow when LLM is unavailable or malformed."""
    p_lower = prompt_text.lower()

    if "rss" in p_lower:
        from app.services.workflow_templates import get_template_by_id
        t = get_template_by_id("rss_to_markdown")
        return {"success": True, "generated_by": "template_matcher", "workflow": t}
    elif "webhook" in p_lower:
        from app.services.workflow_templates import get_template_by_id
        t = get_template_by_id("webhook_json_validator")
        return {"success": True, "generated_by": "template_matcher", "workflow": t}
    elif "schedule" in p_lower or "every" in p_lower:
        from app.services.workflow_templates import get_template_by_id
        t = get_template_by_id("scheduled_file_cleaner")
        return {"success": True, "generated_by": "template_matcher", "workflow": t}
    else:
        # Default AI pipeline
        from app.services.workflow_templates import get_template_by_id
        t = get_template_by_id("human_approval_pipeline")
        return {"success": True, "generated_by": "template_matcher", "workflow": t}
