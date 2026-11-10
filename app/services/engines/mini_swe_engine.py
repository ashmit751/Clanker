"""
mini-SWE-agent Engine Adapter for Clanker.
Adapts MiniSweService into the standard ExecutionEngine contract.
"""
from pathlib import Path
from typing import Dict, Any, List, Optional, AsyncIterator

from app.services.engines.base import ExecutionEngine
from app.services.mini_swe_service import mini_swe_service


class MiniSweEngine(ExecutionEngine):
    """Adapter wrapping mini-SWE-agent with Git Bash and LiteLLM."""

    @property
    def engine_id(self) -> str:
        return "mini-swe"

    @property
    def name(self) -> str:
        return "mini-SWE-agent"

    def is_available(self) -> bool:
        return mini_swe_service.is_installed()

    def get_capabilities(self) -> List[str]:
        return [
            "autonomous_swe",
            "git_bash",
            "bash_tool_calling",
            "sed_editing",
            "trajectory_recording",
            "streaming",
            "litellm_local",
        ]

    def get_status(self) -> Dict[str, Any]:
        st = mini_swe_service.get_status()
        st["engine_id"] = self.engine_id
        st["name"] = self.name
        st["capabilities"] = self.get_capabilities()
        return st

    def validate_workspace(self, workspace_path: str | Path) -> Path:
        return mini_swe_service.validate_workspace(str(workspace_path))

    async def execute_task(
        self,
        workspace_path: str,
        instruction: str,
        model: Optional[str] = None,
        timeout_seconds: int = 300,
        **kwargs,
    ) -> Dict[str, Any]:
        step_limit = kwargs.get("step_limit", 15)
        res = await mini_swe_service.execute_task(
            workspace_path=workspace_path,
            instruction=instruction,
            model=model,
            step_limit=step_limit,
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
        step_limit = kwargs.get("step_limit", 15)
        timeout_seconds = kwargs.get("timeout_seconds", 300)
        async for ev in mini_swe_service.execute_task_stream(
            workspace_path=workspace_path,
            instruction=instruction,
            model=model,
            step_limit=step_limit,
            timeout_seconds=timeout_seconds,
        ):
            if isinstance(ev, dict):
                ev.setdefault("engine", self.engine_id)
            yield ev


mini_swe_engine = MiniSweEngine()

