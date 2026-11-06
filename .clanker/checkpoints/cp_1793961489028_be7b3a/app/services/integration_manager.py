"""
Central Integration Manager for Clanker.
Coordinates Codex CLI, n8n, Ollama, and Active Workspace status.
"""
from typing import Dict, Any
from app.services.codex_service import codex_service
from app.services.n8n_service import n8n_service
from app.services.ollama_service import ollama_service
from app.services.workspace_service import workspace_service
from app.core.logging import get_logger

logger = get_logger(__name__)


class IntegrationManager:
    """
    Unified manager orchestrating external open-source engines
    (Codex CLI, n8n, Ollama) behind Clanker's UI and core logic.
    """

    def get_all_status(self) -> Dict[str, Any]:
        """Aggregate real-time status across all integrated engines."""
        active_ws = workspace_service.get_active_workspace()
        ollama_status = ollama_service.get_status()
        codex_status = codex_service.get_status()
        n8n_status = n8n_service.get_status()

        all_ready = (
            ollama_status.get("running", False)
            and codex_status.get("installed", False)
            and n8n_status.get("installed", False)
        )

        return {
            "ready": all_ready,
            "active_workspace": {
                "configured": bool(active_ws and active_ws.exists()),
                "path": str(active_ws) if active_ws else None,
                "name": active_ws.name if active_ws else None,
            },
            "ollama": {
                "running": ollama_status.get("running", False),
                "host": ollama_status.get("host"),
                "models": ollama_status.get("models", []),
                "model_count": len(ollama_status.get("models", [])),
                "error": ollama_status.get("error"),
            },
            "codex": {
                "installed": codex_status.get("installed", False),
                "version": codex_status.get("version"),
                "executable": codex_status.get("executable"),
                "configured_model": codex_status.get("configured_model"),
                "provider": codex_status.get("provider"),
                "ollama_ready": codex_status.get("ollama_ready", False),
            },
            "n8n": {
                "installed": n8n_status.get("installed", False),
                "running": n8n_status.get("running", False),
                "version": n8n_status.get("version"),
                "port": n8n_status.get("port"),
                "url": n8n_status.get("url"),
                "workflow_count": n8n_status.get("workflow_count", 0),
            },
        }

    def get_setup_wizard_data(self) -> Dict[str, Any]:
        """Diagnostic data for the first-run / setup experience."""
        status = self.get_all_status()
        missing = []
        if not status["ollama"]["running"]:
            missing.append("Ollama server is not running at configured host.")
        if not status["codex"]["installed"]:
            missing.append("Codex CLI is not installed (run `npm install -g @openai/codex`).")
        if not status["n8n"]["installed"]:
            missing.append("n8n is not installed (run `npm install -g n8n`).")
        elif not status["n8n"]["running"]:
            missing.append("n8n is installed but not currently started.")

        return {
            "status": status,
            "missing_requirements": missing,
            "all_healthy": len(missing) == 0,
        }


integration_manager = IntegrationManager()
