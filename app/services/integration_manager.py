"""
Central Integration Manager for Clanker.
Coordinates Codex CLI, mini-SWE-agent, n8n, Ollama, and Active Workspace status.
"""
from typing import Dict, Any, List
from app.services.codex_service import codex_service
from app.services.mini_swe_service import mini_swe_service
from app.services.n8n_service import n8n_service
from app.services.ollama_service import ollama_service
from app.services.workspace_service import workspace_service
from app.core.logging import get_logger

logger = get_logger(__name__)


class IntegrationManager:
    """
    Unified manager orchestrating external open-source engines
    (Codex CLI, mini-SWE-agent, n8n, Ollama) behind Clanker's UI and core logic.
    """

    def __init__(self):
        self._active_engine: str = "codex"

    def get_active_engine(self) -> str:
        """Return the currently selected coding execution engine ('codex' or 'mini-swe')."""
        return self._active_engine

    def set_active_engine(self, engine: str) -> bool:
        """Set the active coding engine."""
        normalized = engine.strip().lower()
        if normalized in ("codex", "openai-codex", "codex-cli"):
            self._active_engine = "codex"
            logger.info("Active coding engine switched to: codex")
            return True
        elif normalized in ("mini-swe", "mini-swe-agent", "miniswe", "swe-agent"):
            self._active_engine = "mini-swe"
            logger.info("Active coding engine switched to: mini-swe")
            return True
        else:
            raise ValueError(f"Unknown coding engine: '{engine}'. Supported: 'codex', 'mini-swe'")

    def get_available_engines(self) -> List[Dict[str, Any]]:
        """List available coding execution engines and their readiness status."""
        codex_st = codex_service.get_status()
        mini_swe_st = mini_swe_service.get_status()

        return [
            {
                "id": "codex",
                "name": "OpenAI Codex CLI",
                "installed": codex_st.get("installed", False),
                "ready": codex_st.get("ollama_ready", False) and codex_st.get("installed", False),
                "version": codex_st.get("version"),
                "configured_model": codex_st.get("configured_model"),
                "is_active": (self._active_engine == "codex"),
            },
            {
                "id": "mini-swe",
                "name": "mini-SWE-agent",
                "installed": mini_swe_st.get("installed", False),
                "ready": mini_swe_st.get("ready", False),
                "version": mini_swe_st.get("version"),
                "configured_model": mini_swe_st.get("configured_model"),
                "is_active": (self._active_engine == "mini-swe"),
            },
        ]

    def get_all_status(self) -> Dict[str, Any]:
        """Aggregate real-time status across all integrated engines."""
        active_ws = workspace_service.get_active_workspace()
        ollama_status = ollama_service.get_status()
        codex_status = codex_service.get_status()
        mini_swe_status = mini_swe_service.get_status()
        n8n_status = n8n_service.get_status()

        has_coding_engine = codex_status.get("installed", False) or mini_swe_status.get("installed", False)

        all_ready = (
            ollama_status.get("running", False)
            and has_coding_engine
            and n8n_status.get("installed", False)
        )

        return {
            "ready": all_ready,
            "active_engine": self._active_engine,
            "available_engines": self.get_available_engines(),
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
            "mini_swe": {
                "installed": mini_swe_status.get("installed", False),
                "version": mini_swe_status.get("version"),
                "python_path": mini_swe_status.get("python_path"),
                "repo_path": mini_swe_status.get("repo_path"),
                "git_bash_path": mini_swe_status.get("git_bash_path"),
                "git_bash_ready": mini_swe_status.get("git_bash_ready", False),
                "configured_model": mini_swe_status.get("configured_model"),
                "provider": mini_swe_status.get("provider"),
                "ollama_ready": mini_swe_status.get("ollama_ready", False),
                "ready": mini_swe_status.get("ready", False),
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
        if not status["codex"]["installed"] and not status["mini_swe"]["installed"]:
            missing.append("No coding execution engine installed. Install Codex CLI or mini-SWE-agent.")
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
