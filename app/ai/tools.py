"""
Tool system — explicit, validated tools the AI can invoke.
The LLM suggests tool use in a structured format; the application executes them.

Protocol:
  The model outputs a special marker when it wants to call a tool:
  <TOOL_CALL>{"tool": "create_task", "args": {"title": "...", ...}}</TOOL_CALL>

  The application parses this, executes the tool, and feeds the result back.
"""
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Optional
from sqlalchemy.orm import Session
from app.core.logging import get_logger

logger = get_logger(__name__)

TOOL_CALL_PATTERN = re.compile(r"<TOOL_CALL>(.*?)(?:</TOOL_CALL>|$)", re.DOTALL)


CODING_TOOLS = {
    "read_workspace_file",
    "edit_workspace_file",
    "write_workspace_file",
    "list_workspace_files",
    "search_workspace_code",
    "run_terminal_command",
    "host_project",
    "git_status",
    "git_diff",
    "git_commit",
    "web_search",
    "read_webpage",
    "search_vault",
    "read_vault_note",
    "create_vault_note",
    "append_vault_note",
    "update_vault_note",
    "delegate_to_codex",
    "delegate_to_mini_swe",
    "trigger_n8n_workflow",
    "search_reference_library",
    "read_reference_file",
    "intake_reference_repository",
    "list_uploaded_documents",
    "search_documents",
    "get_document_pages",
    "compare_documents",
}

GENERAL_TOOLS = {
    "web_search",
    "read_webpage",
    "search_vault",
    "read_vault_note",
    "create_vault_note",
    "append_vault_note",
    "update_vault_note",
    "delegate_to_codex",
    "delegate_to_mini_swe",
    "trigger_n8n_workflow",
    "search_reference_library",
    "read_reference_file",
    "intake_reference_repository",
    "list_uploaded_documents",
    "search_documents",
    "get_document_pages",
    "compare_documents",
    "create_task",
    "list_tasks",
    "update_task_status",
    "set_reminder",
    "list_reminders",
    "cancel_reminder",
    "get_daily_briefing",
    "read_workspace_file",
    "edit_workspace_file",
    "write_workspace_file",
    "run_terminal_command",
    "host_project",
}

TOOL_ALIASES: dict[str, str] = {
    "read_file": "read_workspace_file",
    "write_file": "write_workspace_file",
    "edit_file": "edit_workspace_file",
    "list_files": "list_workspace_files",
    "search_code": "search_workspace_code",
    "run_command": "run_terminal_command",
    "execute_command": "run_terminal_command",
    "execute_terminal_command": "run_terminal_command",
    "run_workspace_command": "run_terminal_command",
    "terminal": "run_terminal_command",
    "search_web": "web_search",
    "google": "web_search",
    "duckduckgo": "web_search",
    "browse": "web_search",
    "fetch_webpage": "read_webpage",
    "fetch_url": "read_webpage",
    "read_url": "read_webpage",
    "browse_webpage": "read_webpage",
    # Obsidian Brain tool aliases
    "search_brain": "search_vault",
    "vault_search": "search_vault",
    "read_brain_note": "read_vault_note",
    "get_vault_note": "read_vault_note",
    "vault_read": "read_vault_note",
    "create_note": "create_vault_note",
    "write_note": "create_vault_note",
    "save_brain_note": "create_vault_note",
    "save_memory": "save_vault_memory",
    "remember": "save_vault_memory",
    "remember_information": "save_vault_memory",
    "append_note": "append_vault_note",
    "append_to_vault_note": "append_vault_note",
    "update_note": "update_vault_note",
    "edit_vault_note": "update_vault_note",
    "modify_vault_note": "update_vault_note",
}


def _normalize_call(data: Any) -> Optional[dict]:
    """Normalize extracted tool call dict to standard {'tool': str, 'args': dict}."""
    if not isinstance(data, dict):
        return None

    raw_tool = data.get("tool") or data.get("name")
    if not raw_tool or not isinstance(raw_tool, str):
        return None

    tool_name = raw_tool.strip()
    tool_name = TOOL_ALIASES.get(tool_name, tool_name)

    raw_args = data.get("args") or data.get("arguments") or data.get("parameters") or {}
    if not isinstance(raw_args, dict):
        raw_args = {}

    is_vault_tool = tool_name in ("search_vault", "read_vault_note", "create_vault_note", "save_vault_memory", "append_vault_note", "update_vault_note")

    norm_args = {}
    for k, v in raw_args.items():
        k_lower = str(k).strip().lower()
        if k_lower in ("note", "note_path", "notepath", "note_title", "title_or_path"):
            norm_args["note_path"] = v
        elif k_lower in ("path", "filepath", "filename", "file"):
            if is_vault_tool:
                norm_args["note_path"] = v
            else:
                norm_args["file_path"] = v
        elif k_lower in ("target", "search", "old_str", "old_text", "target_string", "search_snippet", "old_content"):
            norm_args["target_text"] = v
        elif k_lower in ("replacement", "new_content", "new_str", "new_text", "replace", "updated_text"):
            norm_args["replacement_text"] = v
        elif k_lower in ("addition", "append_text", "body", "text") and is_vault_tool:
            norm_args["content"] = v
        elif k_lower in ("section", "section_heading", "heading") and is_vault_tool:
            norm_args["section"] = v
        elif k_lower in ("cmd", "shell_command"):
            norm_args["command"] = v
        elif k_lower in ("dir", "folder", "cwd", "directory", "folder_path"):
            if is_vault_tool:
                norm_args["folder"] = v
            else:
                norm_args["folder_path"] = v
        else:
            norm_args[k] = v

    return {"tool": tool_name, "args": norm_args}


def extract_tool_calls(text: str) -> list[dict]:
    """
    Extract tool call JSON blocks from model output with resilient multi-format parsing.
    Handles:
      1. <TOOL_CALL>...</TOOL_CALL> (and unclosed <TOOL_CALL> tags)
      2. **TOOL_CALL:** ... (markdown bold label followed by JSON/block)
      3. Markdown fenced code blocks with {"tool": ...} or {"name": ...}
      4. Raw JSON objects containing {"tool": ...} or {"name": ...}
    """
    calls = []

    # 1. <TOOL_CALL> blocks (both closed and unclosed)
    for match in re.finditer(r"<TOOL_CALL>\s*(.*?)(?:</TOOL_CALL>|$)", text, re.DOTALL):
        snippet = match.group(1).strip()
        if not snippet:
            continue
        start = snippet.find("{")
        end = snippet.rfind("}")
        if start != -1 and end > start:
            try:
                data = json.loads(snippet[start : end + 1])
                norm = _normalize_call(data)
                if norm:
                    calls.append(norm)
            except Exception as e:
                logger.warning(f"Failed to parse <TOOL_CALL> content: {e}")

    # 2. Markdown bold label **TOOL_CALL:** followed by JSON or code block
    if not calls:
        for match in re.finditer(r"\*\*TOOL_CALL:?\*\*\s*(?:```(?:json|tool_call)?\s*)?(\{[\s\S]*?\})(?:\s*```)?", text, re.IGNORECASE):
            try:
                data = json.loads(match.group(1).strip())
                norm = _normalize_call(data)
                if norm:
                    calls.append(norm)
            except Exception:
                pass

    # 3. Markdown fenced blocks with {"tool": ...} or {"name": ...}
    if not calls:
        for match in re.finditer(r"```(?:json|tool_call)?\s*(\{[\s\S]*?\})\s*```", text):
            try:
                data = json.loads(match.group(1).strip())
                norm = _normalize_call(data)
                if norm:
                    calls.append(norm)
            except Exception:
                pass

    # 4. Raw JSON object with "tool": "..." or "name": "..."
    if not calls:
        for match in re.finditer(r"(\{\s*\"(?:tool|name)\"\s*:\s*\"[^\"]+\"[\s\S]*?\})", text):
            try:
                data = json.loads(match.group(1).strip())
                norm = _normalize_call(data)
                if norm:
                    calls.append(norm)
            except Exception:
                pass

    return calls


def strip_tool_calls(text: str) -> str:
    """Remove tool call blocks, thinking tokens, and raw tool JSON from display text."""
    if not text:
        return ""
    # Strip <think>...</think> reasoning blocks
    text = re.sub(r"<think>[\s\S]*?(?:<\/think>|$)", "", text, flags=re.DOTALL)
    # Strip <TOOL_CALL> tags and unclosed <TOOL_CALL>
    text = re.sub(r"<TOOL_CALL>[\s\S]*?(?:<\/TOOL_CALL>|$)", "", text, flags=re.DOTALL)
    # Strip **TOOL_CALL:** blocks
    text = re.sub(r"\*\*TOOL_CALL:?\*\*[\s\S]*?(?:```|\}|$)", "", text, flags=re.IGNORECASE)
    # Strip markdown fenced code blocks containing tool JSON
    text = re.sub(r"```(?:json|tool_call)?\s*\{[\s\S]*?\"(?:tool|name)\"\s*:\s*\"[^\"]+\"[\s\S]*?\}\s*```", "", text)
    # Strip raw tool JSON objects (both closed and unclosed)
    text = re.sub(r"\{\s*\"(?:tool|name)\"\s*:\s*\"[^\"]+\"[\s\S]*?(?:\}|$)", "", text)
    return text.strip()


class ToolRegistry:
    """Registry of all available tools."""

    def __init__(self):
        self._tools: dict[str, Callable] = {}
        self._descriptions: dict[str, dict] = {}

    def register(self, name: str, description: str, schema: dict):
        """Decorator to register a tool."""
        def decorator(fn: Callable):
            self._tools[name] = fn
            self._descriptions[name] = {"description": description, "schema": schema}
            return fn
        return decorator

    def get(self, name: str) -> Optional[Callable]:
        """Get registered tool callable by name."""
        return self._tools.get(name)

    def execute(self, name: str, args: dict, db: Session) -> dict:
        """Execute a tool by name with validated args and alias resolution."""
        resolved_name = TOOL_ALIASES.get(name, name)
        if resolved_name not in self._tools:
            return {"error": f"Unknown tool: '{name}'. Available: {list(self._tools.keys())}"}
        try:
            return self._tools[resolved_name](db=db, **args)
        except TypeError as e:
            return {"error": f"Invalid arguments for tool '{name}': {e}"}
        except Exception as e:
            logger.error(f"Tool '{name}' failed: {e}")
            return {"error": f"Tool '{name}' failed: {e}"}

    def get_tool_descriptions_text(self, category: Optional[str] = None) -> str:
        """Format tool descriptions compactly for high inference speed and caching."""
        cache_key = f"_cached_text_{category or 'all'}"
        if hasattr(self, cache_key) and getattr(self, cache_key):
            return getattr(self, cache_key)

        if category == "coding":
            lines = [
                "CRITICAL REASONING & ACTION PROTOCOL:",
                "- Inspect existing files before editing using `read_workspace_file` or `search_workspace_code`.",
                "- Use `edit_workspace_file` for targeted surgical modifications; preserve unrelated code.",
                "- Verify changes with `run_terminal_command` (e.g. tests or syntax checks).",
                "\nAvailable Tools:"
            ]
        else:
            lines = [
                "Available Tools:"
            ]

        for name, meta in self._descriptions.items():
            if category == "coding" and name not in CODING_TOOLS:
                continue
            if category == "general" and name not in GENERAL_TOOLS:
                continue
            schema = meta.get("schema", {})
            props = schema.get("properties", {})
            req = schema.get("required", [])
            args_list = []
            if props:
                for p_name, p_info in props.items():
                    p_type = p_info.get("type", "str") if isinstance(p_info, dict) else str(p_info)
                    if p_name in req:
                        args_list.append(f"{p_name}: {p_type}")
                    else:
                        args_list.append(f"{p_name}: {p_type} = opt")
            elif isinstance(schema, dict):
                for p_name, p_desc in schema.items():
                    opt = " = opt" if "optional" in str(p_desc).lower() else ""
                    args_list.append(f"{p_name}{opt}")
            arg_str = ", ".join(args_list)
            desc = meta.get("description", "").strip()
            lines.append(f"- **{name}({arg_str})**: {desc}")

        lines.append(
            "\nTool Call Format:\n"
            "<TOOL_CALL>{\"tool\": \"tool_name\", \"args\": {...}}</TOOL_CALL>\n"
            "- When taking an action, running commands, inspecting files, or searching the web, output a valid <TOOL_CALL>.\n"
            "- For questions, explanations, or general conversation that do not require external actions, respond directly in natural language without tool calls."
        )
        formatted = "\n".join(lines)
        setattr(self, cache_key, formatted)
        return formatted


registry = ToolRegistry()

# ─── Tool Implementations ────────────────────────────────────────────────────

@registry.register(
    "get_current_time",
    "Get the current date and time.",
    {},
)
def get_current_time(db: Session) -> dict:
    now = datetime.now()
    return {
        "datetime": now.strftime("%Y-%m-%d %H:%M:%S"),
        "date": now.strftime("%Y-%m-%d"),
        "time": now.strftime("%H:%M"),
        "day": now.strftime("%A"),
    }


@registry.register(
    "create_task",
    "Create a new task for the user.",
    {
        "title": "string (required)",
        "description": "string (optional)",
        "priority": "low|medium|high (optional, default: medium)",
        "project_name": "string (optional)",
        "due_date": "ISO datetime string (optional, e.g. 2024-01-15T09:00:00)",
    },
)
def create_task(
    db: Session,
    title: str,
    description: str = "",
    priority: str = "medium",
    project_name: str = "",
    due_date: str = "",
) -> dict:
    from app.services.task_service import task_service
    from app.services.project_service import project_service

    project_id = None
    if project_name:
        proj = project_service.get_by_name(db, project_name)
        if proj:
            project_id = proj.id

    due = None
    if due_date:
        try:
            due = datetime.fromisoformat(due_date)
        except ValueError:
            pass

    task = task_service.create_task(
        db, title=title, description=description,
        priority=priority, project_id=project_id, due_date=due,
    )
    return {
        "success": True,
        "task_id": task.id,
        "title": task.title,
        "priority": task.priority,
        "project_id": task.project_id,
        "due_date": str(task.due_date) if task.due_date else None,
    }


@registry.register(
    "list_tasks",
    "List tasks. Optionally filter by status or project.",
    {
        "status": "pending|done|all (optional, default: pending)",
        "project_name": "string (optional)",
        "scope": "today|overdue|all (optional, default: all)",
    },
)
def list_tasks(
    db: Session,
    status: str = "pending",
    project_name: str = "",
    scope: str = "all",
) -> dict:
    from app.services.task_service import task_service
    from app.services.project_service import project_service

    project_id = None
    if project_name:
        proj = project_service.get_by_name(db, project_name)
        if proj:
            project_id = proj.id

    if scope == "today":
        tasks = task_service.list_today(db)
    elif scope == "overdue":
        tasks = task_service.list_overdue(db)
    else:
        tasks = task_service.list_tasks(db, status=None if status == "all" else status, project_id=project_id)

    return {
        "tasks": [
            {
                "id": t.id,
                "title": t.title,
                "status": t.status,
                "priority": t.priority,
                "due_date": str(t.due_date) if t.due_date else None,
            }
            for t in tasks
        ],
        "count": len(tasks),
    }


@registry.register(
    "complete_task",
    "Mark a task as complete by its ID.",
    {"task_id": "integer (required)"},
)
def complete_task(db: Session, task_id: int) -> dict:
    from app.services.task_service import task_service
    task = task_service.complete_task(db, task_id)
    if task:
        return {"success": True, "task_id": task.id, "title": task.title}
    return {"success": False, "error": f"Task {task_id} not found"}


@registry.register(
    "delete_task",
    "Delete a task by its ID.",
    {"task_id": "integer (required)"},
)
def delete_task(db: Session, task_id: int) -> dict:
    from app.services.task_service import task_service
    success = task_service.delete_task(db, task_id)
    return {"success": success}


@registry.register(
    "schedule_recurring_action",
    "Schedule a recurring action, routine, periodic reminder, or miscellaneous allowance. Use this whenever the user asks Clanker to repeat an action, yell or say something periodically (e.g. 'yell a sentence every 5 min', 'remind me to hydrate every 30 minutes', 'say wake up every 10 mins').",
    {
        "title": "string (required) — brief label for the routine or allowance",
        "interval_minutes": "integer (required) — repeat interval in minutes (e.g. 5 for every 5 minutes)",
        "phrase_to_say": "string (required) — the exact sentence or phrase Clanker will audibly speak/yell every interval",
        "action_type": "string (optional, default: 'speak' — 'speak' | 'alert')",
    },
)
def schedule_recurring_action(
    db: Session,
    title: str,
    interval_minutes: int,
    phrase_to_say: str,
    action_type: str = "speak",
) -> dict:
    from app.services.reminder_service import reminder_service
    rem = reminder_service.create_reminder(
        db=db,
        title=title,
        category="interval",
        description=f"Miscellaneous allowance repeating every {interval_minutes}m: '{phrase_to_say}'",
        interval_minutes=max(1, int(interval_minutes)),
        spoken_phrase=phrase_to_say.strip(),
        action_type=action_type,
    )
    return {
        "success": True,
        "routine_id": rem.id,
        "title": rem.title,
        "category": "interval",
        "interval_minutes": rem.interval_minutes,
        "phrase_to_say": rem.spoken_phrase,
        "status": "active",
        "message": f"Miscellaneous allowance scheduled: Clanker will speak/yell '{rem.spoken_phrase}' every {rem.interval_minutes} minutes.",
    }


@registry.register(
    "set_reminder",
    "Create a reminder or routine. Category can be 'daily' (morning routine/daily checklist, e.g. at 09:00), 'specific' (one-time reminder at a specific date/time), or 'interval' (recurring allowance repeating every N minutes).",
    {
        "title": "string (required) — what to remind the user about",
        "category": "daily|specific|interval (required, default: specific)",
        "time": "string (optional) — for daily reminders use 'HH:MM' (24hr, default: '09:00'); for specific reminders use ISO datetime or relative time",
        "interval_minutes": "integer (optional) — for interval routines, number of minutes between alerts (e.g. 5)",
        "phrase_to_say": "string (optional) — phrase Clanker will audibly yell/speak",
        "description": "string (optional) — additional details",
    },
)
def set_reminder(
    db: Session,
    title: str,
    category: str = "specific",
    time: str = "",
    interval_minutes: int = 0,
    phrase_to_say: str = "",
    description: str = "",
) -> dict:
    from app.services.reminder_service import reminder_service
    cat = category.lower().strip()
    daily_time = "09:00"
    target_dt = None

    if cat in ("interval", "recurring", "allowance") or interval_minutes > 0:
        cat = "interval"
        int_mins = max(1, int(interval_minutes or 5))
        rem = reminder_service.create_reminder(
            db=db,
            title=title,
            category="interval",
            description=description,
            interval_minutes=int_mins,
            spoken_phrase=phrase_to_say or title,
        )
        return {
            "success": True,
            "reminder_id": rem.id,
            "title": rem.title,
            "category": "interval",
            "interval_minutes": rem.interval_minutes,
            "phrase_to_say": rem.spoken_phrase,
            "message": f"Recurring allowance active: repeating every {rem.interval_minutes} minutes.",
        }

    if cat == "daily":
        if time and ":" in time:
            daily_time = time.strip()
    else:
        cat = "specific"
        if time:
            try:
                target_dt = datetime.fromisoformat(time)
            except ValueError:
                # If only time was provided like 14:30, attach today's date
                if ":" in time and len(time) <= 5:
                    now = datetime.now()
                    parts = time.split(":")
                    target_dt = now.replace(hour=int(parts[0]), minute=int(parts[1]), second=0, microsecond=0)
                else:
                    target_dt = datetime.now()
        else:
            target_dt = datetime.now()

    rem = reminder_service.create_reminder(
        db=db,
        title=title,
        category=cat,
        description=description,
        daily_time=daily_time,
        target_time=target_dt,
        spoken_phrase=phrase_to_say if phrase_to_say else None,
    )
    return {
        "success": True,
        "reminder_id": rem.id,
        "title": rem.title,
        "category": rem.category,
        "time": rem.daily_time if rem.category == "daily" else (str(rem.target_time) if rem.target_time else None),
    }


@registry.register(
    "list_reminders",
    "List stored reminders, daily routines, and recurring allowances. Optionally filter by category: 'daily', 'specific', 'interval', or 'all'.",
    {"category": "daily|specific|interval|all (optional, default: all)"},
)
def list_reminders_tool(db: Session, category: str = "all") -> dict:
    from app.services.reminder_service import reminder_service
    cat = None if category.lower() == "all" else category.lower()
    reminders = reminder_service.list_reminders(db, category=cat)
    return {
        "reminders": [
            {
                "id": r.id,
                "title": r.title,
                "category": r.category,
                "daily_time": r.daily_time,
                "target_time": str(r.target_time) if r.target_time else None,
                "interval_minutes": r.interval_minutes,
                "phrase_to_say": r.spoken_phrase,
                "status": r.status,
            }
            for r in reminders
        ],
        "count": len(reminders),
    }


@registry.register(
    "cancel_reminder",
    "Cancel or dismiss an active reminder, recurring action, or miscellaneous allowance by title keyword or reminder_id.",
    {
        "query": "string (optional) — keyword or name of the reminder to cancel (e.g. 'yell', 'water')",
        "reminder_id": "integer (optional) — specific ID if known",
    },
)
def cancel_reminder_tool(db: Session, query: str = "", reminder_id: int = 0) -> dict:
    from app.services.reminder_service import reminder_service
    if reminder_id and reminder_id > 0:
        ok = reminder_service.dismiss(db, reminder_id)
        return {"success": ok, "cancelled_id": reminder_id}
    if query:
        cancelled = reminder_service.cancel_matching(db, query)
        return {
            "success": len(cancelled) > 0,
            "cancelled_count": len(cancelled),
            "cancelled_titles": [r.title for r in cancelled],
        }
    return {"success": False, "error": "Provide either a search query or reminder_id"}


@registry.register(
    "create_project",
    "Create a new project.",
    {
        "name": "string (required)",
        "description": "string (optional)",
        "folder_path": "string (optional, local folder path)",
        "notes": "string (optional)",
    },
)
def create_project(
    db: Session,
    name: str,
    description: str = "",
    folder_path: str = "",
    notes: str = "",
) -> dict:
    from app.services.project_service import project_service
    proj = project_service.create_project(db, name=name, description=description, folder_path=folder_path, notes=notes)
    return {"success": True, "project_id": proj.id, "name": proj.name}


@registry.register(
    "list_projects",
    "List all projects.",
    {"status": "active|paused|completed|archived|all (optional, default: active)"},
)
def list_projects(db: Session, status: str = "active") -> dict:
    from app.services.project_service import project_service
    projects = project_service.list_projects(db, status=None if status == "all" else status)
    return {
        "projects": [
            {"id": p.id, "name": p.name, "status": p.status, "description": p.description}
            for p in projects
        ],
        "count": len(projects),
    }


@registry.register(
    "remember_information",
    "Store an explicit piece of information the user wants remembered long-term.",
    {
        "content": "string (required) — the information to remember",
        "tags": "string (optional) — comma-separated tags",
    },
)
def remember_information(db: Session, content: str, tags: str = "") -> dict:
    from app.services.memory_service import memory_service
    mem = memory_service.remember(db, content=content, tags=tags)
    return {"success": True, "memory_id": mem.id, "content": mem.content}


@registry.register(
    "search_memory",
    "Search stored memories for relevant information.",
    {"query": "string (required)"},
)
def search_memory(db: Session, query: str) -> dict:
    from app.services.memory_service import memory_service
    memories = memory_service.search(db, query)
    return {
        "memories": [
            {"id": m.id, "content": m.content, "tags": m.tags, "created_at": str(m.created_at)}
            for m in memories
        ],
        "count": len(memories),
    }


@registry.register(
    "delete_memory",
    "Delete a stored memory by ID.",
    {"memory_id": "integer (required)"},
)
def delete_memory(db: Session, memory_id: int) -> dict:
    from app.services.memory_service import memory_service
    success = memory_service.delete(db, memory_id)
    return {"success": success}


@registry.register(
    "search_vault",
    "Search Obsidian Brain notes, rules, and memories.",
    {
        "query": "str (req)",
        "category": "str (opt)",
        "limit": "int (opt)",
    },
)
def search_vault_tool(db: Session, query: str, category: str = "", limit: int = 4) -> dict:
    from app.services.obsidian_vault_service import obsidian_vault_service
    if not obsidian_vault_service.is_available():
        return {"success": False, "error": "Obsidian Brain vault is not available or unconfigured."}
    results = obsidian_vault_service.search_notes(query, limit=limit, category=category or None)
    return {
        "success": True,
        "query": query,
        "count": len(results),
        "notes": [
            {
                "title": note.title,
                "category": note.category,
                "relative_path": note.relative_path,
                "summary": note.summary,
                "snippet": getattr(note, "snippet", "") or note.summary,
                "tags": note.tags,
                "wikilinks": note.wikilinks,
                "score": round(score, 1),
            }
            for note, score in results
        ],
    }


@registry.register(
    "read_vault_note",
    "Read note content in Obsidian Brain, optionally by section.",
    {
        "note_path": "str (req)",
        "section": "str (opt)",
    },
)
def read_vault_note_tool(db: Session, note_path: str, section: str = "") -> dict:
    from app.services.obsidian_vault_service import obsidian_vault_service
    if not obsidian_vault_service.is_available():
        return {"success": False, "error": "Obsidian Brain vault is not available or unconfigured."}
    note_data = obsidian_vault_service.read_note(note_path, section=section or None)
    if not note_data:
        return {"success": False, "error": f"Note '{note_path}' not found in Obsidian Brain vault."}
    res = dict(note_data)
    res["success"] = True
    return res


@registry.register(
    "create_vault_note",
    "Create a note in Obsidian Brain (e.g. '03 - Memory', '04 - Projects', '05 - Knowledge').",
    {
        "title": "str (req)",
        "content": "str (req)",
        "folder": "str (opt)",
        "tags": "str (opt)",
        "summary": "str (opt)",
        "overwrite": "bool (opt)",
    },
)
def create_vault_note_tool(
    db: Session,
    title: str,
    content: str,
    folder: str = "03 - Memory",
    folder_path: str = "",
    tags: str = "",
    summary: str = "",
    overwrite: bool = False,
) -> dict:
    from app.services.obsidian_vault_service import obsidian_vault_service
    from app.services.memory_service import memory_service
    if not obsidian_vault_service.is_available():
        return {"error": "Obsidian Brain vault is not available or unconfigured."}
    target_folder = folder_path or folder or "03 - Memory"
    tag_list = [t.strip().lstrip("#") for t in tags.split(",") if t.strip()] if tags else []
    try:
        res = obsidian_vault_service.create_note(
            title=title,
            content=content,
            folder=target_folder,
            tags=tag_list,
            summary=summary,
            overwrite=bool(overwrite),
        )
        # Mirror memory record into SQLite persistent memory bank
        try:
            cat = "project_memory" if "project" in target_folder.lower() else ("user_preference" if "pref" in title.lower() else "technical_knowledge")
            memory_service.store(
                db=db,
                category=cat,
                key=title.strip(),
                content=content.strip(),
                metadata={"vault_relative_path": res.get("relative_path"), "tags": tag_list},
            )
        except Exception as sync_err:
            logger.debug(f"SQLite memory mirror notice: {sync_err}")

        return res
    except FileExistsError as fee:
        return {
            "error": str(fee),
            "exists": True,
            "suggestion": "Call update_vault_note or append_vault_note to modify this existing note, or set overwrite=True."
        }
    except PermissionError as pe:
        return {"error": f"Permission Denied: {pe}"}
    except ValueError as ve:
        return {"error": f"Validation Error: {ve}"}
    except Exception as e:
        return {"error": str(e)}


@registry.register(
    "save_vault_memory",
    "Save durable persistent knowledge or preferences into Obsidian Brain ('03 - Memory', '04 - Projects').",
    {
        "title": "str (req)",
        "content": "str (req)",
        "folder": "str (opt)",
        "tags": "str (opt)",
        "summary": "str (opt)",
    },
)
def save_vault_memory_tool(
    db: Session,
    title: str,
    content: str,
    folder: str = "03 - Memory",
    folder_path: str = "",
    tags: str = "",
    summary: str = "",
) -> dict:
    return create_vault_note_tool(
        db=db,
        title=title,
        content=content,
        folder=folder_path or folder or "03 - Memory",
        tags=tags,
        summary=summary,
        overwrite=True,
    )


@registry.register(
    "append_vault_note",
    "Append content to an existing note in Obsidian Brain.",
    {
        "note_path": "str (req)",
        "content": "str (req)",
        "section": "str (opt)",
    },
)
def append_vault_note_tool(db: Session, note_path: str, content: str, section: str = "") -> dict:
    from app.services.obsidian_vault_service import obsidian_vault_service
    if not obsidian_vault_service.is_available():
        return {"error": "Obsidian Brain vault is not available or unconfigured."}
    try:
        return obsidian_vault_service.append_note(
            title_or_path=note_path,
            content=content,
            section_heading=section or None,
        )
    except FileNotFoundError as fnf:
        return {"error": f"Note not found: {fnf}"}
    except PermissionError as pe:
        return {"error": f"Permission Denied: {pe}"}
    except ValueError as ve:
        return {"error": f"Validation Error: {ve}"}
    except Exception as e:
        return {"error": str(e)}


@registry.register(
    "update_vault_note",
    "Update an existing note in Obsidian Brain using exact text replacement.",
    {
        "note_path": "str (req)",
        "target_text": "str (req)",
        "replacement_text": "str (req)",
    },
)
def update_vault_note_tool(db: Session, note_path: str, target_text: str = "", replacement_text: str = "", content: str = "") -> dict:
    from app.services.obsidian_vault_service import obsidian_vault_service
    if not obsidian_vault_service.is_available():
        return {"error": "Obsidian Brain vault is not available or unconfigured."}
    try:
        return obsidian_vault_service.update_note(
            title_or_path=note_path,
            target_text=target_text,
            replacement_text=replacement_text,
            new_content=content or None,
        )
    except FileNotFoundError as fnf:
        return {"error": f"Note not found: {fnf}"}
    except PermissionError as pe:
        return {"error": f"Permission Denied: {pe}"}
    except ValueError as ve:
        return {"error": f"Validation Error: {ve}"}
    except Exception as e:
        return {"error": str(e)}


@registry.register(
    "search_files",
    "Search for files in approved folders by filename.",
    {
        "query": "string (required) — filename search term",
        "extension": "string (optional) — e.g. '.py', '.md'",
    },
)
def search_files(db: Session, query: str, extension: str = "") -> dict:
    from app.services.file_service import file_service
    results = file_service.search_files(db, query, extension=extension or None)
    return {"files": results, "count": len(results)}


@registry.register(
    "read_file",
    "Read the contents of a specific file (must be in an approved folder).",
    {"file_path": "string (required) — absolute path to the file"},
)
def read_file_tool(db: Session, file_path: str) -> dict:
    from app.services.file_service import file_service
    try:
        result = file_service.read_file(db, file_path)
        return result
    except PermissionError as e:
        return {"error": str(e)}
    except FileNotFoundError as e:
        return {"error": str(e)}
    except ValueError as e:
        return {"error": str(e)}


# ─── CLANKER CODE Workspace Tools ──────────────────────────────────────────

@registry.register(
    "list_workspace_files",
    "List files and directories in the active project workspace. Use this to see the project's folder structure, files, and architecture.",
    {
        "folder_path": "string (optional) — subfolder or project path; defaults to active workspace",
        "max_depth": "integer (optional, default: 4) — directory traversal depth",
    },
)
def list_workspace_files(db: Session, folder_path: str = "", max_depth: int = 4) -> dict:
    from pathlib import Path
    from app.services.workspace_service import workspace_service
    target = folder_path or str(workspace_service.get_active_workspace())
    try:
        tree = workspace_service.get_file_tree(target, db=db, max_depth=max_depth)
        files_list = []
        root_path = Path(tree["path"])

        def collect(node):
            if not node.get("is_dir"):
                try:
                    rel = str(Path(node["path"]).relative_to(root_path))
                except Exception:
                    rel = node["name"]
                files_list.append({
                    "file": rel,
                    "size": node.get("size", 0),
                    "language": node.get("language", "plaintext"),
                })
            else:
                for c in node.get("children", []):
                    collect(c)

        collect(tree)
        return {
            "root": tree["path"],
            "files": files_list[:120],
            "total_files": len(files_list),
        }
    except Exception as e:
        return {"error": str(e)}


def resolve_workspace_path(file_path: str, db: Session = None) -> Path:
    from pathlib import Path
    from app.services.workspace_service import workspace_service
    clean_str = str(file_path).strip().strip("'\"")
    active = workspace_service.get_active_workspace().resolve()
    p = Path(clean_str)

    # Check if relative path starts with active workspace directory name (e.g. "clanker-agent-sandbox/index.html")
    parts = list(p.parts)
    root_name = active.name.lower().strip("-_ ")
    if parts and parts[0].lower().strip("-_ ") == root_name:
        if len(parts) > 1:
            p = Path(*parts[1:])
        else:
            return active

    if p.is_absolute():
        resolved = p.resolve()
        try:
            resolved.relative_to(active)
            return resolved
        except ValueError:
            # Check if filename exists inside active workspace
            candidate = active / p.name
            if candidate.exists():
                return candidate
            raise PermissionError(f"Access denied: Target '{file_path}' is outside active workspace '{active}'")

    resolved = (active / p).resolve()
    try:
        resolved.relative_to(active)
    except ValueError:
        raise PermissionError(f"Access denied: Path traversal detected outside active workspace: '{file_path}'")

    return resolved


@registry.register(
    "read_workspace_file",
    "Read the source code or content of any file in the active project workspace.",
    {
        "file_path": "string (required) — relative path from project root or absolute path",
        "start_line": "integer (optional, default: 1) — starting line number to view",
        "line_count": "integer (optional, default: 400) — number of lines to read",
    },
)
def read_workspace_file(db: Session, file_path: str, start_line: int = 1, line_count: int = 400) -> dict:
    from pathlib import Path
    from app.services.workspace_service import workspace_service
    p = resolve_workspace_path(file_path, db=db)
    try:
        res = workspace_service.read_file(str(p), db=db)
        if res.get("is_binary"):
            return {"error": "File is binary or media format"}
        content = res.get("content", "")
        lines = content.splitlines()
        total_lines = len(lines)
        start_idx = max(0, start_line - 1)
        selected_lines = lines[start_idx : start_idx + line_count]
        sliced_content = "\n".join(selected_lines)
        return {
            "path": res["path"],
            "name": res["name"],
            "language": res.get("language", "plaintext"),
            "start_line": start_line,
            "total_lines": total_lines,
            "content": sliced_content,
        }
    except Exception as e:
        return {"error": str(e)}


@registry.register(
    "search_workspace_code",
    "Search across project files for functions, classes, imports, keywords, or error strings.",
    {
        "query": "string (required) — keyword, symbol, or string to search for",
        "folder_path": "string (optional) — target folder; defaults to active workspace",
        "extension": "string (optional) — filter by extension, e.g. '.py', '.js', '.ts'",
    },
)
def search_workspace_code(db: Session, query: str, folder_path: str = "", extension: str = "") -> dict:
    from app.services.workspace_service import workspace_service
    target = folder_path or str(workspace_service.get_active_workspace())
    try:
        matches = workspace_service.search_workspace(target, query=query, extension=extension or None, db=db)
        return {"query": query, "matches": matches, "count": len(matches)}
    except Exception as e:
        return {"error": str(e)}


@registry.register(
    "write_workspace_file",
    "Create a new file or write/overwrite code in an existing file in the project workspace.",
    {
        "file_path": "string (required) — relative or absolute file path to create/write",
        "content": "string (required) — complete code or text to write",
    },
)
def write_workspace_file(db: Session, file_path: str, content: str) -> dict:
    from pathlib import Path
    from app.services.workspace_service import workspace_service
    p = resolve_workspace_path(file_path, db=db)
    try:
        res = workspace_service.write_file(str(p), content, db=db)
        return {
            "success": True,
            "path": res["path"],
            "size": res["size"],
            "message": f"Successfully wrote {res['size']} bytes to {Path(res['path']).name}",
        }
    except Exception as e:
        return {"error": str(e)}


@registry.register(
    "edit_workspace_file",
    "Perform a targeted search-and-replace edit on a file in the workspace. Replaces target_text with replacement_text.",
    {
        "file_path": "string (required) — relative or absolute path of file to modify",
        "target_text": "string (required) — exact block of text or lines to find and replace",
        "replacement_text": "string (required) — new replacement text or lines",
    },
)
def edit_workspace_file(
    db: Session,
    file_path: str,
    target_text: str = "",
    replacement_text: str = "",
    search_snippet: str = "",
    replacement: str = "",
    old_str: str = "",
    new_str: str = "",
    target: str = "",
    **kwargs: Any,
) -> dict:
    from pathlib import Path
    from app.services.workspace_service import workspace_service
    search_target = target_text or search_snippet or old_str or target or kwargs.get("target_string", "")
    replace_val = replacement_text if replacement_text != "" else (replacement if replacement != "" else (new_str if new_str != "" else kwargs.get("new_content", "")))

    if not search_target:
        return {"error": "Missing target text to find (specify target_text or old_str)."}

    p = resolve_workspace_path(file_path, db=db)
    try:
        res = workspace_service.read_file(str(p), db=db)
        content = res.get("content", "")

        # 1. Direct exact match
        if search_target in content:
            new_content = content.replace(search_target, replace_val, 1)
        else:
            # 2. Line ending normalized match (\r\n vs \n)
            content_lf = content.replace("\r\n", "\n")
            target_lf = search_target.replace("\r\n", "\n")
            replace_lf = replace_val.replace("\r\n", "\n")
            if target_lf in content_lf:
                new_content_lf = content_lf.replace(target_lf, replace_lf, 1)
                new_content = new_content_lf.replace("\n", "\r\n") if "\r\n" in content else new_content_lf
            else:
                # 3. Trailing-whitespace normalized line match
                content_lines = content_lf.split("\n")
                target_lines = target_lf.split("\n")
                t_count = len(target_lines)

                # Strip trailing whitespace on each target line
                t_stripped = [tl.rstrip() for tl in target_lines]
                matched_idx = -1
                for idx in range(len(content_lines) - t_count + 1):
                    window = [cl.rstrip() for cl in content_lines[idx : idx + t_count]]
                    if window == t_stripped:
                        matched_idx = idx
                        break

                if matched_idx != -1:
                    replacement_lines = replace_lf.split("\n")
                    new_lines = content_lines[:matched_idx] + replacement_lines + content_lines[matched_idx + t_count:]
                    new_content_lf = "\n".join(new_lines)
                    new_content = new_content_lf.replace("\n", "\r\n") if "\r\n" in content else new_content_lf
                else:
                    # 4. Indentation-agnostic line matching (strip leading & trailing whitespace)
                    t_nonempty = [(i, tl.strip()) for i, tl in enumerate(target_lines) if tl.strip()]
                    if t_nonempty:
                        first_rel_idx, first_line = t_nonempty[0]
                        for idx in range(len(content_lines)):
                            if content_lines[idx].strip() == first_line:
                                # Candidate start
                                match = True
                                base_idx = idx - first_rel_idx
                                if base_idx < 0 or base_idx + t_count > len(content_lines):
                                    continue
                                for rel_idx, rel_line in t_nonempty:
                                    if content_lines[base_idx + rel_idx].strip() != rel_line:
                                        match = False
                                        break
                                if match:
                                    replacement_lines = replace_lf.split("\n")
                                    new_lines = content_lines[:base_idx] + replacement_lines + content_lines[base_idx + t_count:]
                                    new_content_lf = "\n".join(new_lines)
                                    new_content = new_content_lf.replace("\n", "\r\n") if "\r\n" in content else new_content_lf
                                    matched_idx = base_idx
                                    break

                    if matched_idx == -1:
                        # 5. Single line substring match
                        if len(target_lines) == 1 and target_lines[0].strip():
                            t_single = target_lines[0].strip()
                            for idx, cl in enumerate(content_lines):
                                if t_single in cl:
                                    content_lines[idx] = cl.replace(t_single, replace_lf.strip(), 1)
                                    new_content_lf = "\n".join(content_lines)
                                    new_content = new_content_lf.replace("\n", "\r\n") if "\r\n" in content else new_content_lf
                                    matched_idx = idx
                                    break

                    if matched_idx == -1:
                        snippet_preview = search_target[:120].replace("\n", "\\n")
                        return {
                            "error": f"target_text not found in {p.name}: '{snippet_preview}'. Ensure you read the file with read_workspace_file and provide the exact lines."
                        }

        # Syntax check for Python files before writing
        if p.suffix.lower() == ".py":
            try:
                compile(new_content, str(p), "exec")
            except SyntaxError as syn_err:
                return {
                    "error": f"Edit aborted: Replacement would introduce Python SyntaxError in {p.name} on line {syn_err.lineno}: {syn_err.msg}"
                }

        save_res = workspace_service.write_file(str(p), new_content, db=db)
        return {
            "success": True,
            "path": save_res["path"],
            "message": f"Successfully edited {p.name}",
        }
    except Exception as e:
        return {"error": str(e)}


@registry.register(
    "git_status",
    "Inspect the Git status, current branch, and uncommitted modified/untracked files in the active project.",
    {
        "folder_path": "string (optional) — project path; defaults to active workspace",
    },
)
def git_status_tool(db: Session, folder_path: str = "") -> dict:
    from app.services.workspace_service import workspace_service
    target = folder_path or str(workspace_service.get_active_workspace())
    try:
        return workspace_service.get_git_status(target, db=db)
    except Exception as e:
        return {"error": str(e)}


@registry.register(
    "git_commit",
    "Stage workspace changes and create a Git commit with a descriptive message.",
    {
        "message": "string (required) — commit message describing the changes made",
        "folder_path": "string (optional) — project path; defaults to active workspace",
        "files": "list of strings (optional) — specific files to stage, or empty for all modified files",
    },
)
def git_commit_tool(db: Session, message: str, folder_path: str = "", files: list = None) -> dict:
    from app.services.workspace_service import workspace_service
    target = folder_path or str(workspace_service.get_active_workspace())
    try:
        return workspace_service.git_commit(target, message=message, files=files, db=db)
    except Exception as e:
        return {"error": str(e)}


@registry.register(
    "git_push",
    "Push local Git commits to the remote repository (e.g. origin main).",
    {
        "remote": "string (optional, default: 'origin') — remote name",
        "branch": "string (optional) — branch to push; defaults to current branch",
        "folder_path": "string (optional) — project path; defaults to active workspace",
    },
)
def git_push_tool(db: Session, remote: str = "origin", branch: str = "", folder_path: str = "") -> dict:
    from app.services.workspace_service import workspace_service
    target = folder_path or str(workspace_service.get_active_workspace())
    try:
        return workspace_service.git_push(target, remote=remote, branch=branch or None, db=db)
    except Exception as e:
        return {"error": str(e)}


@registry.register(
    "git_pull",
    "Pull latest changes from the remote Git repository into the active workspace.",
    {
        "remote": "string (optional, default: 'origin') — remote name",
        "branch": "string (optional) — branch to pull; defaults to current branch",
        "folder_path": "string (optional) — project path; defaults to active workspace",
    },
)
def git_pull_tool(db: Session, remote: str = "origin", branch: str = "", folder_path: str = "") -> dict:
    from app.services.workspace_service import workspace_service
    target = folder_path or str(workspace_service.get_active_workspace())
    try:
        return workspace_service.git_pull(target, remote=remote, branch=branch or None, db=db)
    except Exception as e:
        return {"error": str(e)}


@registry.register(
    "git_diff",
    "View the uncommitted Git diff of modifications in the workspace or a specific file.",
    {
        "file_path": "string (optional) — relative file path to view diff for",
        "staged": "boolean (optional, default: false) — inspect staged changes only",
        "folder_path": "string (optional) — project path; defaults to active workspace",
    },
)
def git_diff_tool(db: Session, file_path: str = "", staged: bool = False, folder_path: str = "") -> dict:
    from app.services.workspace_service import workspace_service
    target = folder_path or str(workspace_service.get_active_workspace())
    try:
        return workspace_service.git_diff(target, file_path=file_path or None, staged=staged, db=db)
    except Exception as e:
        return {"error": str(e)}


@registry.register(
    "run_workspace_command",
    "Run terminal/shell commands in the project workspace (e.g. 'npm install', 'npm run dev', 'pytest', 'git status', 'python run.py', 'pip install'). Supports one-shot commands and persistent background dev servers.",
    {
        "command": "string (required) — command line string to execute",
        "folder_path": "string (optional) — directory to run in; defaults to active workspace",
        "is_daemon": "boolean (optional, default: false) — set to true for long-running support processes like dev servers or web hosts",
        "timeout": "integer (optional, default: 60) — timeout in seconds for one-shot commands",
    },
)
def run_workspace_command_tool(db: Session, command: str, folder_path: str = "", is_daemon: bool = False, timeout: int = 60) -> dict:
    from app.services.workspace_service import workspace_service
    from app.services.terminal_service import terminal_service
    target = folder_path or str(workspace_service.get_active_workspace())
    try:
        # Broadcast the command header to the user's interactive terminal in the IDE (virtual display only)
        header = f"\r\n\x1b[36m◈ [CLANKER AGENT] $ {command}\x1b[0m\r\n"
        terminal_service.broadcast_virtual_output(header)

        res = workspace_service.run_command(target, command=command, is_daemon=is_daemon, timeout=timeout, db=db)

        # Broadcast the execution output to the interactive terminal (virtual display only)
        out_text = (res.get("output") or res.get("error") or "").strip()
        if out_text:
            formatted_out = f"\x1b[90m{out_text}\x1b[0m\r\n"
            terminal_service.broadcast_virtual_output(formatted_out)

        if res.get("url"):
            terminal_service.broadcast_virtual_output(f"\x1b[32m✔ [SERVER LIVE] {res['url']} (PID: {res.get('pid')})\x1b[0m\r\n")

        if res.get("aborted_steps"):
            terminal_service.broadcast_virtual_output(f"\x1b[33m⚠ [STOP-ON-FAILURE] Aborted dependent steps: {', '.join(res['aborted_steps'])}\x1b[0m\r\n")

        if res.get("diagnosis") and res.get("diagnosis").get("likely_root_cause"):
            terminal_service.broadcast_virtual_output(f"\x1b[33m💡 [DIAGNOSIS] {res['diagnosis']['likely_root_cause']}\x1b[0m\r\n")

        return res
    except Exception as e:
        err_msg = str(e)
        terminal_service.broadcast_virtual_output(f"\r\n\x1b[31m[ERROR] {err_msg}\x1b[0m\r\n")
        return {"error": err_msg}


@registry.register(
    "run_terminal_command",
    "Execute any terminal or shell command (e.g. 'npm install', 'npm run dev', 'pip install', 'python script.py', 'pytest', 'git status'). Auto-detects dev servers and runs them in background.",
    {
        "command": "string (required) — terminal shell command line string to execute",
        "folder_path": "string (optional) — working directory for command; defaults to active workspace",
        "is_daemon": "boolean (optional, default: false) — set to true for background web hosts or dev servers",
        "timeout": "integer (optional, default: 60) — timeout in seconds",
    },
)
def run_terminal_command_tool(db: Session, command: str, folder_path: str = "", is_daemon: bool = False, timeout: int = 60) -> dict:
    return run_workspace_command_tool(db, command=command, folder_path=folder_path, is_daemon=is_daemon, timeout=timeout)


@registry.register(
    "execute_terminal_command",
    "Execute terminal code and commands directly in the shell.",
    {
        "command": "string (required) — command line to run in terminal",
        "folder_path": "string (optional) — execution directory",
        "is_daemon": "boolean (optional, default: false) — background server flag",
        "timeout": "integer (optional, default: 60) — timeout in seconds",
    },
)
def execute_terminal_command_tool(db: Session, command: str, folder_path: str = "", is_daemon: bool = False, timeout: int = 60) -> dict:
    return run_workspace_command_tool(db, command=command, folder_path=folder_path, is_daemon=is_daemon, timeout=timeout)


@registry.register(
    "run_command",
    "Run terminal commands and shell code.",
    {
        "command": "string (required) — shell command to run",
        "folder_path": "string (optional) — directory to run in",
        "is_daemon": "boolean (optional, default: false) — background server flag",
        "timeout": "integer (optional, default: 60) — timeout in seconds",
    },
)
def run_command_tool(db: Session, command: str, folder_path: str = "", is_daemon: bool = False, timeout: int = 60) -> dict:
    return run_workspace_command_tool(db, command=command, folder_path=folder_path, is_daemon=is_daemon, timeout=timeout)


@registry.register(
    "list_background_processes",
    "List all currently running background dev servers and hosted processes.",
    {},
)
def list_background_processes_tool(db: Session) -> dict:
    from app.services.workspace_service import workspace_service
    procs = workspace_service.list_background_processes()
    return {"running_processes": procs, "count": len(procs)}


@registry.register(
    "stop_background_process",
    "Stop a running background dev server or process by its PID.",
    {
        "pid": "integer (required) — process ID to stop",
    },
)
def stop_background_process_tool(db: Session, pid: int) -> dict:
    from app.services.workspace_service import workspace_service
    return workspace_service.stop_background_process(int(pid))


@registry.register(
    "host_project",
    "Host or preview the active project locally (starts a background dev server or static server, detects URL and port, opens preview).",
    {
        "folder_path": "string (optional) — directory to host; defaults to active workspace",
        "port": "integer (optional) — optional custom port",
    },
)
def host_project_tool(db: Session, folder_path: str = "", port: int = 0) -> dict:
    from app.services.project_adapter_service import project_adapter_service
    from app.services.workspace_service import workspace_service
    from app.services.terminal_service import terminal_service
    target = folder_path or str(workspace_service.get_active_workspace())
    terminal_service.broadcast_virtual_output(f"\r\n\x1b[36m◈ [CLANKER AGENT] Hosting project at: {target}\x1b[0m\r\n")
    p_port = port if port > 0 else None
    res = project_adapter_service.host_workspace(target, port=p_port, db=db)
    if res.get("url"):
        terminal_service.broadcast_virtual_output(f"\x1b[32m✔ [SERVER LIVE] {res['url']} (PID: {res.get('pid')}) — {res.get('command')}\x1b[0m\r\n")
    return res


@registry.register(
    "stop_project_host",
    "Stop the running local development server or static host for this project.",
    {
        "folder_path": "string (optional) — project directory; defaults to active workspace",
    },
)
def stop_project_host_tool(db: Session, folder_path: str = "") -> dict:
    from app.services.project_adapter_service import project_adapter_service
    from app.services.workspace_service import workspace_service
    target = folder_path or str(workspace_service.get_active_workspace())
    return project_adapter_service.stop_workspace_host(folder_path=target)


@registry.register(
    "list_project_templates",
    "List all supported universal project templates (React+Vite+TS, Static Web, Python CLI, Python FastAPI, Node Express, Automation Pipeline) with tool prerequisites.",
    {},
)
def list_project_templates_tool(db: Session) -> dict:
    from app.services.project_adapter_service import project_adapter_service
    templates = project_adapter_service.list_templates()
    return {"templates": templates, "count": len(templates)}


@registry.register(
    "scaffold_project_from_template",
    "Scaffold a complete, runnable software project from a supported project template adapter.",
    {
        "name": "string (required) — project name",
        "location": "string (required) — parent folder or destination directory path",
        "project_type": "string (required) — template type: 'react-vite-ts', 'static-web', 'python-cli', 'python-fastapi', 'node-express', 'python-automation'",
    },
)
def create_project_tool(db: Session, name: str, location: str, project_type: str) -> dict:
    from app.services.project_adapter_service import project_adapter_service
    from app.services.workspace_service import workspace_service
    from app.services.terminal_service import terminal_service
    try:
        res = project_adapter_service.create_project(name=name, location=location, project_type=project_type)
        p_path = res.get("path")
        if p_path:
            workspace_service.set_active_workspace(p_path)
            terminal_service.navigate_all_sessions(p_path)
            terminal_service.broadcast_virtual_output(f"\r\n\x1b[32m✔ [PROJECT CREATED] {name} ({project_type}) in {p_path}\x1b[0m\r\n")
        return res
    except Exception as e:
        return {"success": False, "error": str(e)}


@registry.register(
    "clone_git_repository",
    "Clone an existing Git repository into the workspace environment.",
    {
        "repo_url": "string (required) — git repository clone URL",
        "destination_dir": "string (required) — directory to clone into",
        "name": "string (optional) — optional project folder name",
    },
)
def clone_git_repository_tool(db: Session, repo_url: str, destination_dir: str, name: str = "") -> dict:
    from app.services.project_adapter_service import project_adapter_service
    from app.services.workspace_service import workspace_service
    from app.services.terminal_service import terminal_service
    try:
        res = project_adapter_service.clone_repository(repo_url=repo_url, destination_dir=destination_dir, project_name=name or None)
        p_path = res.get("path")
        if p_path:
            workspace_service.set_active_workspace(p_path)
            terminal_service.navigate_all_sessions(p_path)
            terminal_service.broadcast_virtual_output(f"\r\n\x1b[32m✔ [GIT CLONED] {repo_url} -> {p_path}\x1b[0m\r\n")
        return res
    except Exception as e:
        return {"success": False, "error": str(e)}


@registry.register(
    "create_github_repository",
    "Create a new remote repository on GitHub via authenticated API, configure remotes, and push initial commit.",
    {
        "repo_name": "string (required) — repository name",
        "description": "string (optional) — repository description",
        "private": "boolean (optional, default: false) — private or public repository",
        "folder_path": "string (optional) — local project path to push, defaults to active workspace",
    },
)
def create_github_repository_tool(
    db: Session,
    repo_name: str,
    description: str = "",
    private: bool = False,
    folder_path: str = "",
) -> dict:
    from pathlib import Path
    from app.services.workspace_manager import workspace_manager
    from app.services.github_service import github_service
    target_dir = Path(folder_path).resolve() if folder_path else workspace_manager.get_active_workspace()
    return github_service.create_and_push_repository(
        repo_dir=target_dir,
        repo_name=repo_name,
        description=description,
        private=private,
    )


@registry.register(
    "open_action",
    "Open a configured folder, URL, or application by name.",
    {"action_name": "string (required) — name of the configured action"},
)
def open_action(db: Session, action_name: str) -> dict:
    from app.services.pc_action_service import pc_action_service
    from app.models.file_config import QuickAction
    from sqlalchemy import select
    stmt = select(QuickAction).where(QuickAction.name.ilike(f"%{action_name}%"))
    action = db.scalars(stmt).first()
    if not action:
        return {"error": f"No action found matching '{action_name}'"}
    return pc_action_service.execute_action(db, action.id)


@registry.register(
    "web_search",
    "Search the live internet for current information, recent news, live documentation, weather, software updates, or facts. Always use this when answering queries about recent events or external web knowledge.",
    {
        "query": "string (required) — concise search terms or questions to search the web for",
        "max_results": "integer (optional, default: 5) — number of results to fetch (1-10)",
    },
)
def web_search(db: Session, query: str, max_results: int = 5) -> dict:
    from app.services.web_search_service import web_search_service
    return web_search_service.search(query=query, max_results=max_results)


@registry.register(
    "read_webpage",
    "Fetch and extract readable text from a specific webpage URL. Use this to read full articles, documentation pages, or references found via web_search.",
    {
        "url": "string (required) — full webpage URL starting with http:// or https://",
    },
)
def read_webpage(db: Session, url: str) -> dict:
    from app.services.web_search_service import web_search_service
    return web_search_service.fetch_page(url=url)


@registry.register(
    "deliberate_with_peer",
    "Consult a secondary Qwen3:8b peer model to discuss, review, and stress-test complex ideas, code, logic, or plans before finalizing a consensus answer.",
    {
        "topic_or_draft": "string (required) — the proposed solution, idea, or problem to discuss",
        "specific_question": "string (optional) — specific edge cases, risks, or questions for the peer reviewer to focus on",
    },
)
def deliberate_with_peer(db: Session, topic_or_draft: str, specific_question: str = "") -> dict:
    import httpx
    from app.services.deliberation_service import CRITIC_SYSTEM_PROMPT
    from app.core.config import settings

    messages = [
        {"role": "system", "content": CRITIC_SYSTEM_PROMPT},
        {
            "role": "user",
            "content": f"TOPIC / PROPOSAL:\n{topic_or_draft}\n\nSPECIFIC FOCUS:\n{specific_question or 'Review for correctness, edge cases, and optimization'}",
        },
    ]

    payload = {
        "model": settings.OLLAMA_MODEL,
        "messages": messages,
        "stream": False,
        "options": {"temperature": 0.7, "top_p": 0.9},
    }

    try:
        with httpx.Client(base_url=settings.OLLAMA_HOST, timeout=60.0) as client:
            resp = client.post("/api/chat", json=payload)
            resp.raise_for_status()
            data = resp.json()
            critique = data.get("message", {}).get("content", "")
    except Exception as e:
        critique = f"Peer discussion completed with note: {e}"

    return {
        "peer_model": settings.OLLAMA_MODEL,
        "peer_critique": critique,
        "status": "Deliberation discussion retrieved.",
    }


# ─── Creator Automation & Social Media Content Tools ─────────────────────────

@registry.register(
    "list_content_channels",
    "List all creator content channels configured for this workstation (No Conclusions Today, Unstable Conclusions, Ashmit Exists), including their purpose, tone, target platforms, and media directories.",
    {},
)
def list_content_channels(db: Session) -> dict:
    from app.services.content_library_service import content_library_service
    channels = content_library_service.list_channels()
    return {
        "channels": [
            {
                "id": c["id"],
                "name": c["name"],
                "purpose": c["purpose"],
                "tone": c["tone"],
                "default_platforms": c.get("default_platforms", []),
                "allowed_directories": list(c.get("paths", {}).values()),
                "default_hashtags": c.get("default_hashtags", []),
            }
            for c in channels
        ],
        "count": len(channels),
    }


@registry.register(
    "find_latest_channel_content",
    "Locate the most recently rendered or modified video reel/asset for a specific creator channel (e.g. 'Ashmit Exists', 'No Conclusions Today', 'Unstable Conclusions') by inspecting authorized local directories (E:\\output, E:\\obs).",
    {
        "channel": "string (required) — channel name or query (e.g. 'Ashmit Exists', 'Unstable Conclusions', 'No Conclusions Today')",
        "asset_type": "string (optional, default: 'finished_reels') — 'finished_reels' or 'obs_footage'",
    },
)
def find_latest_channel_content(db: Session, channel: str, asset_type: str = "finished_reels") -> dict:
    from app.services.content_library_service import content_library_service
    channel_obj = content_library_service.resolve_channel(channel)
    if not channel_obj:
        available = [c["name"] for c in content_library_service.list_channels()]
        return {"error": f"Unknown channel '{channel}'. Available channels: {', '.join(available)}"}
    return content_library_service.find_latest_asset(channel_obj["id"], asset_type=asset_type)


@registry.register(
    "draft_channel_post",
    "Prepare a channel-tailored social post draft (hook title, engaging caption, channel-specific hashtags, and preview card) for YouTube Shorts or Instagram Reels. NEVER publishes automatically; generates a draft pending user review.",
    {
        "channel": "string (required) — target channel name ('Ashmit Exists', 'No Conclusions Today', or 'Unstable Conclusions')",
        "platform": "string (optional, default: 'both') — 'youtube_shorts', 'instagram_reels', or 'both'",
        "topic": "string (optional) — specific topic, hook, or context notes for the reel",
        "file_path": "string (optional) — absolute path to the video file. If omitted, automatically locates the latest finished reel.",
    },
)
def draft_channel_post(db: Session, channel: str, platform: str = "both", topic: str = "", file_path: str = "") -> dict:
    import os
    from app.services.content_draft_service import content_draft_service
    from app.services.publishing_service import compute_file_hash
    from app.models.scheduled_post import ScheduledPost

    result = content_draft_service.generate_post_draft(
        channel_query=channel,
        platform=platform,
        topic_or_context=topic,
        file_path=file_path,
    )
    if not result.get("success"):
        return result

    media_path = result.get("file", {}).get("path", "")
    media_hash = ""
    if media_path and os.path.exists(media_path):
        try:
            media_hash = compute_file_hash(media_path)
        except Exception as e:
            logger.warning(f"Failed to compute media hash: {e}")

    # Check for duplicate post
    duplicate_warning = None
    if media_hash:
        existing = (
            db.query(ScheduledPost)
            .filter(
                ScheduledPost.media_hash == media_hash,
                ScheduledPost.platform == result.get("platform", "both"),
                ScheduledPost.status.in_(["scheduled", "completed", "running"])
            )
            .first()
        )
        if existing:
            duplicate_warning = f"Notice: This media file was already scheduled/published on {existing.executed_at or existing.created_at} (ID: #{existing.id})."

    post_record = ScheduledPost(
        draft_id=result["draft_id"],
        channel_id=result["channel"]["id"],
        channel_name=result["channel"]["name"],
        platform=result["platform"],
        media_path=media_path,
        media_filename=result.get("file", {}).get("name", ""),
        media_size_bytes=result.get("file", {}).get("size_bytes", 0),
        media_hash=media_hash,
        title=result["draft"]["title"],
        caption=result["draft"]["caption"],
        hashtags=result["draft"]["hashtags"],
        description=result["draft"].get("notes", ""),
        status="draft",
        approved_by_user=False,
    )
    db.add(post_record)
    db.commit()
    db.refresh(post_record)

    return {
        "status": "DRAFT_PENDING_APPROVAL",
        "draft_id": result["draft_id"],
        "post_id": post_record.id,
        "channel": result["channel"]["name"],
        "platform": result["platform"],
        "file_path": media_path,
        "title": result["draft"]["title"],
        "caption": result["draft"]["caption"],
        "hashtags": result["draft"]["hashtags"],
        "preview_markdown": result["preview_markdown"],
        "duplicate_warning": duplicate_warning,
        "instruction": "Present the preview markdown to the user and ask for explicit approval before publishing or scheduling.",
    }


@registry.register(
    "approve_and_schedule_post",
    "Approve a previously drafted post and either publish it immediately or schedule it for a future timestamp. REQUIRES prior user confirmation.",
    {
        "draft_id": "string (required) — draft ID (e.g. 'draft_ashmit_exists_1728559000') or database post ID",
        "scheduled_time": "string (optional) — scheduled publication datetime in ISO format 'YYYY-MM-DD HH:MM:SS' (Asia/Kolkata reference). Leave empty if publish_now is true.",
        "publish_now": "boolean (optional, default: false) — publish immediately upon approval",
    },
)
def approve_and_schedule_post(db: Session, draft_id: str, scheduled_time: str = "", publish_now: bool = False) -> dict:
    from datetime import datetime
    from app.models.scheduled_post import ScheduledPost
    from app.services.publishing_service import publishing_service

    post = None
    if str(draft_id).isdigit():
        post = db.query(ScheduledPost).filter(ScheduledPost.id == int(draft_id)).first()
    if not post:
        post = db.query(ScheduledPost).filter(ScheduledPost.draft_id == str(draft_id)).first()

    if not post:
        return {"error": f"No post found for draft ID '{draft_id}'. Please check list_scheduled_posts."}

    post.approved_by_user = True
    post.approved_at = datetime.utcnow()

    sched_dt = None
    if scheduled_time:
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d"):
            try:
                sched_dt = datetime.strptime(scheduled_time.strip(), fmt)
                break
            except ValueError:
                pass
        if not sched_dt:
            return {"error": f"Invalid scheduled_time format '{scheduled_time}'. Expected 'YYYY-MM-DD HH:MM:SS'."}

    if publish_now or not sched_dt:
        post.status = "approved"
        db.commit()
        res = publishing_service.execute_publish(db, post.id)
        return {
            "status": "published" if res.get("success") else "failed",
            "post_id": post.id,
            "draft_id": post.draft_id,
            "channel": post.channel_name,
            "platform": post.platform,
            "result": res,
        }
    else:
        post.scheduled_time = sched_dt
        post.status = "approved"
        db.commit()
        return {
            "status": "scheduled",
            "post_id": post.id,
            "draft_id": post.draft_id,
            "channel": post.channel_name,
            "platform": post.platform,
            "scheduled_time": sched_dt.isoformat(),
            "message": f"Post approved and scheduled for {scheduled_time} (Asia/Kolkata). Will be published automatically by the queue worker.",
        }


@registry.register(
    "list_scheduled_posts",
    "List social media drafts, scheduled queue items, and publication history across all channels.",
    {
        "status": "string (optional, default: 'all') — filter by 'all', 'draft', 'approved', 'completed', 'failed', 'cancelled'",
    },
)
def list_scheduled_posts(db: Session, status: str = "all") -> dict:
    from app.models.scheduled_post import ScheduledPost

    query = db.query(ScheduledPost)
    if status != "all":
        query = query.filter(ScheduledPost.status == status.lower().strip())
    posts = query.order_by(ScheduledPost.id.desc()).limit(20).all()

    items = []
    for p in posts:
        items.append({
            "id": p.id,
            "draft_id": p.draft_id,
            "channel": p.channel_name,
            "platform": p.platform,
            "title": p.title,
            "status": p.status,
            "approved_by_user": p.approved_by_user,
            "scheduled_time": p.scheduled_time.isoformat() if p.scheduled_time else None,
            "executed_at": p.executed_at.isoformat() if p.executed_at else None,
            "platform_post_url": p.platform_post_url,
            "error_message": p.error_message,
        })
    return {"posts": items, "count": len(items)}


@registry.register(
    "cancel_scheduled_post",
    "Cancel a drafted or scheduled social post before publication.",
    {
        "draft_id": "string (required) — draft ID or numeric database post ID to cancel",
    },
)
def cancel_scheduled_post(db: Session, draft_id: str) -> dict:
    from app.models.scheduled_post import ScheduledPost

    post = None
    if str(draft_id).isdigit():
        post = db.query(ScheduledPost).filter(ScheduledPost.id == int(draft_id)).first()
    if not post:
        post = db.query(ScheduledPost).filter(ScheduledPost.draft_id == str(draft_id)).first()

    if not post:
        return {"error": f"No post found for draft ID '{draft_id}'."}

    if post.status == "completed":
        return {"error": "Cannot cancel: Post has already been published."}

    post.status = "cancelled"
    db.commit()
    return {
        "status": "cancelled",
        "draft_id": post.draft_id,
        "message": f"Successfully cancelled post #{post.id} ('{post.title}').",
    }


# ─── Reference Library & Blueprints Tools ────────────────────────────────────

@registry.register(
    "search_reference_library",
    "Search code patterns, snippets, architectures, and libraries in Clanker's isolated engineering reference library.",
    {
        "query": "string (required) — keywords, component names, API patterns, or algorithms to search for",
        "framework": "string (optional) — filter by framework (e.g. react, vite, fastapi, threejs)",
        "language": "string (optional) — filter by language (e.g. typescript, python, javascript)",
        "category": "string (optional) — filter by category (e.g. component, config, routing, api, test)",
        "limit": "integer (optional, default: 5) — maximum number of snippet results",
    },
)
def search_reference_library(
    db: Session,
    query: str,
    framework: str = "",
    language: str = "",
    category: str = "",
    limit: int = 5,
) -> dict:
    from app.services.reference_library_service import reference_library_service

    results = reference_library_service.search_references(
        query=query,
        framework=framework or None,
        language=language or None,
        category=category or None,
        limit=limit,
    )
    return {
        "query": query,
        "result_count": len(results),
        "snippets": results,
    }


@registry.register(
    "intake_reference_repository",
    "Clone and index an external GitHub repository into Clanker's isolated reference library on E:\\AI\\references.",
    {
        "url": "string (required) — GitHub clone URL (e.g. https://github.com/owner/repo)",
        "category": "string (optional) — category: websites, saas, dashboards, mobile, landing-pages, components, animations, developer-tools, ui-kits",
        "custom_name": "string (optional) — custom name for the reference folder",
    },
)
def intake_reference_repository_tool(
    db: Session,
    url: str,
    category: str = "",
    custom_name: str = "",
) -> dict:
    from app.services.reference_library_service import reference_library_service

    try:
        res = reference_library_service.add_repository_by_url(
            url=url,
            custom_name=custom_name or None,
            category=category or None,
        )
        return {"success": True, "details": res}
    except Exception as e:
        return {"success": False, "error": str(e)}


@registry.register(
    "read_reference_file",
    "Safely read a source file or manifest from an indexed reference repository with license and attribution notice.",
    {
        "repo_id": "string (required) — repository ID from reference library (e.g. react-ts-vite-reference)",
        "rel_path": "string (required) — relative path of the file to inspect (e.g. src/App.tsx, package.json)",
        "max_lines": "integer (optional, default: 200) — maximum lines to read",
    },
)
def read_reference_file(
    db: Session,
    repo_id: str,
    rel_path: str,
    max_lines: int = 200,
) -> dict:
    from app.services.reference_library_service import reference_library_service

    try:
        return reference_library_service.read_reference_file(
            repo_id=repo_id,
            rel_path=rel_path,
            max_lines=max_lines,
        )
    except Exception as e:
        return {"error": f"Failed to read reference file '{repo_id}/{rel_path}': {e}"}


@registry.register(
    "list_project_blueprints",
    "List curated engineering blueprints for common software project types (React, Next.js, FastAPI, Three.js, etc.).",
    {
        "category": "string (optional) — filter by project type (e.g. frontend, backend, fullstack, automation, cli, desktop, ml, mobile)",
    },
)
def list_project_blueprints(
    db: Session,
    category: str = "",
) -> dict:
    from app.services.reference_library_service import reference_library_service

    blueprints = reference_library_service.list_blueprints(category=category or None)
    summary = [
        {
            "id": b["id"],
            "title": b["title"],
            "project_type": b["project_type"],
            "description": b["description"],
            "setup_commands": b.get("setup_commands", []),
        }
        for b in blueprints
    ]
    return {
        "count": len(summary),
        "blueprints": summary,
    }


@registry.register(
    "get_project_blueprint",
    "Retrieve the full specification, directory structure, dependencies, and setup commands of a curated project blueprint.",
    {
        "blueprint_id": "string (required) — blueprint identifier (e.g. react-ts-website, fastapi-backend, threejs-3d-website)",
    },
)
def get_project_blueprint(
    db: Session,
    blueprint_id: str,
) -> dict:
    from app.services.reference_library_service import reference_library_service

    bp = reference_library_service.get_blueprint(blueprint_id)
    if not bp:
        return {"error": f"Blueprint '{blueprint_id}' not found. Use list_project_blueprints to see available IDs."}
    return {
        "id": bp["id"],
        "title": bp["title"],
        "project_type": bp["project_type"],
        "description": bp["description"],
        "structure": bp.get("structure", []),
        "prerequisites": bp.get("prerequisites", []),
        "setup_commands": bp.get("setup_commands", []),
        "test_commands": bp.get("test_commands", []),
        "design_guidelines": bp.get("design_guidelines", ""),
        "file_names": list(bp.get("files", {}).keys()),
    }


@registry.register(
    "import_project_blueprint",
    "Safely scaffold a curated blueprint into the active project workspace without overwriting existing files unless requested.",
    {
        "blueprint_id": "string (required) — blueprint identifier to scaffold",
        "overwrite": "boolean (optional, default: false) — whether to overwrite conflicting files",
    },
)
def import_project_blueprint(
    db: Session,
    blueprint_id: str,
    overwrite: bool = False,
) -> dict:
    from app.services.reference_library_service import reference_library_service
    from app.services.workspace_service import workspace_service

    target_dir = workspace_service.get_active_workspace()
    try:
        return reference_library_service.import_blueprint(
            blueprint_id=blueprint_id,
            target_dir=target_dir,
            overwrite=overwrite,
        )
    except Exception as e:
        return {"error": f"Failed to import blueprint '{blueprint_id}': {e}"}


@registry.register(
    "delegate_to_codex",
    "Delegate engineering, refactoring, or multi-file coding to Codex CLI in the active project root.",
    {
        "instruction": "string (required) — prompt or task description for Codex CLI",
        "model": "string (optional) — Ollama coder model, default: qwen2.5-coder:7b",
        "timeout_seconds": "integer (optional, default: 180) — timeout in seconds",
    },
)
def delegate_to_codex_tool(
    db: Session,
    instruction: str,
    model: str = "",
    timeout_seconds: int = 180,
) -> dict:
    import asyncio
    import concurrent.futures
    from app.services.codex_service import codex_service
    from app.services.workspace_service import workspace_service

    active = workspace_service.get_active_workspace()
    if not active or not active.exists():
        return {"error": "No active workspace is open. Please open a project first."}

    try:
        with concurrent.futures.ThreadPoolExecutor() as pool:
            return pool.submit(
                asyncio.run,
                codex_service.execute_task(
                    workspace_path=str(active),
                    instruction=instruction,
                    model=model or None,
                    timeout_seconds=timeout_seconds,
                ),
            ).result()
    except Exception as e:
        return {"error": f"Failed to delegate to Codex CLI: {e}"}


@registry.register(
    "trigger_n8n_workflow",
    "Trigger an n8n workflow and return execution results.",
    {
        "workflow_id": "string (required) — ID of the n8n workflow",
        "payload": "object (optional) — JSON payload for workflow webhook",
    },
)
def trigger_n8n_workflow_tool(
    db: Session,
    workflow_id: str,
    payload: dict = None,
) -> dict:
    from app.services.n8n_service import n8n_service
    return n8n_service.execute_workflow(workflow_id, payload or {})


@registry.register(
    "delegate_to_mini_swe",
    "Delegate an autonomous coding, debugging, or multi-file software engineering task to mini-SWE-agent in the active project root.",
    {
        "instruction": "string (required) — prompt or task description for mini-SWE-agent",
        "model": "string (optional) — LiteLLM model string, default: ollama/qwen2.5-coder:7b",
        "step_limit": "integer (optional, default: 15) — maximum agent interaction steps",
        "timeout_seconds": "integer (optional, default: 300) — timeout in seconds",
    },
)
def delegate_to_mini_swe_tool(
    db: Session,
    instruction: str,
    model: str = "",
    step_limit: int = 15,
    timeout_seconds: int = 300,
) -> dict:
    import asyncio
    import concurrent.futures
    from app.services.mini_swe_service import mini_swe_service
    from app.services.workspace_service import workspace_service

    active = workspace_service.get_active_workspace()
    if not active or not active.exists():
        return {"error": "No active workspace is open. Please open a project first."}

    try:
        with concurrent.futures.ThreadPoolExecutor() as pool:
            return pool.submit(
                asyncio.run,
                mini_swe_service.execute_task(
                    workspace_path=str(active),
                    instruction=instruction,
                    model=model or None,
                    step_limit=step_limit,
                    timeout_seconds=timeout_seconds,
                ),
            ).result()
    except Exception as e:
        return {"error": f"Failed to delegate to mini-SWE-agent: {e}"}


# ─── Document Intelligence Tools ─────────────────────────────────────────────

@registry.register(
    "list_uploaded_documents",
    "List uploaded documents in the user's Document Library (PDF, DOCX, TXT, MD, CSV, XLSX, PPTX, Images).",
    {
        "query": "string (optional) — filter documents by filename",
    },
)
def list_uploaded_documents_tool(db: Session, query: str = "") -> dict:
    from app.services.document_retrieval_service import document_retrieval_service
    docs = document_retrieval_service.list_documents(db, query=query)
    return {
        "documents": [
            {
                "id": d.id,
                "filename": d.filename,
                "file_ext": d.file_ext,
                "page_count": d.page_count,
                "status": d.status,
                "ocr_used": bool(d.ocr_used),
                "has_tables": bool(d.has_tables),
                "visual_limitations": d.visual_limitations or "",
            }
            for d in docs
        ]
    }


@registry.register(
    "search_documents",
    "Search uploaded documents using hybrid semantic + keyword retrieval and return relevant chunks with exact page numbers.",
    {
        "query": "string (required) — search question or keywords",
        "document_id": "integer (optional) — restrict search to a specific document ID",
        "top_k": "integer (optional, default: 6) — maximum chunks to retrieve",
    },
)
def search_documents_tool(
    db: Session,
    query: str,
    document_id: Optional[int] = None,
    top_k: int = 6,
) -> dict:
    from app.services.document_retrieval_service import document_retrieval_service, sanitize_untrusted_text
    doc_ids = [int(document_id)] if document_id else None
    results = document_retrieval_service.search_chunks(
        db=db,
        query=query,
        document_ids=doc_ids,
        top_k=max(1, min(int(top_k or 6), 12)),
    )
    for r in results:
        r["content"] = sanitize_untrusted_text(r.get("content", ""))
    return {"query": query, "results": results, "count": len(results)}


@registry.register(
    "get_document_pages",
    "Read extracted text, headings, and tables from specific page numbers of an uploaded document.",
    {
        "document_id": "integer (required) — ID of the document",
        "page_start": "integer (optional, default: 1) — starting page number (1-indexed)",
        "page_end": "integer (optional, default: 3) — ending page number",
    },
)
def get_document_pages_tool(
    db: Session,
    document_id: int,
    page_start: int = 1,
    page_end: int = 3,
) -> dict:
    from app.models.document import Document
    from app.services.document_retrieval_service import document_retrieval_service, sanitize_untrusted_text

    doc = db.get(Document, int(document_id))
    if not doc:
        return {"error": f"Document #{document_id} not found."}
    pages = document_retrieval_service.get_document_pages(
        db, int(document_id), page_start=int(page_start), page_end=int(page_end)
    )
    return {
        "document_id": doc.id,
        "filename": doc.filename,
        "visual_limitations": doc.visual_limitations or "",
        "pages": [
            {
                "page_number": p.page_number,
                "page_label": p.page_label,
                "ocr_applied": bool(p.ocr_applied),
                "content": sanitize_untrusted_text(p.text_content[:4000]),
            }
            for p in pages
        ],
    }


@registry.register(
    "compare_documents",
    "Retrieve balanced excerpts from two uploaded documents for side-by-side comparison.",
    {
        "document_id_a": "integer (required) — first document ID",
        "document_id_b": "integer (required) — second document ID",
        "aspect": "string (optional) — specific topic or metric to compare",
    },
)
def compare_documents_tool(
    db: Session,
    document_id_a: int,
    document_id_b: int,
    aspect: str = "overview summary main points comparison",
) -> dict:
    from app.services.document_retrieval_service import document_retrieval_service, sanitize_untrusted_text
    q = aspect.strip() or "overview summary comparison"
    res_a = document_retrieval_service.search_chunks(db, q, document_ids=[int(document_id_a)], top_k=4)
    res_b = document_retrieval_service.search_chunks(db, q, document_ids=[int(document_id_b)], top_k=4)
    for r in res_a + res_b:
        r["content"] = sanitize_untrusted_text(r.get("content", ""))
    return {"document_a_excerpts": res_a, "document_b_excerpts": res_b}








