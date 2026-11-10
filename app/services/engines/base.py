"""
Base Execution Engine Interface for Clanker.
Defines the standard contract implemented by all autonomous coding engines
(Codex CLI, mini-SWE-agent, and future coding agents).
"""
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Dict, Any, List, Optional, AsyncIterator


class ExecutionEngine(ABC):
    """Abstract base class for all Clanker coding execution engines."""

    @property
    @abstractmethod
    def engine_id(self) -> str:
        """Unique identifier (e.g., 'codex', 'mini-swe')."""
        pass

    @property
    @abstractmethod
    def name(self) -> str:
        """Human-readable display name."""
        pass

    @abstractmethod
    def is_available(self) -> bool:
        """Check if engine runtime and environment are installed and ready."""
        pass

    @abstractmethod
    def get_capabilities(self) -> List[str]:
        """List capability tags (e.g. ['multi_file_editing', 'git_bash', 'streaming', 'sandboxed'])."""
        pass

    @abstractmethod
    def get_status(self) -> Dict[str, Any]:
        """Return structured runtime health, version, model, and environment status."""
        pass

    @abstractmethod
    def validate_workspace(self, workspace_path: str | Path) -> Path:
        """Enforce strict workspace isolation and canonical path containment."""
        pass

    @abstractmethod
    async def execute_task(
        self,
        workspace_path: str,
        instruction: str,
        model: Optional[str] = None,
        timeout_seconds: int = 240,
        **kwargs,
    ) -> Dict[str, Any]:
        """Execute a non-interactive coding task and return full results."""
        pass

    @abstractmethod
    async def execute_task_stream(
        self,
        workspace_path: str,
        instruction: str,
        model: Optional[str] = None,
        **kwargs,
    ) -> AsyncIterator[Dict[str, Any]]:
        """Stream real-time actions, thoughts, and observations as events."""
        pass

    def cancel_task(self, task_id: str) -> bool:
        """Signal cancellation for a running task if supported."""
        return False

