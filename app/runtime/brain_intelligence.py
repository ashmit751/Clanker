"""
Clanker V2 — Obsidian Brain Intelligence Layer.

Built directly on top of the existing `obsidian_vault_service` and SQLite
`memory_service` — zero competing memory systems, zero destructive vault rewrites.

Provides:
- Canonical memory categorization (`user_preference`, `project_memory`,
  `technical_knowledge`, `workflow_memory`, `task_checkpoint`, `decision`).
- Adaptive recall gate (simple chat skips heavy vault injection).
- Conflict detection against prior decisions/preferences.
- Structured memory writes with frontmatter metadata, Wiki Links, and provenance.
- Incremental project checkpoint updates that preserve decision history.
- Vault maintenance report (duplicates, broken wikilinks, stale checkpoints, conflicts).
"""
from __future__ import annotations

import re
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.logging import get_logger
from app.services.memory_service import memory_service
from app.services.obsidian_vault_service import obsidian_vault_service

logger = get_logger(__name__)

CATEGORY_TO_FOLDER: dict[str, str] = {
    "user_preference": "03 - Memory",
    "preference": "03 - Memory",
    "memory": "03 - Memory",
    "project_memory": "04 - Projects",
    "project": "04 - Projects",
    "technical_knowledge": "05 - Knowledge",
    "knowledge": "05 - Knowledge",
    "workflow_memory": "06 - Sessions",
    "workflow": "06 - Sessions",
    "decision": "07 - Decisions",
    "architecture_decision": "07 - Decisions",
    "task_checkpoint": "08 - Tasks & Bugs",
    "checkpoint": "08 - Tasks & Bugs",
    "task": "08 - Tasks & Bugs",
}

_RECALL_TRIGGER_PATTERNS = (
    r"\b(?:continue|resume|pick\s+up)\s+(?:working\s+on|with|where\s+we\s+left)\b",
    r"\bwhat\s+(?:did\s+we|model|stack|architecture|database|framework|color|style|preference|decision)\b",
    r"\bmy\s+(?:usual|preferred|saved|previous)\s+(?:style|preference|setup|workflow|stack|model|colors?)\b",
    r"\b(?:remember|recall|saved|last\s+time|earlier|previously|checkpoint|decision|history)\b",
    r"\b(?:clanker|lore|obsidian|vault|brain|portfolio|sandbox)\b",
    r"\b(?:my\s+project|this\s+project|our\s+project|project\s+status|remaining\s+tasks|next\s+task)\b",
    r"\bmatch\s+my\b",
)

_TRIVIAL_CHAT_PATTERNS = (
    r"^(?:hi|hey|hello|sup|yo|thanks|thank\s+you|ok|okay|cool|nice|bye|good\s+(?:morning|afternoon|evening|night))[!.?\s]*$",
    r"^\s*\d+\s*[\+\-\*\/]\s*\d+\s*\??\s*$",
)

# Common decision topic groups used for lightweight conflict detection
_DECISION_TOPICS: dict[str, tuple[str, ...]] = {
    "primary_model": ("qwen3:8b", "qwen3.5:9b", "qwen3:14b", "qwen2.5-coder:7b", "llama3", "mistral", "deepseek", "bonsai"),
    "database": ("sqlite", "postgres", "postgresql", "mysql", "mongodb", "supabase"),
    "frontend_framework": ("vanilla js", "react", "vue", "svelte", "angular", "next.js", "nextjs"),
    "image_backend": ("comfyui", "automatic1111", "a1111", "openai", "gemini imagen", "diffusers"),
}


def should_recall_brain(query: str) -> bool:
    """Adaptive gate: avoid injecting unrelated Brain notes into simple greetings or math."""
    text = (query or "").strip().lower()
    if not text or len(text) < 4:
        return False
    if any(re.match(pat, text) for pat in _TRIVIAL_CHAT_PATTERNS):
        return False
    return any(re.search(pat, text) for pat in _RECALL_TRIGGER_PATTERNS)


def detect_decision_conflicts(
    title: str,
    content: str,
    category: str = "decision",
) -> list[dict[str, Any]]:
    """Compare candidate memory/decision against existing Brain notes for contradicting choices."""
    if not obsidian_vault_service.is_available():
        return []
    obsidian_vault_service.refresh_index()
    combined = f"{title} {content}".lower()
    candidate_choices: dict[str, set[str]] = {}
    for topic, options in _DECISION_TOPICS.items():
        found = {opt for opt in options if opt in combined}
        if found:
            candidate_choices[topic] = found
    if not candidate_choices:
        return []

    conflicts: list[dict[str, Any]] = []
    search_hits = obsidian_vault_service.search_notes(title or content[:60], limit=6)
    seen_paths: set[str] = set()
    for note, _score in search_hits:
        if note.is_readonly or note.relative_path in seen_paths:
            continue
        seen_paths.add(note.relative_path)
        note_text = f"{note.title} {note.content}".lower()
        for topic, new_opts in candidate_choices.items():
            old_opts = {opt for opt in _DECISION_TOPICS[topic] if opt in note_text}
            if old_opts and not (old_opts & new_opts):
                conflicts.append(
                    {
                        "topic": topic,
                        "existing_note": note.relative_path,
                        "existing_values": sorted(old_opts),
                        "new_values": sorted(new_opts),
                    }
                )
    return conflicts


def save_structured_memory(
    db: Session,
    *,
    title: str,
    content: str,
    category: str = "user_preference",
    project: str = "",
    tags: Optional[list[str]] = None,
    links: Optional[list[str]] = None,
    source: str = "user_explicit",
    confidence: str = "verified",
) -> dict[str, Any]:
    """Save a durable structured memory to Obsidian Brain + SQLite with conflict & duplicate checks."""
    clean_content = (content or "").strip()
    if not clean_content:
        return {"saved": False, "error": "Memory content cannot be empty."}
    clean_title = (title or clean_content[:48]).strip()
    cat_key = (category or "user_preference").strip().lower()
    folder = CATEGORY_TO_FOLDER.get(cat_key, "03 - Memory")
    canonical_cat = cat_key if cat_key in CATEGORY_TO_FOLDER else "user_preference"

    conflicts = detect_decision_conflicts(clean_title, clean_content, canonical_cat)

    # Deduplicate tags and compose wikilinks
    tag_set = sorted({t.strip().lstrip("#").lower() for t in (tags or []) if t and t.strip()} | {canonical_cat})
    if project:
        tag_set = sorted(set(tag_set) | {re.sub(r"[^a-z0-9\-_]", "-", project.lower()).strip("-")})
    link_names = [lk.strip().strip("[]") for lk in (links or []) if lk and lk.strip()]
    if project and project not in link_names:
        link_names.append(project)
    wikilink_line = ("Related: " + " ".join(f"[[{lk}]]" for lk in link_names)) if link_names else ""
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    body_lines = [
        f"- **Category:** `{canonical_cat}`",
        f"- **Project:** {project or 'general'}",
        f"- **Source:** `{source}` | **Confidence:** `{confidence}`",
        f"- **Recorded:** {now_iso}",
        "",
        clean_content,
    ]
    if wikilink_line:
        body_lines.extend(["", wikilink_line])
    if conflicts:
        conflict_lines = [
            f"> [!WARNING] Possible conflict with [[{Path(c['existing_note']).stem}]] on `{c['topic']}`: "
            f"existing={c['existing_values']} vs new={c['new_values']}"
            for c in conflicts[:3]
        ]
        body_lines.extend(["", *conflict_lines])
    formatted_body = "\n".join(body_lines)

    vault_result = None
    duplicate_appended = False
    if obsidian_vault_service.is_available() and settings.OBSIDIAN_WRITE_ENABLED:
        obsidian_vault_service.refresh_index()
        existing = obsidian_vault_service.search_notes(clean_title, limit=3)
        exact_match = next((n for n, _s in existing if n.title.lower() == clean_title.lower() and not n.is_readonly), None)
        if exact_match:
            if clean_content.lower() in exact_match.content.lower():
                vault_result = {"relative_path": exact_match.relative_path, "path": exact_match.path, "deduplicated": True}
            else:
                vault_result = obsidian_vault_service.append_note(
                    exact_match.relative_path,
                    f"\n### Update ({now_iso})\n{formatted_body}\n",
                )
                duplicate_appended = True
        else:
            vault_result = obsidian_vault_service.create_note(
                title=clean_title,
                content=formatted_body,
                folder=folder,
                tags=tag_set,
                summary=clean_content[:180],
            )

    # Also persist concise searchable record in SQLite operational memory (deduplicated)
    existing_sql = memory_service.search(db, clean_content[:80], limit=3)
    if existing_sql and any(clean_content.lower() == m.content.lower() for m in existing_sql):
        sql_mem = next(m for m in existing_sql if clean_content.lower() == m.content.lower())
    else:
        sql_mem = memory_service.remember(db, content=clean_content, tags=",".join(tag_set))

    return {
        "saved": True,
        "sqlite_id": sql_mem.id,
        "title": clean_title,
        "category": canonical_cat,
        "folder": folder,
        "vault_note": vault_result.get("relative_path") if isinstance(vault_result, dict) else None,
        "deduplicated": bool(isinstance(vault_result, dict) and vault_result.get("deduplicated")),
        "appended": duplicate_appended,
        "conflicts": conflicts,
    }


def update_project_checkpoint(
    project: str,
    summary: str,
    *,
    completed: Optional[list[str]] = None,
    remaining: Optional[list[str]] = None,
    decisions: Optional[list[str]] = None,
    constraints: Optional[list[str]] = None,
) -> dict[str, Any]:
    """Maintain a project's living checkpoint note while preserving prior decision history."""
    if not obsidian_vault_service.is_available():
        return {"success": False, "error": "Obsidian vault is not available."}
    proj_name = (project or "").strip()
    if not proj_name:
        return {"success": False, "error": "project name is required."}

    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    section_lines = [f"### Checkpoint — {now_iso}", summary.strip()]
    if completed:
        section_lines.append("\n**Completed:**\n" + "\n".join(f"- [x] {item}" for item in completed))
    if remaining:
        section_lines.append("\n**Remaining:**\n" + "\n".join(f"- [ ] {item}" for item in remaining))
    if decisions:
        section_lines.append("\n**Decisions (appended history):**\n" + "\n".join(f"- {d}" for d in decisions))
    if constraints:
        section_lines.append("\n**Constraints:**\n" + "\n".join(f"- {c}" for c in constraints))
    block = "\n".join(section_lines) + "\n"

    obsidian_vault_service.refresh_index()
    title = f"{proj_name} Checkpoint"
    existing = obsidian_vault_service.get_note(f"08 - Tasks & Bugs/{title}.md") or obsidian_vault_service.get_note(title)
    if existing and not existing.is_readonly:
        res = obsidian_vault_service.append_note(existing.relative_path, "\n" + block)
    else:
        res = obsidian_vault_service.create_note(
            title=title,
            content=f"Project: [[{proj_name}]]\n\n{block}",
            folder="08 - Tasks & Bugs",
            tags=["task_checkpoint", re.sub(r"[^a-z0-9\-_]", "-", proj_name.lower()).strip("-")],
            summary=summary[:180],
        )
    return {"success": True, "project": proj_name, "relative_path": res.get("relative_path"), "updated_at": now_iso}


def build_brain_context(
    db: Session,
    query: str,
    *,
    max_chars: int = 2400,
    force: bool = False,
) -> str:
    """Return a concise, grounded, deduplicated Brain context block ONLY when query warrants it."""
    if not force and not should_recall_brain(query):
        return ""
    parts: list[str] = []
    seen_snippets: set[str] = set()

    if obsidian_vault_service.is_available():
        obsidian_vault_service.refresh_index()
        hits = obsidian_vault_service.search_notes(query, limit=4)
        for note, score in hits:
            if score <= 0:
                continue
            snippet = str(note.summary or note.content or "").strip()
            compact = re.sub(r"\s+", " ", snippet)[:380]
            sig = compact.lower()[:120]
            if not compact or sig in seen_snippets:
                continue
            seen_snippets.add(sig)
            parts.append(f"- [[{note.title}]] (`{note.relative_path}`): {compact}")

    sql_hits = memory_service.get_relevant(db, query, limit=4)
    for m in sql_hits:
        compact = re.sub(r"\s+", " ", str(m.content or "")).strip()[:280]
        sig = compact.lower()[:120]
        if not compact or sig in seen_snippets:
            continue
        seen_snippets.add(sig)
        parts.append(f"- [SQLite #{m.id}, tags=`{getattr(m, 'tags', '')}`]: {compact}")

    if not parts:
        return ""
    block = "[Recalled Clanker Brain context — ground answers strictly on these records; do not invent missing facts]\n" + "\n".join(parts)
    if len(block) > max_chars:
        block = block[: max_chars - 1] + "…"
    return block


def run_brain_maintenance(stale_days: int = 14) -> dict[str, Any]:
    """Read-only maintenance audit of the Obsidian Brain vault."""
    if not obsidian_vault_service.is_available():
        return {"available": False, "error": "Obsidian vault not configured or unreachable."}
    obsidian_vault_service.refresh_index()

    notes = list(obsidian_vault_service._notes_by_path.values())
    all_titles = {n.title.lower() for n in notes}
    all_stems = {str(Path(n.relative_path).with_suffix("")).lower().replace("\\", "/") for n in notes}

    folder_counts: dict[str, int] = defaultdict(int)
    title_to_paths: dict[str, list[str]] = defaultdict(list)
    broken_links: list[dict[str, str]] = []
    stale_checkpoints: list[dict[str, Any]] = []
    now_ts = datetime.now(timezone.utc).timestamp()

    for n in notes:
        folder_counts[n.category] += 1
        title_to_paths[n.title.lower()].append(n.relative_path)
        for lk in n.wikilinks:
            lk_low = lk.lower().replace("\\", "/")
            lk_name = Path(lk_low).name
            if lk_name not in all_titles and lk_low not in all_stems:
                broken_links.append({"note": n.relative_path, "broken_link": lk})
        if "checkpoint" in n.title.lower() or n.category == "08 - Tasks & Bugs":
            age_days = (now_ts - n.mtime) / 86400.0
            if age_days > stale_days:
                stale_checkpoints.append({"note": n.relative_path, "age_days": round(age_days, 1)})

    duplicates = [{"title": t, "paths": ps} for t, ps in title_to_paths.items() if len(ps) > 1]
    return {
        "available": True,
        "vault_path": str(obsidian_vault_service.get_vault_path()),
        "total_notes": len(notes),
        "folders": dict(sorted(folder_counts.items())),
        "duplicate_titles": duplicates,
        "broken_wikilinks_count": len(broken_links),
        "broken_wikilinks_sample": broken_links[:25],
        "stale_checkpoints": stale_checkpoints,
    }
