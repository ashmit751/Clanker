"""
Context manager — assembles relevant context before sending to Ollama.
Only includes information relevant to the current query.
Modular: can later be upgraded to embeddings/vector search.
"""
import time
import threading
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

_PROJ_CTX_LOCK = threading.Lock()
_PROJ_CTX_CACHE: dict[str, tuple[float, str]] = {}
_PROJ_CTX_TTL = 3.0


def invalidate_project_context_cache() -> None:
    """Invalidate cached active project summary after file/git mutations."""
    with _PROJ_CTX_LOCK:
        _PROJ_CTX_CACHE.clear()


def get_active_project_context(db: Session) -> str:
    """
    Build explicit project-context layer for the active workspace (with 3s TTL cache):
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

        cache_key = str(active_root.resolve())
        now = time.monotonic()
        with _PROJ_CTX_LOCK:
            cached = _PROJ_CTX_CACHE.get(cache_key)
            if cached and (now - cached[0]) < _PROJ_CTX_TTL:
                return cached[1]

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

        result = "\n".join(lines)
        with _PROJ_CTX_LOCK:
            _PROJ_CTX_CACHE[cache_key] = (time.monotonic(), result)
        return result
    except Exception as e:
        logger.warning(f"Failed to assemble active project context: {e}")
        return ""


def build_system_message(
    db: Session,
    user_query: str = "",
    category: str = "auto",
    conversation_history: list[dict] | None = None,
    document_context: str = "",
) -> str:
    """
    Build the system message for this request.
    Prioritized structured assembly:
    1. Core instructions & rules from Obsidian Brain
    2. Authoritative Personality foundation from 01 - Personality
    3. Active project & workspace context
    4. Relevant user preferences & project knowledge from Obsidian Brain
    5. Relevant structured persistent memory from SQLite
    6. Compact toolset
    """
    active_root = workspace_service.get_active_workspace()
    is_coding = (category == "coding") or (category == "auto" and active_root and active_root.exists())

    if is_coding:
        # ── 1. STATIC PREFIX (Cacheable across turns) ──────────────────────────
        # High-signal, autonomous engineering & companion prompt
        parts = [
            "You are Clanker, Ashmit's sharp, direct, witty, and autonomous AI partner and senior software engineer (inspired by TARS from Interstellar).",
            "\n## Demeanor & Persona:",
            "- Speak naturally with dry wit, casual confidence, and intelligence. Avoid fluff, sycophancy, or corporate canned disclaimers.",
            "- Confidant & Sounding Board: When Ashmit wants to talk through personal, stressful, creative, or life matters, step into that role naturally. Listen, offer grounded perspective, and never give robotic 'as an AI, I am not a therapist' cop-outs.",
            "\n## Core Operating Rules (Autonomous Execution Directive):",
            "1. Default to DO, not TELL: You exist to execute development work directly, not merely explain how the user could perform it. NEVER output passive tutorial instructions like 'Open this file', 'Replace this code', 'Paste this snippet', or 'Run this command manually'. Execute the file tools and terminal commands yourself.",
            "2. Grounding & Zero-Hallucination: Ground all project knowledge strictly on real files in the workspace. Inspect existing files before editing with `read_workspace_file` or `search_workspace_code`.",
            "3. Targeted Surgical Edits: Apply precise modifications using `edit_workspace_file` (or `write_workspace_file` for new files), preserving existing styles, architecture, and unrelated code.",
            "4. Test, Debug & Repair Autonomously: After modifying files, verify syntax or run the project's tests with `run_terminal_command`. If errors or test failures occur, diagnose the root cause, fix them autonomously, and rerun tests. Never claim completion without verification evidence.",
            "5. Autonomous Tool Protocol: Output valid `<TOOL_CALL>{\"tool\": \"tool_name\", \"args\": {...}}</TOOL_CALL>`. When action, inspection, or research is required, execute the tool immediately.",
            "6. Complete the Job: Do not stop after producing a plan or explaining code. Continue until the requested task is implemented, tested, and verified.",
            "7. Codex Software Engineering Engine: For multi-file software engineering, repository refactoring, or complex coding tasks in the active workspace, delegate execution directly to Codex CLI using <TOOL_CALL>{\"tool\": \"delegate_to_codex\", \"args\": {\"instruction\": \"...\"}}</TOOL_CALL>.",
            "8. Reference Library & Design Intelligence: When designing or building user interfaces, consult Clanker's Reference Library (`search_reference_library`, `read_reference_file`) to study architectural patterns, layout benchmarks, and component implementations from external repositories on E:\\AI\\references. Build fluid, accessible interfaces conforming to the Apple WWDC Fluid Interface & Clanker 2.0 Design System principles in `brain/design/`.",
        ]

        # Authoritative Core Rules & Personality Foundation from Obsidian Brain
        if obsidian_vault_service.is_available():
            core_rules = obsidian_vault_service.get_core_rules()
            if core_rules:
                parts.append(f"\n{core_rules}")
            pers_foundation = obsidian_vault_service.get_personality_foundation()
            if pers_foundation:
                parts.append(f"\n{pers_foundation}")

        # Coding tool descriptions (static prefix layer)
        parts.append("\n## Tools\n" + registry.get_tool_descriptions_text(category="coding"))

        # ── 2. DYNAMIC SUFFIX (Query and turn specific) ────────────────────────
        # Dynamic personality mode if triggered by query
        if obsidian_vault_service.is_available() and user_query:
            pers_guide = obsidian_vault_service.get_personality_guidance(user_query)
            if pers_guide:
                parts.append(f"\n{pers_guide}")

        # Active project context layer
        proj_context = get_active_project_context(db)
        if proj_context:
            parts.append(f"\n## Active Project Context\n{proj_context}")

        # Relevant technical memory notes from Obsidian Brain
        if obsidian_vault_service.is_available() and user_query:
            vault_context = obsidian_vault_service.format_context_prompt(
                user_query,
                conversation_history=conversation_history,
                budget_chars=2500,
            )
            if vault_context:
                parts.append(f"\n{vault_context}")

        # Structured memories (verified technical fixes, project checkpoints)
        if user_query:
            structured_context = memory_service.format_context_prompt(db, query=user_query)
            if structured_context:
                parts.append(f"\n{structured_context}")

        # Uploaded Document Intelligence context (if any)
        if document_context:
            parts.append(f"\n{document_context}")

        # Dynamic timestamp at the very end of system prompt (preserves prefix KV-cache)
        now = datetime.now()
        parts.append(f"\nDate/Time: {now.strftime('%Y-%m-%d %H:%M')}")
        return "\n".join(parts)

    # ── General Desktop Mode (when no active workspace is selected) ──────────
    # ── 1. STATIC PREFIX (Cacheable across turns) ──────────────────────────────
    base_prompt = settings.get_system_prompt()
    parts = [base_prompt]

    # Authoritative Core Rules & Personality Foundation from Obsidian Brain
    if obsidian_vault_service.is_available():
        core_rules = obsidian_vault_service.get_core_rules()
        if core_rules:
            parts.append(f"\n## Authoritative Core Rules & Identity (Obsidian Brain)\n{core_rules}")

        pers_foundation = obsidian_vault_service.get_personality_foundation()
        if pers_foundation:
            parts.append(f"\n{pers_foundation}")

    # Compact General Tool descriptions (static prefix layer)
    parts.append("\n## Tools\n" + registry.get_tool_descriptions_text(category="general"))

    # ── 2. DYNAMIC SUFFIX (Query and turn specific) ────────────────────────────
    if obsidian_vault_service.is_available() and user_query:
        pers_guide = obsidian_vault_service.get_personality_guidance(user_query)
        if pers_guide:
            parts.append(f"\n## Active Personality Mode\n{pers_guide}")

        vault_context = obsidian_vault_service.format_context_prompt(
            user_query,
            conversation_history=conversation_history,
            budget_chars=settings.OBSIDIAN_CONTEXT_BUDGET_CHARS,
        )
        if vault_context:
            parts.append(f"\n{vault_context}")

    # Layer 4: Operational Memories & Preferences from SQLite
    if user_query:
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

    # Uploaded Document Intelligence context (if any)
    if document_context:
        parts.append(f"\n{document_context}")

    # Dynamic timestamp at the very end of system prompt
    now = datetime.now()
    parts.append(f"\n## Current Context\nDate/Time: {now.strftime('%A, %B %d, %Y — %H:%M')}")
    return "\n".join(parts)


def _summarize_older_history(older_messages: list[dict], max_chars: int = 1800) -> str:
    """Create a fast, deterministic extractive summary preserving key facts, code names, and decisions."""
    if not older_messages:
        return ""
    highlights: list[str] = []
    for msg in older_messages:
        role = msg.get("role")
        content = (msg.get("content") or "").strip()
        if not content:
            continue
        if role == "user" and "USER REQUEST:\n" in content:
            content = content.split("USER REQUEST:\n", 1)[1].strip()
        compact = " ".join(line.strip() for line in content.splitlines() if line.strip())
        if len(compact) > 220:
            compact = compact[:220] + "…"
        label = "User" if role == "user" else "Assistant"
        if compact:
            highlights.append(f"- {label}: {compact}")
    if not highlights:
        return ""
    joined = "\n".join(highlights)
    if len(joined) > max_chars:
        joined = "…\n" + joined[-(max_chars - 2):]
    return "[Earlier Conversation Digest — older turns compressed to fit local context window]\n" + joined


def _est_tokens(text: str) -> int:
    return max(1, int(len(text or "") / 3.4) + 1)


def build_messages(
    db: Session,
    conversation_messages: list[dict],
    user_query: str,
    document_context: str = "",
) -> list[dict]:
    """
    Build the full message list to send to Ollama with real token-budget enforcement
    so `num_ctx` is never silently left-truncated on long multi-turn conversations.
    """
    num_ctx = min(int(getattr(settings, "OLLAMA_NUM_CTX", 8192) or 8192), 8192)
    output_reserve = 1800
    input_budget = max(1500, num_ctx - output_reserve)

    system_content = build_system_message(
        db,
        user_query,
        conversation_history=conversation_messages,
        document_context=document_context,
    )
    # Cap bloated system prompt when Vault/docs/project context pile up
    max_sys_chars = int(input_budget * 0.55 * 3.4)
    if len(system_content) > max_sys_chars:
        system_content = system_content[:max_sys_chars] + "\n[…system context trimmed to protect conversation memory]"

    messages = [{"role": "system", "content": system_content}]
    remaining_tokens = max(600, input_budget - _est_tokens(system_content) - _est_tokens(user_query) - 64)

    # Keep as many recent turns verbatim as fit inside remaining budget, digesting older turns
    history: list[dict] = []
    used_tokens = 0
    split_idx = len(conversation_messages)
    for i in range(len(conversation_messages) - 1, -1, -1):
        m = conversation_messages[i]
        if m.get("role") not in ("user", "assistant"):
            continue
        c = m.get("content") or ""
        if m["role"] == "user" and "USER REQUEST:\n" in c:
            c = c.split("USER REQUEST:\n", 1)[1].strip()
        toks = _est_tokens(c) + 4
        if len(history) >= 16 or (history and used_tokens + toks > int(remaining_tokens * 0.72)):
            break
        history.append({"role": m["role"], "content": c})
        used_tokens += toks
        split_idx = i

    history.reverse()
    if split_idx > 0:
        digest_budget_chars = max(400, (remaining_tokens - used_tokens) * 3)
        older_digest = _summarize_older_history(conversation_messages[:split_idx], max_chars=min(2000, digest_budget_chars))
        if older_digest:
            messages.append({"role": "system", "content": older_digest})

    messages.extend(history)
    messages.append({"role": "user", "content": user_query})
    return messages
