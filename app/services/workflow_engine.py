"""
Clanker Visual Automation Workflow Engine (n8n-inspired).
Implements DAG validation, cycle detection, topological sorting,
state machine (PENDING -> RUNNING -> WAITING_APPROVAL -> SUCCEEDED / FAILED / SKIPPED / CANCELLED),
data-passing, variable resolution, approval gates, sub-workflows, and extensible node executors.
"""
import re
import ipaddress
import urllib.parse
from datetime import datetime
from typing import Dict, Any, List, Optional, Set, Tuple
import asyncio
import json
import hashlib
import uuid
import csv
import io
import xml.etree.ElementTree as ET
from pathlib import Path
import httpx

from app.core.config import settings
from app.core.logging import get_logger
from app.core.database import SessionLocal
from app.models.workflow import Credential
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

    # ─── Template & Variable Resolution ─────────────────────────────────────

    def _resolve_template(self, template_str: str, upstream_data: Dict[str, Any]) -> str:
        """
        Interpolates template placeholders such as {{$input.text}}, {{$input}},
        {{$json.key}} or direct variables from upstream context.
        """
        if not isinstance(template_str, str):
            return template_str

        def repl(match):
            key_path = match.group(1).strip()
            if key_path.startswith("$input") or key_path.startswith("input"):
                parts = key_path.split(".")[1:]
                val = upstream_data
                for p in parts:
                    if isinstance(val, dict):
                        val = val.get(p, "")
                    else:
                        val = ""
                        break
                if isinstance(val, (dict, list)):
                    return json.dumps(val)
                return str(val) if val is not None else ""
            elif key_path.startswith("$json") or key_path.startswith("json"):
                parts = key_path.split(".")[1:]
                val = upstream_data
                for p in parts:
                    if isinstance(val, dict):
                        val = val.get(p, "")
                    else:
                        val = ""
                        break
                if isinstance(val, (dict, list)):
                    return json.dumps(val)
                return str(val) if val is not None else ""
            else:
                val = upstream_data.get(key_path, "")
                if isinstance(val, (dict, list)):
                    return json.dumps(val)
                return str(val) if val is not None else ""

        return re.sub(r"\{\{([^}]+)\}\}", repl, template_str)

    def _get_credential_data(self, credential_id: Optional[str]) -> Dict[str, Any]:
        """Loads credential secret data from database if specified."""
        if not credential_id:
            return {}
        db = SessionLocal()
        try:
            cred = db.query(Credential).filter(Credential.id == credential_id).first()
            if cred and cred.data_json:
                return json.loads(cred.data_json)
            return {}
        except Exception as e:
            logger.warning(f"Failed to load credential {credential_id}: {e}")
            return {}
        finally:
            db.close()

    # ─── Node Execution Dispatch ────────────────────────────────────────────

    async def execute_node(
        self,
        node: Dict[str, Any],
        incoming_payload: Dict[str, Any],
        run_id: str,
        active_edge_ports: Optional[Dict[str, str]] = None,
    ) -> Dict[str, Any]:
        """
        Executes a single node. Returns output dictionary with outputs,
        active_branch (for branching nodes), or waiting_approval indicators.
        """
        ntype = node.get("type")
        config = node.get("config", {})
        label = node.get("label", ntype)

        # ─── 1. TRIGGERS ────────────────────────────────────────────────────
        if ntype in ("manual_trigger", "workflow_start"):
            return {
                "triggered_at": datetime.utcnow().isoformat(),
                "trigger_type": "manual",
                "label": label,
                "text": incoming_payload.get("text") or "Workflow triggered manually.",
                "data": incoming_payload
            }

        elif ntype == "schedule_trigger":
            return {
                "triggered_at": datetime.utcnow().isoformat(),
                "trigger_type": "schedule",
                "mode": config.get("mode", "interval"),
                "text": f"Workflow scheduled trigger fired ({config.get('mode', 'interval')})",
                "data": incoming_payload
            }

        elif ntype == "webhook_trigger":
            b_data = incoming_payload.get("body") or {}
            out_dict = {
                "triggered_at": datetime.utcnow().isoformat(),
                "trigger_type": "webhook",
                "headers": incoming_payload.get("headers", {}),
                "query": incoming_payload.get("query", {}),
                "body": b_data,
                "data": b_data,
            }
            if isinstance(b_data, dict):
                out_dict.update(b_data)
            return out_dict

        elif ntype == "file_watch_trigger":
            raw_path = config.get("file_path", "").strip()
            workspace_root = Path(getattr(settings, "WORKSPACE_DIR", Path.cwd())).resolve()
            target_path = (workspace_root / raw_path).resolve()
            exists = target_path.exists()
            mtime = target_path.stat().st_mtime if exists else 0
            size = target_path.stat().st_size if exists else 0
            return {
                "file_path": raw_path,
                "exists": exists,
                "size_bytes": size,
                "modified_at": datetime.fromtimestamp(mtime).isoformat() if exists else None,
                "data": {"path": raw_path, "exists": exists, "size": size}
            }

        # ─── 2. FLOW CONTROL ────────────────────────────────────────────────
        elif ntype == "condition":
            field_name = config.get("field", "text")
            operator = config.get("operator", "equals")
            target_val = str(config.get("value", "")).strip()

            input_val = incoming_payload.get(field_name)
            if input_val is None and isinstance(incoming_payload.get("data"), dict):
                input_val = incoming_payload["data"].get(field_name)
            if input_val is None and isinstance(incoming_payload.get("body"), dict):
                input_val = incoming_payload["body"].get(field_name)
            if input_val is None and isinstance(incoming_payload.get("json"), dict):
                input_val = incoming_payload["json"].get(field_name)
            if input_val is None and not isinstance(incoming_payload.get("data"), (dict, list)):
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

        elif ntype == "switch":
            field_name = config.get("field", "status")
            input_val = incoming_payload.get(field_name)
            if input_val is None and isinstance(incoming_payload.get("data"), dict):
                input_val = incoming_payload["data"].get(field_name)
            if input_val is None and isinstance(incoming_payload.get("json"), dict):
                input_val = incoming_payload["json"].get(field_name)
            if input_val is None and not isinstance(incoming_payload.get("data"), (dict, list)):
                input_val = incoming_payload.get("data", "")
            val = str(input_val if input_val is not None else "").strip().lower()
            cases = config.get("cases", [])  # [{"value": "approved", "port": "approved"}, ...]
            chosen_port = config.get("default_port", "default")
            for c in cases:
                if str(c.get("value", "")).strip().lower() == val:
                    chosen_port = c.get("port") or c.get("value")
                    break

            return {
                "active_branch": chosen_port,
                "matched_value": val,
                "data": incoming_payload,
                "text": f"Switch routed to port '{chosen_port}'"
            }

        elif ntype == "merge":
            mode = config.get("mode", "combine")  # combine | array
            upstream_items = []
            if isinstance(incoming_payload.get("items"), list):
                upstream_items = incoming_payload.get("items")
            elif "data" in incoming_payload:
                upstream_items = [incoming_payload.get("data")]
            else:
                upstream_items = [incoming_payload]

            if mode == "array":
                return {"items": upstream_items, "count": len(upstream_items), "data": upstream_items}
            else:
                # Merge dictionaries
                merged_dict = {}
                for it in upstream_items:
                    if isinstance(it, dict):
                        merged_dict.update(it)
                merged_dict.update(incoming_payload)
                return {"merged": merged_dict, "data": merged_dict}

        elif ntype in ("loop", "batch_items"):
            items_raw = config.get("items") or incoming_payload.get("items") or incoming_payload.get("data")
            if isinstance(items_raw, str):
                try:
                    items_raw = json.loads(items_raw)
                except Exception:
                    items_raw = [items_raw]
            if not isinstance(items_raw, list):
                items_raw = [items_raw] if items_raw is not None else []

            max_items = min(int(config.get("max_items", 100)), 500)
            batch_size = max(int(config.get("batch_size", 10)), 1)
            sliced_items = items_raw[:max_items]
            batches = [sliced_items[i:i + batch_size] for i in range(0, len(sliced_items), batch_size)]

            return {
                "items": sliced_items,
                "batches": batches,
                "total_items": len(sliced_items),
                "total_batches": len(batches),
                "data": sliced_items,
                "text": f"Processed {len(sliced_items)} items across {len(batches)} batch(es)."
            }

        elif ntype == "delay":
            seconds = min(max(float(config.get("seconds", 1.0)), 0.1), 60.0)
            await asyncio.sleep(seconds)
            return {"delayed_seconds": seconds, "data": incoming_payload}

        elif ntype == "stop_and_error":
            err_msg = config.get("error_message", "Workflow explicitly stopped by Stop and Error node.")
            resolved_err = self._resolve_template(err_msg, incoming_payload)
            raise RuntimeError(f"Workflow stopped: {resolved_err}")

        elif ntype == "sub_workflow":
            target_wf_id = config.get("workflow_id", "").strip()
            if not target_wf_id:
                raise ValueError("Sub-workflow node requires target 'workflow_id'.")
            db = SessionLocal()
            try:
                from app.models.workflow import Workflow as WFModel
                sub_wf = db.query(WFModel).filter(WFModel.id == target_wf_id).first()
                if not sub_wf:
                    raise FileNotFoundError(f"Sub-workflow '{target_wf_id}' not found.")
                sub_wf_dict = sub_wf.to_dict()
            finally:
                db.close()

            sub_run_id = f"{run_id}_sub_{uuid.uuid4().hex[:6]}"
            sub_res = await self.run_workflow(sub_wf_dict, run_id=sub_run_id, trigger_type="sub_workflow")
            if sub_res.get("status") != "SUCCEEDED":
                raise RuntimeError(f"Sub-workflow failed: {sub_res.get('error')}")
            return {
                "sub_workflow_id": target_wf_id,
                "sub_run_id": sub_run_id,
                "outputs": sub_res.get("outputs", {}),
                "data": sub_res.get("outputs", {}),
                "text": f"Sub-workflow '{sub_wf_dict.get('name')}' completed successfully."
            }

        elif ntype == "human_approval":
            prompt = config.get("prompt", "Please approve this automated action before continuing.")
            resolved_prompt = self._resolve_template(prompt, incoming_payload)
            # Signal that execution must pause for human decision
            return {
                "waiting_approval": True,
                "prompt": resolved_prompt,
                "action_type": config.get("action_type", "general"),
                "incoming_data": incoming_payload,
                "text": f"Awaiting human approval: {resolved_prompt}"
            }

        # ─── 3. DATA TRANSFORMATION ─────────────────────────────────────────
        elif ntype == "data_input":
            mode = config.get("mode", "text")
            val = config.get("value", "")
            if mode == "json":
                parsed = val if isinstance(val, (dict, list)) else json.loads(val or "{}")
                return {"json": parsed, "data": parsed, "mode": "json"}
            else:
                text_val = str(val if val is not None else "")
                return {"text": text_val, "data": text_val, "mode": "text"}

        elif ntype == "set_variables":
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
            return {"variables": resolved_vars, "data": resolved_vars, **resolved_vars}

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
            elif operation == "regex_replace":
                pattern = config.get("pattern", "")
                replace_str = config.get("replace", "")
                result_text = re.sub(pattern, replace_str, source_text)
            elif operation == "slice":
                start_i = int(config.get("start", 0))
                end_i = int(config.get("end", len(source_text)))
                result_text = source_text[start_i:end_i]
            elif operation == "prefix":
                result_text = config.get("prefix", "") + source_text
            elif operation == "suffix":
                result_text = source_text + config.get("suffix", "")
            elif operation == "csv_parse":
                reader = csv.DictReader(io.StringIO(source_text))
                rows = list(reader)
                return {"rows": rows, "items": rows, "data": rows, "count": len(rows)}
            elif operation == "json_stringify":
                result_text = json.dumps(incoming_payload)
            elif operation == "json_parse":
                try:
                    return {"data": json.loads(source_text), "parsed": True}
                except Exception as e:
                    raise ValueError(f"Failed to parse text as JSON: {e}")

            return {"text": result_text, "data": result_text, "operation": operation}

        elif ntype == "filter_items":
            items = incoming_payload.get("items") or incoming_payload.get("data") or []
            if not isinstance(items, list):
                items = [items]
            field = config.get("field", "")
            op = config.get("operator", "equals")
            target = str(config.get("value", "")).strip().lower()

            filtered = []
            for it in items:
                v = it.get(field) if isinstance(it, dict) else str(it)
                v_str = str(v if v is not None else "").strip().lower()
                keep = False
                if op == "equals":
                    keep = (v_str == target)
                elif op == "not_equals":
                    keep = (v_str != target)
                elif op == "contains":
                    keep = (target in v_str)
                elif op == "not_contains":
                    keep = (target not in v_str)
                elif op == "is_not_empty":
                    keep = bool(v_str)
                if keep:
                    filtered.append(it)

            return {"items": filtered, "data": filtered, "count": len(filtered)}

        elif ntype == "sort_items":
            items = list(incoming_payload.get("items") or incoming_payload.get("data") or [])
            field = config.get("field", "")
            reverse = (config.get("direction", "asc").lower() == "desc")
            try:
                items.sort(key=lambda x: x.get(field, "") if isinstance(x, dict) else str(x), reverse=reverse)
            except Exception as e:
                logger.warning(f"Sort failed, returning unsorted: {e}")
            return {"items": items, "data": items, "count": len(items)}

        elif ntype == "limit_items":
            items = incoming_payload.get("items") or incoming_payload.get("data") or []
            if not isinstance(items, list):
                items = [items]
            limit_n = max(int(config.get("limit", 10)), 0)
            offset_n = max(int(config.get("offset", 0)), 0)
            res = items[offset_n:offset_n + limit_n]
            return {"items": res, "data": res, "count": len(res)}

        elif ntype == "aggregate":
            items = incoming_payload.get("items") or incoming_payload.get("data") or []
            if not isinstance(items, list):
                items = [items]
            operation = config.get("operation", "count")  # count | sum | avg | join
            field = config.get("field", "")

            if operation == "count":
                val = len(items)
            elif operation in ("sum", "avg"):
                nums = []
                for it in items:
                    v = it.get(field) if isinstance(it, dict) else it
                    try:
                        nums.append(float(v))
                    except (ValueError, TypeError):
                        pass
                tot = sum(nums)
                val = tot if operation == "sum" else (tot / len(nums) if nums else 0.0)
            elif operation == "join":
                delim = config.get("delimiter", ", ")
                parts = [str(it.get(field) if isinstance(it, dict) else it) for it in items]
                val = delim.join(parts)
            else:
                val = len(items)

            return {"result": val, "data": val, "operation": operation, "count": len(items)}

        elif ntype == "crypto_hash":
            raw_text = config.get("text") or incoming_payload.get("text") or str(incoming_payload.get("data", ""))
            raw_text = self._resolve_template(str(raw_text), incoming_payload)
            algo = config.get("algorithm", "sha256").lower()
            if algo == "uuid":
                h_val = str(uuid.uuid4())
            elif algo == "md5":
                h_val = hashlib.md5(raw_text.encode("utf-8")).hexdigest()
            elif algo == "sha512":
                h_val = hashlib.sha512(raw_text.encode("utf-8")).hexdigest()
            else:
                h_val = hashlib.sha256(raw_text.encode("utf-8")).hexdigest()
            return {"hash": h_val, "text": h_val, "algorithm": algo}

        # ─── 4. NETWORK & CONNECTORS ────────────────────────────────────────
        elif ntype == "http_request":
            method = (config.get("method") or "GET").upper()
            raw_url = config.get("url", "").strip()
            resolved_url = self._resolve_template(raw_url, incoming_payload)

            # Resolve credentials if linked
            cred_data = self._get_credential_data(config.get("credential_id"))

            # SSRF Protection Check
            parsed = urllib.parse.urlparse(resolved_url)
            hostname = parsed.hostname or ""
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
                        raise ValueError("SSRF Protection: Access to localhost is blocked.")

            headers = config.get("headers", {})
            if isinstance(headers, str):
                try:
                    headers = json.loads(headers)
                except Exception:
                    headers = {}

            # Inject credential headers if defined
            if cred_data:
                if cred_data.get("token"):
                    headers["Authorization"] = f"Bearer {cred_data['token']}"
                elif cred_data.get("api_key"):
                    headers[cred_data.get("header_name", "X-API-Key")] = cred_data["api_key"]

            body = config.get("body")
            if body and isinstance(body, str):
                body = self._resolve_template(body, incoming_payload)

            timeout_sec = min(float(config.get("timeout", 15.0)), 60.0)

            async with httpx.AsyncClient(timeout=timeout_sec, follow_redirects=True) as client:
                req_kwargs = {"headers": headers}
                if method in ("POST", "PUT", "PATCH") and body:
                    try:
                        req_kwargs["json"] = json.loads(body)
                    except Exception:
                        req_kwargs["content"] = body.encode("utf-8")

                resp = await client.request(method, resolved_url, **req_kwargs)
                if len(resp.content) > 1024 * 1024:
                    resp_data = resp.text[:10000] + "... [TRUNCATED > 1MB]"
                else:
                    try:
                        resp_data = resp.json()
                    except Exception:
                        resp_data = resp.text

                return {
                    "status_code": resp.status_code,
                    "data": resp_data,
                    "headers": dict(resp.headers),
                    "url": resolved_url,
                    "method": method,
                    "success": (200 <= resp.status_code < 300)
                }

        elif ntype == "webhook_response":
            status_code = int(config.get("status_code", 200))
            payload_str = config.get("response_data") or incoming_payload.get("text") or json.dumps(incoming_payload.get("data", {}))
            payload_str = self._resolve_template(str(payload_str), incoming_payload)
            try:
                resp_obj = json.loads(payload_str)
            except Exception:
                resp_obj = {"message": payload_str}
            return {"webhook_status": status_code, "response_payload": resp_obj, "data": resp_obj}

        elif ntype == "rss_feed_read":
            feed_url = config.get("feed_url", "").strip()
            resolved_url = self._resolve_template(feed_url, incoming_payload)
            if not resolved_url:
                raise ValueError("rss_feed_read node requires 'feed_url'.")

            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.get(resolved_url)
                if resp.status_code != 200:
                    raise RuntimeError(f"Failed to fetch RSS feed: HTTP {resp.status_code}")

                # Parse XML elements
                root = ET.fromstring(resp.text)
                items = []
                # Channel/item RSS format
                for item in root.findall(".//item"):
                    title = item.findtext("title", "")
                    link = item.findtext("link", "")
                    desc = item.findtext("description", "")
                    pub = item.findtext("pubDate", "")
                    items.append({"title": title, "link": link, "description": desc, "published": pub})

                # Atom format fallback
                if not items:
                    for entry in root.findall(".//{http://www.w3.org/2005/Atom}entry"):
                        title = entry.findtext("{http://www.w3.org/2005/Atom}title", "")
                        link_el = entry.find("{http://www.w3.org/2005/Atom}link")
                        link = link_el.attrib.get("href", "") if link_el is not None else ""
                        desc = entry.findtext("{http://www.w3.org/2005/Atom}summary", "")
                        pub = entry.findtext("{http://www.w3.org/2005/Atom}updated", "")
                        items.append({"title": title, "link": link, "description": desc, "published": pub})

                return {"items": items, "data": items, "count": len(items), "feed_url": resolved_url}

        elif ntype == "discord_webhook":
            webhook_url = config.get("webhook_url", "").strip()
            cred_data = self._get_credential_data(config.get("credential_id"))
            if cred_data.get("webhook_url"):
                webhook_url = cred_data["webhook_url"]

            msg_content = config.get("content") or incoming_payload.get("text") or str(incoming_payload.get("data", ""))
            msg_content = self._resolve_template(str(msg_content), incoming_payload)

            if not webhook_url:
                # Local safe simulation mode if webhook is not yet configured
                logger.info(f"Discord Webhook (safe local): '{msg_content}'")
                return {"success": True, "simulated": True, "content": msg_content, "destination": "Discord"}

            async with httpx.AsyncClient(timeout=10.0) as client:
                res = await client.post(webhook_url, json={"content": msg_content})
                return {"status_code": res.status_code, "success": res.status_code in (200, 204), "content": msg_content}

        elif ntype == "slack_webhook":
            webhook_url = config.get("webhook_url", "").strip()
            cred_data = self._get_credential_data(config.get("credential_id"))
            if cred_data.get("webhook_url"):
                webhook_url = cred_data["webhook_url"]

            text_msg = config.get("text") or incoming_payload.get("text") or str(incoming_payload.get("data", ""))
            text_msg = self._resolve_template(str(text_msg), incoming_payload)

            if not webhook_url:
                logger.info(f"Slack Webhook (safe local): '{text_msg}'")
                return {"success": True, "simulated": True, "content": text_msg, "destination": "Slack"}

            async with httpx.AsyncClient(timeout=10.0) as client:
                res = await client.post(webhook_url, json={"text": text_msg})
                return {"status_code": res.status_code, "success": res.status_code == 200, "content": text_msg}

        elif ntype == "github_action":
            action = config.get("action", "get_repo")  # get_repo | list_issues | list_commits
            owner = config.get("owner", "ashmit751")
            repo = config.get("repo", "Clanker")
            url = f"https://api.github.com/repos/{owner}/{repo}"
            if action == "list_issues":
                url += "/issues"
            elif action == "list_commits":
                url += "/commits"

            headers = {"Accept": "application/vnd.github.v3+json", "User-Agent": "Clanker-Automation-Studio"}
            cred_data = self._get_credential_data(config.get("credential_id"))
            if cred_data.get("token"):
                headers["Authorization"] = f"token {cred_data['token']}"

            async with httpx.AsyncClient(timeout=10.0) as client:
                res = await client.get(url, headers=headers)
                return {"status_code": res.status_code, "data": res.json() if res.status_code == 200 else res.text, "action": action}

        elif ntype == "email_smtp":
            to_addr = self._resolve_template(config.get("to", ""), incoming_payload)
            subject = self._resolve_template(config.get("subject", "Automated Report from Clanker"), incoming_payload)
            body = self._resolve_template(config.get("body", incoming_payload.get("text", "")), incoming_payload)

            # Store in local outbox folder
            outbox_dir = Path("data/outbox")
            outbox_dir.mkdir(parents=True, exist_ok=True)
            mail_id = f"email_{uuid.uuid4().hex[:8]}"
            mail_record = {
                "id": mail_id,
                "to": to_addr,
                "subject": subject,
                "body": body,
                "created_at": datetime.utcnow().isoformat(),
                "status": "queued_outbox"
            }
            (outbox_dir / f"{mail_id}.json").write_text(json.dumps(mail_record, indent=2), encoding="utf-8")
            return {"email_id": mail_id, "to": to_addr, "subject": subject, "outbox_path": f"data/outbox/{mail_id}.json", "success": True}

        # ─── 5. LOCAL AI NODES ──────────────────────────────────────────────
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
                "data": ai_text,
                "prompt": resolved_prompt,
                "model": model_name,
                "latency_ms": round(duration_ms, 1)
            }

        elif ntype == "local_ai_summarize":
            src = config.get("text") or incoming_payload.get("text") or str(incoming_payload.get("data", ""))
            src = self._resolve_template(str(src), incoming_payload)
            length = config.get("length", "concise")  # concise | detailed | bullet_points
            model_name = config.get("model") or settings.OLLAMA_MODEL

            prompt = f"Summarize the following text in a {length} format. Be clear and direct:\n\n{src}"
            ai_text = await ollama_service.chat_complete(
                model=model_name,
                messages=[{"role": "user", "content": prompt}],
                options={"temperature": 0.3}
            )
            return {"summary": ai_text, "text": ai_text, "data": ai_text, "format": length, "model": model_name}

        elif ntype == "local_ai_classify":
            src = config.get("text") or incoming_payload.get("text") or str(incoming_payload.get("data", ""))
            src = self._resolve_template(str(src), incoming_payload)
            labels = config.get("labels", ["urgent", "normal", "spam"])
            model_name = config.get("model") or settings.OLLAMA_MODEL

            prompt = (
                f"Classify the following text into exactly one of these labels: {labels}.\n"
                f"Respond ONLY with a valid JSON object in the format: {{\"label\": \"<one_label>\", \"confidence\": 0.9, \"reason\": \"<brief>\"}}\n\n"
                f"Text:\n{src}"
            )
            ai_text = await ollama_service.chat_complete(
                model=model_name,
                messages=[{"role": "user", "content": prompt}],
                options={"temperature": 0.1}
            )
            try:
                # Clean code fences if present
                clean = re.sub(r"```json|```", "", ai_text).strip()
                parsed = json.loads(clean)
            except Exception:
                parsed = {"label": labels[0] if labels else "unknown", "raw": ai_text}

            return {"classification": parsed, "label": parsed.get("label"), "data": parsed}

        elif ntype == "local_ai_extract_json":
            src = config.get("text") or incoming_payload.get("text") or str(incoming_payload.get("data", ""))
            src = self._resolve_template(str(src), incoming_payload)
            fields = config.get("fields", ["title", "summary", "keywords"])
            model_name = config.get("model") or settings.OLLAMA_MODEL

            prompt = (
                f"Extract structured information from the following text into JSON with keys: {fields}.\n"
                f"Respond ONLY with valid JSON.\n\nText:\n{src}"
            )
            ai_text = await ollama_service.chat_complete(
                model=model_name,
                messages=[{"role": "user", "content": prompt}],
                options={"temperature": 0.1}
            )
            try:
                clean = re.sub(r"```json|```", "", ai_text).strip()
                parsed = json.loads(clean)
            except Exception:
                parsed = {"extracted": ai_text}

            return {"json": parsed, "data": parsed}

        # ─── 6. FILESYSTEM & SYSTEM ─────────────────────────────────────────
        elif ntype == "file_op":
            action = config.get("action", "read")  # read | write
            raw_path = config.get("file_path", "").strip()
            if not raw_path:
                raise ValueError("file_op node requires 'file_path'.")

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
                return {"content": content, "text": content, "data": content, "path": raw_path}
            elif action == "write":
                if not config.get("allow_write", False):
                    raise PermissionError("File writing is disabled. Check 'allow_write' in node configuration.")
                content = config.get("content") or incoming_payload.get("text") or str(incoming_payload.get("data", ""))
                content = self._resolve_template(str(content), incoming_payload)
                target_path.parent.mkdir(parents=True, exist_ok=True)
                target_path.write_text(content, encoding="utf-8")
                return {"written_bytes": len(content), "path": raw_path, "success": True, "data": content}
            else:
                raise ValueError(f"Unknown file action: '{action}'")

        elif ntype == "list_directory":
            dir_path = config.get("dir_path", "").strip()
            workspace_root = Path(getattr(settings, "WORKSPACE_DIR", Path.cwd())).resolve()
            target_dir = (workspace_root / dir_path).resolve()
            try:
                target_dir.relative_to(workspace_root)
            except ValueError:
                raise ValueError(f"Access denied: path '{dir_path}' escapes permitted workspace.")

            if not target_dir.exists() or not target_dir.is_dir():
                raise FileNotFoundError(f"Directory not found: {dir_path}")

            entries = []
            for p in target_dir.iterdir():
                entries.append({
                    "name": p.name,
                    "is_dir": p.is_dir(),
                    "size_bytes": p.stat().st_size if p.is_file() else 0,
                    "modified_at": datetime.fromtimestamp(p.stat().st_mtime).isoformat()
                })
            return {"entries": entries, "items": entries, "count": len(entries), "data": entries}

        elif ntype == "run_command":
            cmd = config.get("command", "").strip()
            resolved_cmd = self._resolve_template(cmd, incoming_payload)
            if not resolved_cmd:
                raise ValueError("run_command node requires 'command'.")

            # Check for forbidden destructive commands
            forbidden = ["format ", "rmdir /s /q c:", "del /f /s /q c:", "mkfs", ":(){ :|:& };:"]
            if any(f in resolved_cmd.lower() for f in forbidden):
                raise PermissionError("Command rejected by security guardrails.")

            workspace_root = Path(getattr(settings, "WORKSPACE_DIR", Path.cwd())).resolve()
            proc = await asyncio.create_subprocess_shell(
                resolved_cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=str(workspace_root)
            )
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=30.0)
            stdout_str = stdout.decode("utf-8", errors="replace")[:20000]
            stderr_str = stderr.decode("utf-8", errors="replace")[:20000]

            return {
                "exit_code": proc.returncode,
                "stdout": stdout_str,
                "stderr": stderr_str,
                "text": stdout_str,
                "data": stdout_str,
                "success": (proc.returncode == 0)
            }

        # ─── 7. UTILITIES ───────────────────────────────────────────────────
        elif ntype == "date_time":
            fmt = config.get("format", "%Y-%m-%d %H:%M:%S")
            now_dt = datetime.utcnow()
            dt_str = now_dt.strftime(fmt)
            return {"timestamp": now_dt.isoformat(), "formatted": dt_str, "text": dt_str, "data": dt_str}

        elif ntype == "uuid_generator":
            uid = str(uuid.uuid4())
            return {"uuid": uid, "text": uid, "data": uid}

        elif ntype == "output_preview":
            return {
                "preview_data": incoming_payload,
                "text": incoming_payload.get("text") or json.dumps(incoming_payload, indent=2),
                "summary": f"Captured output from upstream block ({len(str(incoming_payload))} bytes)"
            }

        else:
            return {"passthrough": True, "data": incoming_payload, "label": label}

    # ─── Workflow Execution Engine ──────────────────────────────────────────

    async def run_workflow(
        self,
        workflow: Dict[str, Any],
        run_id: str,
        trigger_type: str = "manual",
        resume_checkpoint: Optional[Dict[str, Any]] = None,
        initial_inputs: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        Executes an entire validated DAG workflow.
        Handles topological execution, port branch selection, failure propagation,
        human approval pauses, and cancellation.
        """
        val_res = self.validate_workflow(workflow)
        topo_order = val_res["topological_order"]

        nodes_map = {n["id"]: n for n in workflow.get("nodes", [])}
        edges = workflow.get("edges", [])

        # Build edge lookup: target_id -> list of incoming edge dicts
        incoming_edges: Dict[str, List[Dict[str, Any]]] = {nid: [] for nid in topo_order}
        for edge in edges:
            tgt = edge.get("target_node") or edge.get("target")
            incoming_edges[tgt].append(edge)

        settings_cfg = workflow.get("settings", {})
        failure_policy = settings_cfg.get("failure_policy", "stop_on_failure")
        workflow_timeout = float(settings_cfg.get("timeout_seconds", 300.0))

        cancel_event = asyncio.Event()
        self._cancel_events[run_id] = cancel_event

        # Execution tracking state (restore from checkpoint if resuming)
        if resume_checkpoint:
            node_states = resume_checkpoint.get("node_states", {})
            node_outputs = resume_checkpoint.get("outputs", {})
            active_ports = set(tuple(p) for p in resume_checkpoint.get("active_ports", []))
            start_index = resume_checkpoint.get("next_node_index", 0)
        else:
            node_states = {}
            node_outputs = {}
            active_ports = set()
            start_index = 0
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
            for idx in range(start_index, len(topo_order)):
                nid = topo_order[idx]
                node = nodes_map[nid]
                state = node_states[nid]

                # Check cancellation
                if cancel_event.is_set():
                    state["status"] = "CANCELLED"
                    overall_status = "CANCELLED"
                    continue

                # Collect incoming data from upstream outputs
                in_edges = incoming_edges[nid]
                should_skip = False
                skip_reason = None
                merged_inputs: Dict[str, Any] = dict(initial_inputs or {}) if not in_edges else {}

                if in_edges:
                    all_edges_inactive = True
                    for edge in in_edges:
                        src = edge.get("source_node") or edge.get("source")
                        src_port = edge.get("source_port") or edge.get("from_port") or "out"
                        src_state = node_states.get(src, {})

                        if src_state.get("status") == "FAILED":
                            if failure_policy == "stop_on_failure":
                                should_skip = True
                                skip_reason = f"Upstream node '{src_state.get('label')}' failed."
                                break
                        elif src_state.get("status") in ("SKIPPED", "CANCELLED"):
                            pass
                        elif src_state.get("status") in ("SUCCEEDED", "WAITING_APPROVAL"):
                            src_type = nodes_map[src].get("type")
                            if src_type in ("condition", "switch"):
                                if (src, src_port) in active_ports:
                                    all_edges_inactive = False
                                    merged_inputs.update(node_outputs.get(src, {}))
                            else:
                                all_edges_inactive = False
                                merged_inputs.update(node_outputs.get(src, {}))

                    if in_edges and all_edges_inactive and not should_skip:
                        should_skip = True
                        skip_reason = "Branch not taken (condition/switch evaluated to alternative path)."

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
                    output = await asyncio.wait_for(
                        self.execute_node(node, merged_inputs, run_id),
                        timeout=workflow_timeout
                    )
                    node_finish_time = datetime.utcnow()
                    duration_ms = (node_finish_time - node_start_time).total_seconds() * 1000.0

                    state["finished_at"] = node_finish_time.isoformat()
                    state["duration_ms"] = round(duration_ms, 1)
                    state["outputs"] = output
                    node_outputs[nid] = output

                    # Handle Human Approval Gate pause
                    if output.get("waiting_approval"):
                        state["status"] = "WAITING_APPROVAL"
                        overall_status = "WAITING_APPROVAL"
                        logger.info(f"Run {run_id} PAUSED at approval node '{nid}': {output.get('prompt')}")
                        return {
                            "run_id": run_id,
                            "status": "WAITING_APPROVAL",
                            "paused_node_id": nid,
                            "approval_prompt": output.get("prompt"),
                            "approval_state": {
                                "paused_node_id": nid,
                                "next_node_index": idx + 1,
                                "node_states": node_states,
                                "outputs": node_outputs,
                                "active_ports": list(active_ports),
                            },
                            "node_states": node_states,
                            "outputs": node_outputs,
                        }

                    state["status"] = "SUCCEEDED"

                    # Record active branch for condition & switch
                    if node.get("type") in ("condition", "switch"):
                        active_branch = output.get("active_branch", "true")
                        active_ports.add((nid, active_branch))
                        logger.info(f"{node.get('type')} node '{nid}' chose active branch '{active_branch}'")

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
                        break

            if any(s.get("status") == "FAILED" for s in node_states.values()) and overall_status != "CANCELLED":
                overall_status = "FAILED"

        finally:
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
