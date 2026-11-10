"""
n8n Workflow Automation Integration Service for Clanker.
Manages local n8n daemon process, workflow management, webhook triggers,
execution tracking, and Ollama integration.
"""
import os
import json
import shutil
import sqlite3
import tempfile
import subprocess
import urllib.request
import urllib.error
from pathlib import Path
from typing import Dict, Any, List, Optional
from datetime import datetime

from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger(__name__)


class N8nService:
    """
    Authoritative manager for Clanker's local n8n automation engine.
    """

    def __init__(self, port: int = 5678, host: str = "127.0.0.1"):
        self.port = port
        self.host = host
        self.base_url = f"http://{host}:{port}"
        self._n8n_bin: Optional[str] = None
        self._db_path = Path.home() / ".n8n" / "database.sqlite"
        self._process: Optional[subprocess.Popen] = None

    def get_binary_path(self) -> Optional[str]:
        """Locate the n8n executable in PATH or standard install locations."""
        if self._n8n_bin and os.path.exists(self._n8n_bin):
            return self._n8n_bin

        found = shutil.which("n8n")
        if found:
            self._n8n_bin = found
            return found

        appdata = os.environ.get("APPDATA")
        if appdata:
            npm_bin = Path(appdata) / "npm" / "n8n.cmd"
            if npm_bin.exists():
                self._n8n_bin = str(npm_bin)
                return str(npm_bin)

        return None

    def is_installed(self) -> bool:
        """Check if n8n is installed and discoverable."""
        return self.get_binary_path() is not None

    def get_version(self) -> Optional[str]:
        """Detect the installed n8n version."""
        bin_path = self.get_binary_path()
        if not bin_path:
            return None
        try:
            res = subprocess.run(
                [bin_path, "--version"],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            out = res.stdout.strip() or res.stderr.strip()
            return out or None
        except Exception as e:
            logger.warning(f"Failed to query n8n version: {e}")
            return None

    def is_running(self) -> bool:
        """Check if local n8n server is actively responding on /healthz."""
        try:
            url = f"{self.base_url}/healthz"
            req = urllib.request.Request(url, method="GET")
            with urllib.request.urlopen(req, timeout=3) as resp:
                if resp.status == 200:
                    data = json.loads(resp.read().decode("utf-8"))
                    return data.get("status") == "ok"
        except Exception:
            return False
        return False

    def start(self) -> bool:
        """Start local n8n daemon process if not already running."""
        if self.is_running():
            logger.info("n8n is already running.")
            return True

        bin_path = self.get_binary_path()
        if not bin_path:
            logger.error("Cannot start n8n: executable not found.")
            return False

        env = os.environ.copy()
        env["N8N_PORT"] = str(self.port)
        env["N8N_LISTEN_ADDRESS"] = self.host
        env["N8N_DIAGNOSTICS_ENABLED"] = "false"
        env["WEBHOOK_URL"] = f"{self.base_url}/"

        try:
            # Start detached background process
            creation_flags = 0
            if os.name == "nt":
                creation_flags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS

            self._process = subprocess.Popen(
                [bin_path, "start"],
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=creation_flags,
            )
            logger.info(f"Spawned n8n background process PID {self._process.pid}")
            return True
        except Exception as e:
            logger.error(f"Failed to start n8n process: {e}")
            return False

    def stop(self) -> bool:
        """Stop local n8n process."""
        if self._process and self._process.poll() is None:
            self._process.terminate()
            try:
                self._process.wait(timeout=5)
            except Exception:
                self._process.kill()
            self._process = None
            logger.info("Stopped n8n process.")
            return True

        # On Windows, kill any lingering node process running n8n if needed
        if os.name == "nt":
            try:
                subprocess.run(
                    ["powershell", "-Command", "Get-Process -Name *node* | Where-Object { $_.CommandLine -like '*n8n*' } | Stop-Process -Force"],
                    capture_output=True,
                    check=False,
                )
            except Exception:
                pass
        return True

    def get_status(self) -> Dict[str, Any]:
        """Return runtime connection and workflow status of n8n."""
        installed = self.is_installed()
        running = self.is_running()
        version = self.get_version() if installed else None
        workflow_count = len(self.list_workflows()) if self._db_path.exists() else 0

        return {
            "installed": installed,
            "running": running,
            "version": version,
            "port": self.port,
            "host": self.host,
            "url": self.base_url,
            "database_path": str(self._db_path) if self._db_path.exists() else None,
            "workflow_count": workflow_count,
            "ollama_supported": True,
        }

    # ─── Workflow Management ──────────────────────────────────────────────────

    def list_workflows(self) -> List[Dict[str, Any]]:
        """List all workflows from n8n's SQLite database."""
        if not self._db_path.exists():
            return []

        try:
            conn = sqlite3.connect(f"file:{self._db_path}?mode=ro", uri=True)
            cursor = conn.cursor()
            rows = cursor.execute(
                "SELECT id, name, active, nodes, connections, settings, createdAt, updatedAt, description "
                "FROM workflow_entity WHERE isArchived = 0 ORDER BY updatedAt DESC"
            ).fetchall()

            workflows: List[Dict[str, Any]] = []
            for r in rows:
                try:
                    nodes = json.loads(r[3]) if r[3] else []
                except Exception:
                    nodes = []
                try:
                    connections = json.loads(r[4]) if r[4] else {}
                except Exception:
                    connections = {}
                try:
                    wf_settings = json.loads(r[5]) if r[5] else {}
                except Exception:
                    wf_settings = {}

                # Check if workflow has an active webhook trigger
                webhook_paths = []
                for n in nodes:
                    if n.get("type", "").endswith("webhook"):
                        params = n.get("parameters", {})
                        if params.get("path"):
                            webhook_paths.append(params.get("path"))

                workflows.append({
                    "id": str(r[0]),
                    "name": r[1],
                    "is_active": bool(r[2]),
                    "node_count": len(nodes),
                    "nodes": nodes,
                    "connections": connections,
                    "settings": wf_settings,
                    "webhook_paths": webhook_paths,
                    "created_at": r[6],
                    "updated_at": r[7],
                    "description": r[8] or "",
                })

            conn.close()
            return workflows
        except Exception as e:
            logger.warning(f"Error querying n8n workflows: {e}")
            return []

    def get_workflow(self, workflow_id: str) -> Optional[Dict[str, Any]]:
        """Retrieve a single n8n workflow by ID."""
        for wf in self.list_workflows():
            if wf["id"] == str(workflow_id):
                return wf
        return None

    def create_workflow(
        self,
        name: str,
        nodes: List[Dict[str, Any]],
        connections: Dict[str, Any],
        active: bool = False,
        description: str = "",
    ) -> Dict[str, Any]:
        """
        Create a new workflow in n8n by importing JSON via n8n CLI.
        """
        bin_path = self.get_binary_path()
        if not bin_path:
            raise RuntimeError("n8n executable not found.")

        wf_payload = {
            "name": name,
            "nodes": nodes,
            "connections": connections,
            "active": active,
            "description": description,
            "settings": {"executionOrder": "v1"},
        }

        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as f:
            json.dump(wf_payload, f, indent=2)
            tmp_path = f.name

        try:
            res = subprocess.run(
                [bin_path, "import:workflow", f"--input={tmp_path}"],
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            if res.returncode != 0:
                raise RuntimeError(f"n8n import:workflow failed: {res.stderr or res.stdout}")

            # Find the newly imported workflow by name
            workflows = self.list_workflows()
            for wf in workflows:
                if wf["name"] == name:
                    if active:
                        self.publish_workflow(wf["id"])
                        wf["is_active"] = True
                    return wf

            return {"name": name, "imported": True}
        finally:
            try:
                os.remove(tmp_path)
            except Exception:
                pass

    def publish_workflow(self, workflow_id: str) -> bool:
        """Activate / publish a workflow in n8n."""
        bin_path = self.get_binary_path()
        if not bin_path:
            return False
        try:
            res = subprocess.run(
                [bin_path, "publish:workflow", f"--id={workflow_id}"],
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
            return res.returncode == 0
        except Exception as e:
            logger.error(f"Failed to publish workflow {workflow_id}: {e}")
            return False

    def unpublish_workflow(self, workflow_id: str) -> bool:
        """Deactivate a workflow in n8n."""
        bin_path = self.get_binary_path()
        if not bin_path:
            return False
        try:
            res = subprocess.run(
                [bin_path, "unpublish:workflow", f"--id={workflow_id}"],
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
            return res.returncode == 0
        except Exception as e:
            logger.error(f"Failed to unpublish workflow {workflow_id}: {e}")
            return False

    def execute_workflow(
        self,
        workflow_id: str,
        payload: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        Trigger an n8n workflow execution.
        If the workflow has a webhook trigger, invokes it via HTTP.
        """
        wf = self.get_workflow(workflow_id)
        if not wf:
            return {"success": False, "error": f"Workflow '{workflow_id}' not found."}

        from app.services.event_service import event_service
        event_service.publish("workflow_triggered", {"workflow_id": workflow_id, "name": wf.get("name")})

        webhook_paths = wf.get("webhook_paths", [])
        if webhook_paths and self.is_running():
            path = webhook_paths[0]
            url = f"{self.base_url}/webhook/{path}"
            data_bytes = json.dumps(payload or {}).encode("utf-8")
            req = urllib.request.Request(
                url,
                data=data_bytes,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            try:
                with urllib.request.urlopen(req, timeout=30) as resp:
                    resp_text = resp.read().decode("utf-8", errors="replace")
                    try:
                        result_data = json.loads(resp_text)
                    except Exception:
                        result_data = {"raw": resp_text}
                    return {
                        "success": True,
                        "status": resp.status,
                        "method": "webhook",
                        "url": url,
                        "result": result_data,
                    }
            except urllib.error.HTTPError as e:
                err_text = e.read().decode("utf-8", errors="replace")
                return {"success": False, "error": f"HTTP {e.code}: {err_text}"}
            except Exception as e:
                return {"success": False, "error": f"Webhook execution error: {e}"}

        return {
            "success": False,
            "error": "Workflow does not have an active Webhook node or n8n is not currently running.",
        }

    def get_executions(
        self,
        workflow_id: Optional[str] = None,
        limit: int = 20,
    ) -> List[Dict[str, Any]]:
        """Query execution history from n8n's SQLite database."""
        if not self._db_path.exists():
            return []

        try:
            conn = sqlite3.connect(f"file:{self._db_path}?mode=ro", uri=True)
            cursor = conn.cursor()

            query = (
                "SELECT id, workflowId, status, finished, mode, startedAt, stoppedAt, createdAt "
                "FROM execution_entity "
            )
            params = []
            if workflow_id:
                query += "WHERE workflowId = ? "
                params.append(str(workflow_id))
            query += "ORDER BY id DESC LIMIT ?"
            params.append(limit)

            rows = cursor.execute(query, params).fetchall()
            executions: List[Dict[str, Any]] = []
            for r in rows:
                executions.append({
                    "id": r[0],
                    "workflow_id": r[1],
                    "status": r[2],
                    "finished": bool(r[3]),
                    "mode": r[4],
                    "started_at": r[5],
                    "stopped_at": r[6],
                    "created_at": r[7],
                })

            conn.close()
            return executions
        except Exception as e:
            logger.warning(f"Error querying n8n executions: {e}")
            return []


n8n_service = N8nService()
