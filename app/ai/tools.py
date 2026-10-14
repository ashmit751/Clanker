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
from typing import Any, Callable
from sqlalchemy.orm import Session
from app.core.logging import get_logger

logger = get_logger(__name__)

TOOL_CALL_PATTERN = re.compile(r"<TOOL_CALL>(.*?)(?:</TOOL_CALL>|$)", re.DOTALL)


def extract_tool_calls(text: str) -> list[dict]:
    """
    Extract tool call JSON blocks from model output.
    Handles:
      1. <TOOL_CALL>...</TOOL_CALL>
      2. <TOOL_CALL>... (unclosed tags from truncated or early-stopping LLMs)
      3. Markdown fenced blocks with {"tool": ...}
      4. Raw JSON objects containing {"tool": "..."}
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
                if isinstance(data, dict) and "tool" in data:
                    calls.append(data)
            except Exception as e:
                logger.warning(f"Failed to parse <TOOL_CALL> content: {e}")

    # 2. Markdown fenced blocks with {"tool": ...}
    if not calls:
        for match in re.finditer(r"```(?:json|tool_call)?\s*(\{[\s\S]*?\})\s*```", text):
            try:
                data = json.loads(match.group(1).strip())
                if isinstance(data, dict) and "tool" in data:
                    calls.append(data)
            except Exception:
                pass

    # 3. Raw JSON object with "tool": "..."
    if not calls:
        for match in re.finditer(r"(\{\s*\"tool\"\s*:\s*\"[^\"]+\"[\s\S]*?\})", text):
            try:
                data = json.loads(match.group(1).strip())
                if isinstance(data, dict) and "tool" in data:
                    calls.append(data)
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
    # Strip markdown fenced code blocks containing tool JSON
    text = re.sub(r"```(?:json|tool_call)?\s*\{[\s\S]*?\"tool\"\s*:\s*\"[^\"]+\"[\s\S]*?\}\s*```", "", text)
    # Strip raw tool JSON objects (both closed and unclosed)
    text = re.sub(r"\{\s*\"tool\"\s*:\s*\"[^\"]+\"[\s\S]*?(?:\}|$)", "", text)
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

    def execute(self, name: str, args: dict, db: Session) -> dict:
        """Execute a tool by name with validated args."""
        if name not in self._tools:
            return {"error": f"Unknown tool: '{name}'. Available: {list(self._tools.keys())}"}
        try:
            return self._tools[name](db=db, **args)
        except TypeError as e:
            return {"error": f"Invalid arguments for tool '{name}': {e}"}
        except Exception as e:
            logger.error(f"Tool '{name}' failed: {e}")
            return {"error": f"Tool '{name}' failed: {e}"}

    def get_tool_descriptions_text(self) -> str:
        """Format tool descriptions for injection into the system prompt."""
        lines = ["Available tools (use when genuinely helpful):"]
        for name, meta in self._descriptions.items():
            lines.append(f"\n**{name}**: {meta['description']}")
            schema = meta['schema']
            if schema:
                lines.append(f"  Arguments: {json.dumps(schema)}")
        lines.append(
            "\nTo use a tool, output the tool call block in this format:\n"
            "<TOOL_CALL>{\"tool\": \"tool_name\", \"args\": {...}}</TOOL_CALL>\n\n"
            "CRITICAL INSTRUCTIONS FOR TOOLS:\n"
            "- When asked questions that require current information, live news, recent updates, web facts, or documentation outside your training cutoff, invoke web_search.\n"
            "- When asked to read a specific website or inspect an article found in web_search, invoke read_webpage.\n"
            "- When the user asks you to take a desktop action (reminders, tasks, memories, files), invoke the appropriate action tool.\n"
            "- If general chatting or answering evergreen questions that do not need live data or actions, respond directly in natural speech without calling tools.\n"
            "- Never output raw JSON or tool syntax directly to the user as your response.\n"
            "- Always enclose any tool call in <TOOL_CALL> and </TOOL_CALL>."
        )
        return "\n".join(lines)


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
    p = Path(file_path)
    if not p.is_absolute():
        active = workspace_service.get_active_workspace()
        if (active / file_path).exists():
            p = active / file_path
        else:
            roots = workspace_service._get_allowed_roots(db)
            for r in roots:
                candidate = r / file_path
                if candidate.exists():
                    p = candidate
                    break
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
    p = Path(file_path)
    if not p.is_absolute():
        p = workspace_service.get_active_workspace() / file_path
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
    "Perform a surgical search-and-replace edit in a project source file.",
    {
        "file_path": "string (required) — file path to modify",
        "target_text": "string (required) — exact block of text or lines to find and replace",
        "replacement_text": "string (required) — new replacement text or lines",
    },
)
def edit_workspace_file(db: Session, file_path: str, target_text: str, replacement_text: str) -> dict:
    from pathlib import Path
    from app.services.workspace_service import workspace_service
    p = Path(file_path)
    if not p.is_absolute():
        active = workspace_service.get_active_workspace()
        if (active / file_path).exists():
            p = active / file_path
        else:
            roots = workspace_service._get_allowed_roots(db)
            for r in roots:
                candidate = r / file_path
                if candidate.exists():
                    p = candidate
                    break
    try:
        res = workspace_service.read_file(str(p), db=db)
        content = res.get("content", "")
        if target_text not in content:
            return {"error": f"target_text not found in {p.name}. Make sure target_text matches existing code exactly."}
        new_content = content.replace(target_text, replacement_text, 1)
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
    },
)
def git_commit_tool(db: Session, message: str, folder_path: str = "") -> dict:
    from app.services.workspace_service import workspace_service
    target = folder_path or str(workspace_service.get_active_workspace())
    try:
        return workspace_service.git_commit(target, message=message, db=db)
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
    "Run terminal/shell commands in the project workspace (e.g. 'npm test', 'pytest', 'git status', 'npm run build', 'pip install').",
    {
        "command": "string (required) — command line string to execute",
        "folder_path": "string (optional) — directory to run in; defaults to active workspace",
        "timeout": "integer (optional, default: 60) — timeout in seconds",
    },
)
def run_workspace_command_tool(db: Session, command: str, folder_path: str = "", timeout: int = 60) -> dict:
    from app.services.workspace_service import workspace_service
    target = folder_path or str(workspace_service.get_active_workspace())
    try:
        return workspace_service.run_command(target, command=command, timeout=timeout, db=db)
    except Exception as e:
        return {"error": str(e)}


@registry.register(
    "run_terminal_command",
    "Execute any terminal or shell command (e.g. Python scripts, pip, npm, git, tests, system diagnostics, build tools) with full terminal execution allowance.",
    {
        "command": "string (required) — terminal shell command line string to execute",
        "folder_path": "string (optional) — working directory for command; defaults to active workspace",
        "timeout": "integer (optional, default: 60) — timeout in seconds",
    },
)
def run_terminal_command_tool(db: Session, command: str, folder_path: str = "", timeout: int = 60) -> dict:
    return run_workspace_command_tool(db, command=command, folder_path=folder_path, timeout=timeout)


@registry.register(
    "execute_terminal_command",
    "Execute terminal code and commands directly in the shell.",
    {
        "command": "string (required) — command line to run in terminal",
        "folder_path": "string (optional) — execution directory",
        "timeout": "integer (optional, default: 60) — timeout in seconds",
    },
)
def execute_terminal_command_tool(db: Session, command: str, folder_path: str = "", timeout: int = 60) -> dict:
    return run_workspace_command_tool(db, command=command, folder_path=folder_path, timeout=timeout)


@registry.register(
    "run_command",
    "Run terminal commands and shell code.",
    {
        "command": "string (required) — shell command to run",
        "folder_path": "string (optional) — directory to run in",
        "timeout": "integer (optional, default: 60) — timeout in seconds",
    },
)
def run_command_tool(db: Session, command: str, folder_path: str = "", timeout: int = 60) -> dict:
    return run_workspace_command_tool(db, command=command, folder_path=folder_path, timeout=timeout)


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


# ─── CLANKER CODE / WORKSPACE & GIT TOOLS ───────────────────────────────────

@registry.register(
    "list_workspace_files",
    "List files and folders in the currently active project workspace. Use this to discover repository structure, files, and directories.",
    {
        "folder_path": "string (optional) — subfolder path or empty for workspace root",
    },
)
def list_workspace_files(db: Session, folder_path: str = "") -> dict:
    from app.services.workspace_service import workspace_service
    target = folder_path.strip() or workspace_service.get_active_workspace()
    try:
        return workspace_service.get_file_tree(str(target), db)
    except Exception as e:
        return {"error": str(e)}


@registry.register(
    "read_workspace_file",
    "Read the full contents and line count of a file inside the active workspace.",
    {
        "file_path": "string (required) — relative or absolute path of file to read",
    },
)
def read_workspace_file(db: Session, file_path: str) -> dict:
    from app.services.workspace_service import workspace_service
    from pathlib import Path
    p = Path(file_path)
    if not p.is_absolute():
        p = workspace_service.get_active_workspace() / p
    try:
        return workspace_service.read_file(str(p), db)
    except Exception as e:
        return {"error": str(e)}


@registry.register(
    "search_workspace_code",
    "Search text, symbols, class names, or function references across files in the workspace.",
    {
        "query": "string (required) — search pattern or text to match",
        "extension": "string (optional) — filter by file extension, e.g. '.py' or '.js'",
        "max_results": "integer (optional, default 30) — limit number of matching lines returned",
    },
)
def search_workspace_code(db: Session, query: str, extension: str = "", max_results: int = 30) -> dict:
    from app.services.workspace_service import workspace_service
    root = workspace_service.get_active_workspace()
    try:
        results = workspace_service.search_workspace(
            folder_path=str(root),
            query=query,
            extension=extension.strip() or None,
            max_results=max_results,
            db=db,
        )
        return {"query": query, "results": results, "count": len(results)}
    except Exception as e:
        return {"error": str(e)}


@registry.register(
    "write_workspace_file",
    "Create a new file or completely overwrite an existing file in the active workspace. Automatically creates parent directories.",
    {
        "file_path": "string (required) — relative or absolute file path to write",
        "content": "string (required) — the full code/text content to write",
    },
)
def write_workspace_file(db: Session, file_path: str, content: str) -> dict:
    from app.services.workspace_service import workspace_service
    from pathlib import Path
    p = Path(file_path)
    if not p.is_absolute():
        p = workspace_service.get_active_workspace() / p
    try:
        return workspace_service.write_file(str(p), content, db)
    except Exception as e:
        return {"error": str(e)}


@registry.register(
    "edit_workspace_file",
    "Perform a targeted search-and-replace edit on a file in the workspace. Replaces search_snippet with replacement. Safer than full overwrites.",
    {
        "file_path": "string (required) — relative or absolute path of file to modify",
        "search_snippet": "string (required) — the exact lines of existing code to locate and replace",
        "replacement": "string (required) — the replacement code block to substitute in place of search_snippet",
    },
)
def edit_workspace_file(db: Session, file_path: str, search_snippet: str, replacement: str) -> dict:
    from app.services.workspace_service import workspace_service
    from pathlib import Path
    p = Path(file_path)
    if not p.is_absolute():
        p = workspace_service.get_active_workspace() / p
    try:
        read_res = workspace_service.read_file(str(p), db)
        current_content = read_res.get("content", "")
        if search_snippet not in current_content:
            return {
                "success": False,
                "error": f"Search snippet not found in {file_path}. Verify line indentation or file contents.",
            }
        new_content = current_content.replace(search_snippet, replacement, 1)
        save_res = workspace_service.write_file(str(p), new_content, db)
        return {"success": True, "file": str(p), "message": "File edited successfully."}
    except Exception as e:
        return {"success": False, "error": str(e)}


@registry.register(
    "git_status",
    "Inspect the Git branch and uncommitted changes in the active workspace repository.",
    {},
)
def git_status(db: Session) -> dict:
    from app.services.workspace_service import workspace_service
    root = workspace_service.get_active_workspace()
    try:
        return workspace_service.get_git_status(str(root), db)
    except Exception as e:
        return {"error": str(e)}


@registry.register(
    "git_commit",
    "Stage files and create a Git commit with a descriptive message in the active workspace.",
    {
        "message": "string (required) — conventional commit message (e.g. 'feat: add auth route')",
        "files": "list of strings (optional) — specific files to stage, or empty for all modified files",
    },
)
def git_commit(db: Session, message: str, files: list = None) -> dict:
    from app.services.workspace_service import workspace_service
    root = workspace_service.get_active_workspace()
    try:
        return workspace_service.git_commit(str(root), message, files, db)
    except Exception as e:
        return {"error": str(e)}


@registry.register(
    "git_push",
    "Push committed changes to the remote Git repository.",
    {
        "remote": "string (optional, default: 'origin') — git remote name",
        "branch": "string (optional) — branch name or active branch if omitted",
    },
)
def git_push(db: Session, remote: str = "origin", branch: str = "") -> dict:
    from app.services.workspace_service import workspace_service
    root = workspace_service.get_active_workspace()
    try:
        return workspace_service.git_push(str(root), remote=remote, branch=branch.strip() or None, db=db)
    except Exception as e:
        return {"error": str(e)}


@registry.register(
    "git_pull",
    "Pull latest commits from the remote Git repository.",
    {
        "remote": "string (optional, default: 'origin') — git remote name",
        "branch": "string (optional) — branch name or active branch if omitted",
    },
)
def git_pull(db: Session, remote: str = "origin", branch: str = "") -> dict:
    from app.services.workspace_service import workspace_service
    root = workspace_service.get_active_workspace()
    try:
        return workspace_service.git_pull(str(root), remote=remote, branch=branch.strip() or None, db=db)
    except Exception as e:
        return {"error": str(e)}


@registry.register(
    "git_diff",
    "View git diff of uncommitted changes in the active workspace.",
    {
        "file_path": "string (optional) — relative path of a specific file, or omitted for entire working tree",
        "staged": "boolean (optional, default: false) — whether to view staged differences",
    },
)
def git_diff(db: Session, file_path: str = "", staged: bool = False) -> dict:
    from app.services.workspace_service import workspace_service
    root = workspace_service.get_active_workspace()
    try:
        return workspace_service.git_diff(
            folder_path=str(root),
            file_path=file_path.strip() or None,
            staged=staged,
            db=db,
        )
    except Exception as e:
        return {"error": str(e)}




