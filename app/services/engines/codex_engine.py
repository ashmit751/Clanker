"""
OpenAI Codex CLI Engine Adapter for Clanker.
Adapts CodexService into the standard ExecutionEngine contract.
"""
from pathlib import Path
from typing import Dict, Any, List, Optional, AsyncIterator

from app.services.engines.base import ExecutionEngine
from app.services.codex_service import codex_service


class CodexEngine(ExecutionEngine):
    """Adapter wrapping OpenAI Codex CLI."""

    @property
    def engine_id(self) -> str:
        return "codex"

    @property
    def name(self) -> str:
        return "OpenAI Codex CLI"

    def is_available(self) -> bool:
        return codex_service.is_installed()

    def get_capabilities(self) -> List[str]:
        return [
            "multi_file_editing",
            "refactoring",
            "command_execution",
            "git_patching",
            "streaming",
            "ollama_bridge",
        ]

    def get_status(self) -> Dict[str, Any]:
        st = codex_service.get_status()
        st["engine_id"] = self.engine_id
        st["name"] = self.name
        st["capabilities"] = self.get_capabilities()
        return st

    def validate_workspace(self, workspace_path: str | Path) -> Path:
        return codex_service.validate_workspace(str(workspace_path))

    async def execute_task(
        self,
        workspace_path: str,
        instruction: str,
        model: Optional[str] = None,
        timeout_seconds: int = 240,
        **kwargs,
    ) -> Dict[str, Any]:
        sandbox_policy = kwargs.get("sandbox_policy", "workspace-write")
        res = await codex_service.execute_task(
            workspace_path=workspace_path,
            instruction=instruction,
            model=model,
            sandbox_policy=sandbox_policy,
            timeout_seconds=timeout_seconds,
        )
        res["engine"] = self.engine_id
        return res

    async def execute_task_stream(
        self,
        workspace_path: str,
        instruction: str,
        model: Optional[str] = None,
        **kwargs,
    ) -> AsyncIterator[Dict[str, Any]]:
        sandbox_policy = kwargs.get("sandbox_policy", "workspace-write")
        timeout_seconds = kwargs.get("timeout_seconds", 240)
        async for ev in codex_service.execute_task_stream(
            workspace_path=workspace_path,
            instruction=instruction,
            model=model,
            sandbox_policy=sandbox_policy,
            timeout_seconds=timeout_seconds,
        ):
            if isinstance(ev, dict):
                ev.setdefault("engine", self.engine_id)
            yield ev


codex_engine = CodexEngine()

