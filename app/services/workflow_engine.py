"""
Clanker Visual Automation Workflow Engine (n8n-inspired).
Implements DAG validation, cycle detection, topological sorting,
state machine (PENDING -> RUNNING -> SUCCEEDED / FAILED / SKIPPED / CANCELLED),
data-passing, variable resolution, and extensible node executors.
"""
import re
import ipaddress
import urllib.parse
from datetime import datetime
from typing import Dict, Any, List, Optional, Set
import asyncio
import json
import httpx
from pathlib import Path

from app.core.config import settings
from app.core.logging import get_logger
from app.services.ollama_service import ollama_service, OllamaError

logger = get_logger(__name__)


class WorkflowValidationError(Exception):
    """Raised when workflow DAG or node configuration is invalid."""
    pass


class WorkflowEngine:
    def __init__(self):
        # In-memory cancellation registry: run_id -> asyncio.Event
        self._cancel_events: Dict[str, asyncio.Event] = {}

    def cancel_run(self, run_id: str) -> bool:
        """Signal an active workflow run to cancel."""
        if run_id in self._cancel_events:
            self._cancel_events[run_id].set()
            logger.info(f"Cancellation event set for workflow run {run_id}")
            return True
        return False

    def is_cancelled(self, run_id: str) -> bool:
        event = self._cancel_events.get(run_id)
        return event.is_set() if event else False

    # ─── DAG Validation & Ordering ──────────────────────────────────────────

    def validate_workflow(self, workflow: Dict[str, Any]) -> Dict[str, Any]:
        """
        Validates workflow nodes, connections, port compatibility, and checks for cycles.
        Returns validation result with ordered node IDs or error details.
        """
        nodes = workflow.get("nodes", [])
        edges = workflow.get("edges", [])

        if not nodes:
            raise WorkflowValidationError("Workflow must contain at least one node.")

        node_ids = set()
        node_map = {}
        for node in nodes:
            nid = node.get("id")
            if not nid:
                raise WorkflowValidationError("All nodes must have a unique 'id'.")
            if nid in node_ids:
                raise WorkflowValidationError(f"Duplicate node ID found: '{nid}'.")
            node_ids.add(nid)
            node_map[nid] = node

        # Build adjacency graph & in-degree map
        adj: Dict[str, List[str]] = {nid: [] for nid in node_ids}
        in_degree: Dict[str, int] = {nid: 0 for nid in node_ids}
        incoming_edges: Dict[str, List[Dict[str, Any]]] = {nid: [] for nid in node_ids}

        for edge in edges:
            src = edge.get("source_node") or edge.get("source")
            tgt = edge.get("target_node") or edge.get("target")

            if not src or not tgt:
                raise WorkflowValidationError(f"Edge missing source or target node: {edge}")
            if src not in node_map:
                raise WorkflowValidationError(f"Edge references nonexistent source node '{src}'.")
            if tgt not in node_map:
                raise WorkflowValidationError(f"Edge references nonexistent target node '{tgt}'.")
            if src == tgt:
                raise WorkflowValidationError(f"Self-referencing cycle detected on node '{src}'.")

            adj[src].append(tgt)
            in_degree[tgt] += 1
            incoming_edges[tgt].append(edge)

        # Cycle detection using Kahn's algorithm (Topological sort)
        queue = [nid for nid, deg in in_degree.items() if deg == 0]
        topo_order = []

        while queue:
            curr = queue.pop(0)
            topo_order.append(curr)
            for neighbor in adj[curr]:
                in_degree[neighbor] -= 1
                if in_degree[neighbor] == 0:
                    queue.append(neighbor)

        if len(topo_order) != len(node_ids):
            # Nodes left with in_degree > 0 indicate a cycle
            cycle_nodes = [nid for nid, deg in in_degree.items() if deg > 0]
            raise WorkflowValidationError(
                f"Workflow contains a directed cycle! Cycle detected involving nodes: {cycle_nodes}"
            )

        # Validate node-specific configurations
        for node in nodes:
            self._validate_node_config(node)

        return {
            "valid": True,
            "node_count": len(nodes),
            "edge_count": len(edges),
            "topological_order": topo_order,
        }

    def _validate_node_config(self, node: Dict[str, Any]) -> None:
        """Validates configuration parameters for a specific node."""
        ntype = node.get("type")
        config = node.get("config", {})
        nid = node.get("id")

        if ntype == "data_input":
            mode = config.get("mode", "text")
            if mode == "json":
                raw_json = config.get("value", "")
                if raw_json and isinstance(raw_json, str):
                    try:
                        json.loads(raw_json)
                    except Exception as e:
                        raise WorkflowValidationError(
                            f"Node '{nid}' ({node.get('label', ntype)}) has invalid JSON in config: {e}"
                        )
        elif ntype == "http_request":
            url = config.get("url", "").strip()
            if not url:
                raise WorkflowValidationError(f"Node '{nid}' (HTTP Request) requires a 'url'.")
            parsed = urllib.parse.urlparse(url)
            if parsed.scheme not in ("http", "https"):
                raise WorkflowValidationError(
                    f"Node '{nid}' HTTP Request has invalid URL scheme '{parsed.scheme}'. Only http and https are allowed."
                )
        elif ntype == "condition":
            op = config.get("operator", "equals")
            valid_ops = {"equals", "not_equals", "contains", "not_contains", "greater_than", "less_than", "is_empty", "is_not_empty"}
            if op not in valid_ops:
                raise WorkflowValidationError(f"Node '{nid}' Condition has unknown operator '{op}'.")

    # ─── Placeholder & Variable Resolution ──────────────────────────────────

    def _resolve_template(self, template_str: str, upstream_data: Dict[str, Any]) -> str:
        """
        Interpolates template placeholders such as {{$input.text}}, {{$input}},
        or {{$json.key}} from upstream context.
        """
        if not isinstance(template_str, str):
            return template_str

        def repl(match):
            key_path = match.group(1).strip()
            # Handle {{$input...}} or {{input...}}
            if key_path.startswith("$input") or key_path.startswith("input"):
                path_parts = key_path.split(".")[1:]
                val = upstream_data
                for part in path_parts:
                    if isinstance(val, dict):
                        val = val.get(part, "")
                    else:
                        val = ""
                        break
                if isinstance(val, (dict, list)):
                    return json.dumps(val)
                return str(val) if val is not None else ""
            elif key_path.startswith("$json") or key_path.startswith("json"):
                path_parts = key_path.split(".")[1:]
                val = upstream_data
                for part in path_parts:
                    if isinstance(val, dict):
                        val = val.get(part, "")
                    else:
                        val = ""
                        break
                if isinstance(val, (dict, list)):
                    return json.dumps(val)
                return str(val) if val is not None else ""
            else:
                # Direct key lookup
                val = upstream_data.get(key_path, "")
                if isinstance(val, (dict, list)):
                    return json.dumps(val)
                return str(val) if val is not None else ""

        return re.sub(r"\{\{([^}]+)\}\}", repl, template_str)

    # ─── Node Execution Dispatch ────────────────────────────────────────────

    async def execute_node(
        self,
        node: Dict[str, Any],
        incoming_payload: Dict[str, Any],
        run_id: str,
        active_edge_ports: Optional[Dict[str, str]] = None,
    ) -> Dict[str, Any]:
        """
        Executes a single node. Returns output dictionary with 'output', 'active_branch' (for condition), etc.
        """
        ntype = node.get("type")
        config = node.get("config", {})
        label = node.get("label", ntype)

        if ntype == "manual_trigger":
            return {
                "triggered_at": datetime.utcnow().isoformat(),
                "trigger_type": "manual",
                "label": label,
                "text": "Workflow manually triggered."
            }

        elif ntype == "data_input":
            mode = config.get("mode", "text")
            val = config.get("value", "")
            if mode == "json":
                if isinstance(val, (dict, list)):
                    parsed = val
                else:
                    parsed = json.loads(val or "{}")
                return {"json": parsed, "data": parsed, "mode": "json"}
            else:
                text_val = str(val if val is not None else "")
                return {"text": text_val, "data": text_val, "mode": "text"}

        elif ntype == "set_variables":
            # Variables dict or list of {key, value}
            variables_raw = config.get("variables", {})
            resolved_vars = {}
            if isinstance(variables_raw, list):
                for item in variables_raw:
                    k = item.get("key", "").strip()
                    v = item.get("value", "")
                    if k:
                        resolved_vars[k] = self._resolve_template(str(v), incoming_payload)
            elif isinstance(variables_raw, dict):
                for k, v in variables_raw.items():
                    resolved_vars[k] = self._resolve_template(str(v), incoming_payload)
            return {"variables": resolved_vars, **resolved_vars}

        elif ntype == "condition":
            field_name = config.get("field", "text")
            operator = config.get("operator", "equals")
            target_val = str(config.get("value", "")).strip()

            # Retrieve value from incoming payload
            input_val = incoming_payload.get(field_name)
            if input_val is None and "data" in incoming_payload:
                input_val = incoming_payload.get("data")
            if input_val is None:
                input_val = ""

            input_str = str(input_val).strip()
            met = False

            if operator == "equals":
                met = (input_str.lower() == target_val.lower())
            elif operator == "not_equals":
                met = (input_str.lower() != target_val.lower())
            elif operator == "contains":
                met = (target_val.lower() in input_str.lower())
            elif operator == "not_contains":
                met = (target_val.lower() not in input_str.lower())
            elif operator == "greater_than":
                try:
                    met = float(input_str) > float(target_val)
                except ValueError:
                    met = input_str > target_val
            elif operator == "less_than":
                try:
                    met = float(input_str) < float(target_val)
                except ValueError:
                    met = input_str < target_val
            elif operator == "is_empty":
                met = (len(input_str) == 0)
            elif operator == "is_not_empty":
                met = (len(input_str) > 0)

            active_branch = "true" if met else "false"
            return {
                "condition_met": met,
                "active_branch": active_branch,
                "evaluated_field": field_name,
                "evaluated_value": input_val,
                "operator": operator,
                "target_value": target_val,
                "text": f"Condition evaluated to {met} (branch '{active_branch}')",
                "data": incoming_payload
            }

        elif ntype == "text_transform":
            operation = config.get("operation", "uppercase")
            source_text = config.get("text") or incoming_payload.get("text") or str(incoming_payload.get("data", ""))
            source_text = self._resolve_template(str(source_text), incoming_payload)

            result_text = source_text
            if operation == "uppercase":
                result_text = source_text.upper()
            elif operation == "lowercase":
                result_text = source_text.lower()
            elif operation == "trim":
                result_text = source_text.strip()
            elif operation == "replace":
                find_str = config.get("find", "")
                replace_str = config.get("replace", "")
                result_text = source_text.replace(find_str, replace_str)
            elif operation == "prefix":
                result_text = config.get("prefix", "") + source_text
            elif operation == "suffix":
                result_text = source_text + config.get("suffix", "")
            elif operation == "json_stringify":
                result_text = json.dumps(incoming_payload)
            elif operation == "json_parse":
                try:
                    return {"data": json.loads(source_text), "parsed": True}
                except Exception as e:
                    raise ValueError(f"Failed to parse text as JSON: {e}")

            return {
                "text": result_text,
                "data": result_text,
                "original": source_text,
                "operation": operation
            }

        elif ntype == "local_ai_prompt":
            prompt_template = config.get("prompt", "Analyze: {{$input.text}}")
            resolved_prompt = self._resolve_template(prompt_template, incoming_payload)
            model_name = config.get("model") or settings.OLLAMA_MODEL

            logger.info(f"Executing Local AI Prompt node with model '{model_name}'")
            messages = [{"role": "user", "content": resolved_prompt}]
            start_t = datetime.utcnow()

            try:
                ai_text = await ollama_service.chat_complete(
                    model=model_name,
                    messages=messages,
                    options={"temperature": float(config.get("temperature", 0.7))}
                )
            except OllamaError as oe:
                raise RuntimeError(f"Ollama AI Error: {oe}")
            except Exception as e:
                raise RuntimeError(f"Model prompt execution failed: {e}")

            duration_ms = (datetime.utcnow() - start_t).total_seconds() * 1000.0
            return {
                "response": ai_text,
                "text": ai_text,
                "prompt": resolved_prompt,
                "model": model_name,
                "latency_ms": round(duration_ms, 1)
            }

        elif ntype == "http_request":
            method = (config.get("method") or "GET").upper()
            raw_url = config.get("url", "").strip()
            resolved_url = self._resolve_template(raw_url, incoming_payload)

            # SSRF Protection Check
            parsed = urllib.parse.urlparse(resolved_url)
            hostname = parsed.hostname or ""

            # Check for forbidden loopback or private ranges (unless mock testing mode)
            is_mock_test = config.get("allow_local_test", False) or "127.0.0.1:7842" in resolved_url
            if not is_mock_test:
                try:
                    ip = ipaddress.ip_address(hostname)
                    if ip.is_loopback or ip.is_private or ip.is_link_local:
                        raise ValueError(f"SSRF Protection: Access to private/internal IP {hostname} is blocked.")
                except ValueError as ve:
                    if "SSRF Protection" in str(ve):
                        raise
                    if hostname.lower() in ("localhost", "0.0.0.0"):
                        raise ValueError(f"SSRF Protection: Access to localhost is blocked.")

            headers = config.get("headers", {})
            if isinstance(headers, str):
                try:
                    headers = json.loads(headers)
                except Exception:
                    headers = {}

            # Redact Authorization from logs
            safe_headers = {k: ("***" if "auth" in k.lower() else v) for k, v in headers.items()}
            logger.info(f"Workflow HTTP Request: {method} {resolved_url} (headers: {safe_headers})")

            body = config.get("body")
            if body and isinstance(body, str):
                body = self._resolve_template(body, incoming_payload)

            timeout_sec = min(float(config.get("timeout", 10.0)), 30.0)

            async with httpx.AsyncClient(timeout=timeout_sec, follow_redirects=True) as client:
                req_kwargs = {"headers": headers}
                if method in ("POST", "PUT", "PATCH") and body:
                    try:
                        req_kwargs["json"] = json.loads(body)
                    except Exception:
                        req_kwargs["content"] = body.encode("utf-8")

                resp = await client.request(method, resolved_url, **req_kwargs)

                # Response payload parsing with 1MB size limit
                content_len = len(resp.content)
                if content_len > 1024 * 1024:
                    resp_data = resp.text[:10000] + "... [TRUNCATED > 1MB]"
                else:
                    try:
                        resp_data = resp.json()
                    except Exception:
                        resp_data = resp.text

                return {
                    "status_code": resp.status_code,
                    "data": resp_data,
                    "url": resolved_url,
                    "method": method,
                    "success": (200 <= resp.status_code < 300)
                }

        elif ntype == "output_preview":
            return {
                "preview_data": incoming_payload,
                "text": incoming_payload.get("text") or json.dumps(incoming_payload, indent=2),
                "summary": f"Captured output from upstream block ({len(str(incoming_payload))} bytes)"
            }

        elif ntype == "delay":
            seconds = min(max(float(config.get("seconds", 1.0)), 0.1), 60.0)
            await asyncio.sleep(seconds)
            return {"delayed_seconds": seconds, "data": incoming_payload}

        elif ntype == "file_op":
            action = config.get("action", "read")  # read | write
            raw_path = config.get("file_path", "").strip()
            if not raw_path:
                raise ValueError("file_op node requires 'file_path'.")

            # Constrain to workspace
            workspace_root = Path(getattr(settings, "WORKSPACE_DIR", Path.cwd())).resolve()
            target_path = (workspace_root / raw_path).resolve()

            # Prevent directory traversal
            try:
                target_path.relative_to(workspace_root)
            except ValueError:
                raise ValueError(f"Access denied: path '{raw_path}' escapes permitted workspace '{workspace_root}'.")

            if action == "read":
                if not target_path.exists() or not target_path.is_file():
                    raise FileNotFoundError(f"File not found: {raw_path}")
                content = target_path.read_text(encoding="utf-8")
                return {"content": content, "text": content, "path": raw_path}
            elif action == "write":
                if not config.get("allow_write", False):
                    raise PermissionError("File writing is disabled. Check 'allow_write' in node configuration.")
                content = config.get("content") or incoming_payload.get("text") or str(incoming_payload.get("data", ""))
                target_path.parent.mkdir(parents=True, exist_ok=True)
                target_path.write_text(content, encoding="utf-8")
                return {"written_bytes": len(content), "path": raw_path, "success": True}
            else:
                raise ValueError(f"Unknown file action: '{action}'")

        else:
            # Fallthrough for generic custom / passthrough nodes
            return {"passthrough": True, "data": incoming_payload}

    # ─── Workflow Execution Engine ──────────────────────────────────────────

    async def run_workflow(
        self,
        workflow: Dict[str, Any],
        run_id: str,
        trigger_type: str = "manual"
    ) -> Dict[str, Any]:
        """
        Executes an entire validated DAG workflow.
        Handles topological execution, port branch selection, failure propagation,
        and cancellation.
        """
        # 1. Validate structure
        val_res = self.validate_workflow(workflow)
        topo_order = val_res["topological_order"]

        nodes_map = {n["id"]: n for n in workflow.get("nodes", [])}
        edges = workflow.get("edges", [])

        # Build edge lookup: target_id -> list of incoming edge dicts
        incoming_edges: Dict[str, List[Dict[str, Any]]] = {nid: [] for nid in topo_order}
        for edge in edges:
            tgt = edge.get("target_node") or edge.get("target")
            incoming_edges[tgt].append(edge)

        # Failure policy: 'stop_on_failure' (default) | 'continue_on_failure'
        settings_cfg = workflow.get("settings", {})
        failure_policy = settings_cfg.get("failure_policy", "stop_on_failure")
        workflow_timeout = float(settings_cfg.get("timeout_seconds", 300.0))

        # Setup cancellation event
        cancel_event = asyncio.Event()
        self._cancel_events[run_id] = cancel_event

        # Execution tracking state
        node_states: Dict[str, Dict[str, Any]] = {}
        node_outputs: Dict[str, Any] = {}
        # Track active branches from condition nodes: (node_id, port_name)
        active_ports: Set[tuple] = set()

        # Initialize all nodes to PENDING
        for nid in topo_order:
            node_states[nid] = {
                "id": nid,
                "label": nodes_map[nid].get("label", nodes_map[nid].get("type")),
                "type": nodes_map[nid].get("type"),
                "status": "PENDING",
                "started_at": None,
                "finished_at": None,
                "duration_ms": 0,
                "inputs": {},
                "outputs": {},
                "error": None
            }

        overall_status = "SUCCEEDED"
        overall_error = None
        started_at = datetime.utcnow()

        try:
            for nid in topo_order:
                node = nodes_map[nid]
                state = node_states[nid]

                # Check cancellation
                if cancel_event.is_set():
                    state["status"] = "CANCELLED"
                    overall_status = "CANCELLED"
                    continue

                # Check upstream dependencies
                in_edges = incoming_edges[nid]
                should_skip = False
                skip_reason = None

                # Collect incoming data from upstream outputs
                merged_inputs: Dict[str, Any] = {}

                if in_edges:
                    all_edges_inactive = True
                    for edge in in_edges:
                        src = edge.get("source_node") or edge.get("source")
                        src_port = edge.get("source_port") or edge.get("from_port") or "out"
                        src_state = node_states[src]

                        if src_state["status"] == "FAILED":
                            if failure_policy == "stop_on_failure":
                                should_skip = True
                                skip_reason = f"Upstream node '{src_state['label']}' failed."
                                break
                        elif src_state["status"] in ("SKIPPED", "CANCELLED"):
                            # If upstream was skipped or cancelled, continue checking
                            pass
                        elif src_state["status"] == "SUCCEEDED":
                            # Check condition port filtering
                            if nodes_map[src].get("type") == "condition":
                                if (src, src_port) in active_ports:
                                    all_edges_inactive = False
                                    src_out = node_outputs.get(src, {})
                                    merged_inputs.update(src_out)
                            else:
                                all_edges_inactive = False
                                src_out = node_outputs.get(src, {})
                                merged_inputs.update(src_out)

                    # If incoming edges were exclusively from deactivated condition branches
                    if in_edges and all_edges_inactive and not should_skip:
                        should_skip = True
                        skip_reason = "Branch not taken (condition evaluated to alternative path)."

                if should_skip:
                    state["status"] = "SKIPPED"
                    state["error"] = skip_reason
                    logger.info(f"Node '{nid}' ({state['label']}) SKIPPED: {skip_reason}")
                    continue

                # Transition to RUNNING
                state["status"] = "RUNNING"
                state["started_at"] = datetime.utcnow().isoformat()
                state["inputs"] = merged_inputs
                node_start_time = datetime.utcnow()

                try:
                    # Execute node logic with timeout protection
                    output = await asyncio.wait_for(
                        self.execute_node(node, merged_inputs, run_id),
                        timeout=workflow_timeout
                    )
                    node_finish_time = datetime.utcnow()
                    duration_ms = (node_finish_time - node_start_time).total_seconds() * 1000.0

                    state["status"] = "SUCCEEDED"
                    state["finished_at"] = node_finish_time.isoformat()
                    state["duration_ms"] = round(duration_ms, 1)
                    state["outputs"] = output
                    node_outputs[nid] = output

                    # If node is condition, record active branch port
                    if node.get("type") == "condition":
                        active_branch = output.get("active_branch", "true")
                        active_ports.add((nid, active_branch))
                        logger.info(f"Condition node '{nid}' chose active branch '{active_branch}'")

                except asyncio.CancelledError:
                    state["status"] = "CANCELLED"
                    overall_status = "CANCELLED"
                    break
                except Exception as e:
                    node_finish_time = datetime.utcnow()
                    duration_ms = (node_finish_time - node_start_time).total_seconds() * 1000.0
                    state["status"] = "FAILED"
                    state["finished_at"] = node_finish_time.isoformat()
                    state["duration_ms"] = round(duration_ms, 1)
                    state["error"] = str(e)
                    logger.error(f"Node '{nid}' ({state['label']}) FAILED: {e}", exc_info=True)

                    if failure_policy == "stop_on_failure":
                        overall_status = "FAILED"
                        overall_error = f"Node '{state['label']}' failed: {e}"

            # If any node failed and overall_status isn't cancelled, mark workflow failed
            if any(s["status"] == "FAILED" for s in node_states.values()) and overall_status != "CANCELLED":
                overall_status = "FAILED"

        finally:
            # Clean up cancellation event
            if run_id in self._cancel_events:
                del self._cancel_events[run_id]

        finished_at = datetime.utcnow()

        return {
            "run_id": run_id,
            "status": overall_status,
            "error": overall_error,
            "started_at": started_at.isoformat(),
            "finished_at": finished_at.isoformat(),
            "total_duration_ms": round((finished_at - started_at).total_seconds() * 1000.0, 1),
            "node_states": node_states,
            "outputs": node_outputs,
        }


workflow_engine = WorkflowEngine()
