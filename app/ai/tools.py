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
