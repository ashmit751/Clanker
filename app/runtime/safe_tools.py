"""
Clanker V2 Permission Classifier & Safe Phase-1 Tool Guard.

Enforces the three-tier permission model:
- READ: inspect information without mutating state.
- CONTROLLED_WRITE: mutate approved workspace files or create scoped notes.
- PRIVILEGED_EXECUTION: shell execution, destructive ops, external calls, or system control.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from app.runtime.base import PermissionLevel

READ_TOOLS: frozenset[str] = frozenset(
    {
        "read",
        "read_file",
        "read_workspace_file",
        "glob",
        "grep",
        "list_dir",
        "list_files",
        "list_workspace_files",
        "search_workspace_code",
        "git_status",
        "git_diff",
        "get_current_time",
        "search_vault",
        "read_vault_note",
        "list_uploaded_documents",
        "search_documents",
        "get_document_pages",
        "compare_documents",
        "list_tasks",
        "list_reminders",
        "list_projects",
        "search_memory",
        "search_reference_library",
        "read_reference_file",
        "list_captured_repositories",
        "inspect_repository",
        "search_repository",
        "get_repository_file",
        "read_image",
        "recall_memory",
        "list_timers",
        "web_search",
        "read_webpage",
        "brain_maintenance",
    }
)

CONTROLLED_WRITE_TOOLS: frozenset[str] = frozenset(
    {
        "write",
        "edit",
        "str_replace_editor",
        "write_workspace_file",
        "edit_workspace_file",
        "create_vault_note",
        "append_vault_note",
        "update_vault_note",
        "save_vault_memory",
        "remember_information",
        "create_task",
        "complete_task",
        "create_project",
        "import_project_blueprint",
        "git_commit",
        "remember_fact",
        "set_timer",
        "cancel_timer",
        "update_project_checkpoint",
        "capture_repository",
        "refresh_repository",
    }
)


def classify_tool_permission(tool_name: str, reason: str = "") -> PermissionLevel:
    """Classify any DSH or Clanker MCP tool into the three V2 permission levels."""
    normalized = (tool_name or "").strip().lower()
    # Strip MCP server namespace prefix `mcp__<server>__<tool>` when classifying
    if "__" in normalized:
        normalized = normalized.rsplit("__", 1)[-1]

    if normalized in READ_TOOLS:
        return PermissionLevel.READ
    if normalized in CONTROLLED_WRITE_TOOLS:
        return PermissionLevel.CONTROLLED_WRITE
    return PermissionLevel.PRIVILEGED_EXECUTION


def get_system_snapshot(workspace_path: str | None = None) -> dict[str, Any]:
    """
    Safe READ-tier diagnostic tool helper usable in Phase 1 before full MCP servers mount.
    Exposes basic workspace metadata without leaking secrets or reading outside allowed roots.
    """
    from app.services.workspace_service import workspace_service

    root = Path(workspace_path).resolve() if workspace_path else workspace_service.get_active_workspace()
    entries: list[str] = []
    if root and root.exists() and root.is_dir():
        for item in sorted(root.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))[:30]:
            if item.name.startswith(".env") or item.name in {".git", "node_modules", "venv", "__pycache__"}:
                continue
            entries.append(f"{item.name}/" if item.is_dir() else item.name)
    return {
        "workspace": str(root) if root else "",
        "exists": bool(root and root.exists()),
        "top_level_entries": entries,
    }
