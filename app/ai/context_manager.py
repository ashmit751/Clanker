"""
Context manager — assembles relevant context before sending to Ollama.
Only includes information relevant to the current query.
Modular: can later be upgraded to embeddings/vector search.
"""
from datetime import datetime
from sqlalchemy.orm import Session
from app.core.config import settings
from app.ai.tools import registry
from app.services.memory_service import memory_service
from app.services.task_service import task_service
from app.services.project_service import project_service
from pathlib import Path
from app.services.workspace_service import workspace_service
from app.services.obsidian_vault_service import obsidian_vault_service
from app.core.logging import get_logger

logger = get_logger(__name__)


def get_active_project_context(db: Session) -> str:
    """
    Build explicit project-context layer for the active workspace:
    - Root directory
    - Detected technology stack & architecture
    - Manifests, entry points, and directory layout
    - Lifecycle commands (dev, build, test)
    - Active background servers & ports
    - Uncommitted git changes
    """
    try:
        active_root = workspace_service.get_active_workspace()
        if not active_root or not active_root.exists():
            return ""

        info = workspace_service.detect_project_type(str(active_root), db=db)
        lines = [
            f"- Authoritative Canonical Workspace Root: {active_root}",
            f"- Project Identifier / Name: {active_root.name}",
            f"- Project Type / Stack: {info.get('type', 'General Codebase')} ({info.get('language', 'Plaintext')})",
            "- MANDATORY SCOPE: All workspace operations (read_workspace_file, edit_workspace_file, write_workspace_file, run_workspace_command) operate strictly on this project root. Never target external directories or Clanker's host repo.",
        ]

        # Lifecycle commands
        cmds = []
        if info.get("dev_cmd"):
            cmds.append(f"Dev: `{info['dev_cmd']}`")
        if info.get("build_cmd"):
            cmds.append(f"Build: `{info['build_cmd']}`")
        if info.get("test_cmd"):
            cmds.append(f"Test: `{info['test_cmd']}`")
        if cmds:
            lines.append(f"- Lifecycle Commands: {', '.join(cmds)}")

        # Root files and entry points
        entries = []
        try:
            for child in sorted(active_root.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower())):
                if child.name in (".git", "node_modules", "venv", ".venv", "__pycache__", ".pytest_cache", "dist", "build"):
                    continue
                if child.is_dir():
                    # Check for immediate notable sub-items in src/ or app/
                    if child.name.lower() in ("src", "app", "components", "pages", "routes"):
                        sub_items = [s.name for s in sorted(child.iterdir())[:6] if not s.name.startswith(".")]
                        entries.append(f"{child.name}/ ({', '.join(sub_items)})")
                    else:
                        entries.append(f"{child.name}/")
                else:
                    entries.append(child.name)
                if len(entries) >= 20:
                    break
        except Exception:
            pass

        if entries:
            lines.append(f"- Key Files & Structure: {', '.join(entries[:15])}")

        # Active servers
        bg_procs = workspace_service.list_background_processes()
        active_servers = [p for p in bg_procs if str(Path(p.get("cwd", "")).resolve()) == str(active_root.resolve())]
        if active_servers:
            srv_desc = [f"{s.get('url', 'port ' + str(s.get('port')))} (PID: {s.get('pid')})" for s in active_servers]
            lines.append(f"- Running Local Servers: {', '.join(srv_desc)}")

        # Git status
        git_res = workspace_service.get_git_status(str(active_root), db=db)
        if git_res.get("is_git"):
            branch = git_res.get("branch", "main")
            summary = git_res.get("summary", "clean")
            lines.append(f"- Git Status: Branch `{branch}` ({summary})")

        return "\n".join(lines)
    except Exception as e:
        logger.warning(f"Failed to assemble active project context: {e}")
        return ""


def build_system_message(db: Session, user_query: str = "") -> str:
    """
    Build the system message for this request.
    Includes: base personality, relevant memories, today's tasks summary, tool descriptions.
    """
    base_prompt = settings.get_system_prompt()
    parts = [base_prompt]

    # Current datetime
    now = datetime.now()
    parts.append(f"\n## Current Context\nDate/Time: {now.strftime('%A, %B %d, %Y — %H:%M')}")

    # ── Layer 1: Core Behavioral Rules & Identity from Obsidian Brain ────────
    if obsidian_vault_service.is_available():
        core_rules = obsidian_vault_service.get_core_rules()
        if core_rules:
            parts.append(f"\n## Authoritative Core Rules & Identity (Obsidian Brain)\n{core_rules}")

        # ── Layer 2: Contextual Personality Guidance ─────────────────────────
        if user_query:
            pers_guide = obsidian_vault_service.get_personality_guidance(user_query)
            if pers_guide:
                parts.append(f"\n## Personality Mode\n{pers_guide}")

        # ── Layer 3: Relevant Knowledge & Memory Notes from Obsidian Brain ────
        if user_query:
            vault_context = obsidian_vault_service.format_context_prompt(
                user_query,
                budget_chars=settings.OBSIDIAN_CONTEXT_BUDGET_CHARS,
            )
            if vault_context:
                parts.append(f"\n{vault_context}")

    # ── Layer 4: Operational Memories & Preferences from SQLite ──────────────
    if user_query:
        # Structured memories (user preferences, verified technical fixes, project checkpoints)
        structured_context = memory_service.format_context_prompt(db, query=user_query)
        if structured_context:
            parts.append(f"\n{structured_context}")
        else:
            legacy_mems = memory_service.get_relevant(db, user_query, limit=3)
            if legacy_mems:
                parts.append("\n## Relevant Memories")
                for mem in legacy_mems:
                    parts.append(f"- {mem.content}")

    # Today's tasks (brief summary)
    today_tasks = task_service.list_today(db)
    overdue_tasks = task_service.list_overdue(db)
    if today_tasks or overdue_tasks:
        parts.append("\n## Task Summary")
        if today_tasks:
            parts.append(f"Today ({len(today_tasks)} tasks): " + ", ".join(t.title for t in today_tasks[:5]))
        if overdue_tasks:
            parts.append(f"Overdue ({len(overdue_tasks)}): " + ", ".join(t.title for t in overdue_tasks[:3]))

    # Active project context layer
    proj_context = get_active_project_context(db)
    if proj_context:
        parts.append(f"\n## Active Project Context\n{proj_context}")

    # ── Layer 5: Engineering Blueprints & Reference Guidance ─────────────────
    if user_query:
        try:
            from app.services.reference_library_service import reference_library_service
            matched_bp = reference_library_service.match_blueprint_for_request(user_query)
            if matched_bp:
                parts.append(
                    f"\n## Recommended Engineering Blueprint: {matched_bp['title']}\n"
                    f"- Blueprint ID: `{matched_bp['id']}`\n"
                    f"- Project Type: {matched_bp['project_type']}\n"
                    f"- Description: {matched_bp['description']}\n"
                    f"- Recommended Structure: {', '.join(matched_bp.get('structure', [])[:8])}\n"
                    f"- Setup Commands: {', '.join(matched_bp.get('setup_commands', []))}\n"
                    f"- Guidance: {matched_bp.get('design_guidelines', '')}\n"
                    f"- Clanker Tip: You can import starter files using `import_project_blueprint(blueprint_id='{matched_bp['id']}')` or search reference code with `search_reference_library`."
                )
        except Exception as e:
            logger.debug(f"Blueprint context match skipped: {e}")

    # Active projects overview
    projects = project_service.list_projects(db, status="active")
    if projects:
        parts.append("\n## All Tracked Projects")
        parts.append(", ".join(p.name for p in projects))

    # Reminders: Daily Morning Routine, Specific Timed Reminders, & Interval Routines
    from app.services.reminder_service import reminder_service
    daily_rems = reminder_service.list_reminders(db, category="daily", status="active")
    specific_rems = reminder_service.list_reminders(db, category="specific", status="active")
    interval_rems = reminder_service.list_reminders(db, category="interval", status="active")
    if daily_rems or specific_rems or interval_rems:
        parts.append("\n## Active Reminders & Routines")
        if interval_rems:
            parts.append("Miscellaneous Allowance / Recurring Routines (repeats every N minutes):")
            for r in interval_rems:
                spoken = f" — phrase: \"{r.spoken_phrase}\"" if r.spoken_phrase else ""
                parts.append(f"- [EVERY {r.interval_minutes}m] {r.title}{spoken}")
        if daily_rems:
            parts.append("Daily Morning Reminders (repeat every day):")
            for r in daily_rems:
                t_str = f" at {r.daily_time}" if r.daily_time else ""
                parts.append(f"- [DAILY{t_str}] {r.title}")
        if specific_rems:
            parts.append("Specific Reminders (timed):")
            for r in specific_rems[:5]:
                t_str = f" due {r.target_time.strftime('%Y-%m-%d %H:%M')}" if r.target_time else ""
                parts.append(f"- [SPECIFIC{t_str}] {r.title}")

    # Tool descriptions
    parts.append("\n## Tools\n" + registry.get_tool_descriptions_text())

    return "\n".join(parts)


def build_messages(
    db: Session,
    conversation_messages: list[dict],
    user_query: str,
) -> list[dict]:
    """
    Build the full message list to send to Ollama.
    System message + conversation history + new user message.
    """
    system_content = build_system_message(db, user_query)
    messages = [{"role": "system", "content": system_content}]

    # Add conversation history (last N messages to keep context window manageable)
    MAX_HISTORY = 12
    history = conversation_messages[-MAX_HISTORY:] if len(conversation_messages) > MAX_HISTORY else conversation_messages
    for msg in history:
        if msg["role"] in ("user", "assistant"):
            c = msg["content"]
            if msg["role"] == "user" and "USER REQUEST:\n" in c:
                c = c.split("USER REQUEST:\n", 1)[1].strip()
            messages.append({"role": msg["role"], "content": c})

    # Add current user message
    messages.append({"role": "user", "content": user_query})
    return messages
