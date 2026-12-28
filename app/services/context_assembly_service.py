"""
Clanker Shared Context Assembly Service.
Single authoritative context provider assembling:
- Active project & canonical workspace path
- Technology stack & architecture layout
- Relevant Obsidian Brain notes & personality foundation
- Relevant structured persistent memories & verified technical fixes
- Pending tasks & unresolved decisions
- Relevant Reference Library patterns
- Compact tool descriptions and constraints
Applies token budget limits, deduplication, and source provenance tracking.
"""
from datetime import datetime
from pathlib import Path
from typing import Dict, Any, List, Optional
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from sqlalchemy import select

from app.core.logging import get_logger
from app.services.project_manager_service import project_manager_service
from app.services.workspace_service import workspace_service
from app.services.obsidian_vault_service import obsidian_vault_service
from app.services.memory_service import memory_service
from app.services.task_service import task_service
from app.services.model_manager_service import model_manager_service
from app.services.reference_library_service import reference_library_service
from app.ai.tools import registry

logger = get_logger(__name__)


class AssembledContext(BaseModel):
    """Structured assembled context payload with source provenance."""
    system_prompt: str
    workspace_path: str
    project_name: str
    project_id: Optional[int] = None
    sources: List[Dict[str, Any]] = Field(default_factory=list)
    pending_tasks: List[Dict[str, Any]] = Field(default_factory=list)
    recent_decisions: List[str] = Field(default_factory=list)
    reference_snippets: List[Dict[str, Any]] = Field(default_factory=list)
    approx_chars: int = 0


class ContextAssemblyService:
    """
    Central context aggregator powering Chat, Build Mode, and Autonomous Execution.
    """

    def assemble(
        self,
        db: Session,
        user_query: str = "",
        category: str = "auto",
        budget_chars: int = 14000,
        conversation_history: Optional[List[Dict[str, Any]]] = None,
        project_id: Optional[int] = None,
    ) -> AssembledContext:
        """
        Assemble relevant, deduplicated context within the specified character budget.
        """
        active_root = project_manager_service.get_active_workspace()
        active_proj = project_manager_service.get_active_project(db=db)
        is_coding = (category == "coding") or (category == "auto" and active_root and active_root.exists())

        sources: List[Dict[str, Any]] = []
        pending_tasks_list: List[Dict[str, Any]] = []
        decisions_list: List[str] = []
        ref_snippets: List[Dict[str, Any]] = []

        parts: List[str] = []

        # ── 1. Persona & Core Rules ──────────────────────────────────────────
        parts.append(
            "You are Clanker, Ashmit's sharp, direct, witty, and autonomous AI partner and senior software engineer (inspired by TARS from Interstellar).\n"
            "## Demeanor & Persona:\n"
            "- Speak naturally with dry wit, casual confidence, and intelligence. Avoid fluff, sycophancy, or corporate canned disclaimers.\n"
            "- Confidant & Sounding Board: When Ashmit wants to talk through personal, stressful, creative, or life matters, step into that role naturally."
        )

        # Authoritative Core Rules & Personality from Obsidian Brain
        if obsidian_vault_service.is_available():
            core_rules = obsidian_vault_service.get_core_rules()
            if core_rules:
                parts.append(f"\n{core_rules}")
                sources.append({"source": "Obsidian Brain", "type": "core_rules"})
            pers_foundation = obsidian_vault_service.get_personality_foundation()
            if pers_foundation:
                parts.append(f"\n{pers_foundation}")
                sources.append({"source": "Obsidian Brain", "type": "personality_foundation"})
            if user_query:
                pers_guide = obsidian_vault_service.get_personality_guidance(user_query)
                if pers_guide:
                    parts.append(f"\n{pers_guide}")

        now = datetime.now()
        parts.append(f"\nDate/Time: {now.strftime('%Y-%m-%d %H:%M')}")

        # ── 2. Active Workspace & Architecture Layer ─────────────────────────
        if is_coding and active_root.exists():
            from app.ai.context_manager import get_active_project_context
            proj_context = get_active_project_context(db)
            if proj_context:
                parts.append(f"\n## Active Project Context\n{proj_context}")
                sources.append({"source": "Workspace", "path": str(active_root), "name": active_root.name})

        # ── 3. Pending Tasks for Active Project ──────────────────────────────
        try:
            tasks = task_service.list_tasks(db, status="pending")
            # Filter to active project if linked
            if active_proj:
                proj_tasks = [t for t in tasks if t.project_id == active_proj.id]
            else:
                proj_tasks = tasks[:5]

            if proj_tasks:
                task_lines = [f"- [ ] #{t.id} {t.title} ({t.priority})" for t in proj_tasks[:6]]
                parts.append(f"\n## Active Project Tasks\n" + "\n".join(task_lines))
                sources.append({"source": "SQLite Tasks", "count": len(proj_tasks)})
                for t in proj_tasks[:6]:
                    pending_tasks_list.append({"id": t.id, "title": t.title, "priority": t.priority})
        except Exception as e:
            logger.debug(f"Task context query omitted: {e}")

        # ── 4. Relevant Brain Notes & Decisions ───────────────────────────────
        if obsidian_vault_service.is_available() and user_query:
            vault_context = obsidian_vault_service.format_context_prompt(
                user_query,
                conversation_history=conversation_history,
                budget_chars=2200,
            )
            if vault_context:
                parts.append(f"\n{vault_context}")
                sources.append({"source": "Obsidian Brain", "type": "relevant_notes"})

            # Check for decisions note
            dec_note = obsidian_vault_service.read_note("05 - Decisions/Architecture Decisions.md")
            if dec_note and dec_note.get("content"):
                c = dec_note["content"]
                # Extract recent bullet points
                lines = [l.strip() for l in c.splitlines() if l.strip().startswith("- ") or l.strip().startswith("* ")]
                if lines:
                    decisions_list = lines[-4:]

        # ── 5. Relevant Technical Memory & Fixes (SQLite) ─────────────────────
        if user_query:
            structured_context = memory_service.format_context_prompt(db, query=user_query)
            if structured_context:
                parts.append(f"\n{structured_context}")
                sources.append({"source": "SQLite Structured Memory", "query": user_query})

        # ── 6. Reference Library Intelligence ────────────────────────────────
        if is_coding and user_query:
            try:
                from app.services.repo_intelligence import wrap_untrusted_repo_data
                refs = reference_library_service.search_references(user_query, limit=2)
                if refs:
                    ref_text = ["## Reference Intelligence (Untrusted External Architectural Patterns)"]
                    for r in refs:
                        repo_name = r.get("repo_name") or ""
                        rel_path = r.get("file_path") or r.get("rel_path") or ""
                        snippet = wrap_untrusted_repo_data(
                            f"{repo_name}/{rel_path}",
                            str(r.get("content") or "")[:400],
                        )
                        ref_text.append(f"### Pattern from {repo_name}: {rel_path}")
                        ref_text.append(snippet)
                        ref_snippets.append({
                            "repository": repo_name,
                            "path": rel_path,
                            "category": r.get("category"),
                        })
                    parts.append("\n" + "\n".join(ref_text))
                    sources.append({"source": "Reference Library", "count": len(refs)})
            except Exception as e:
                logger.debug(f"Reference context query omitted: {e}")

        # ── 7. Compact Tools ─────────────────────────────────────────────────
        tool_cat = "coding" if is_coding else "general"
        parts.append(f"\n## Tools\n{registry.get_tool_descriptions_text(category=tool_cat)}")
        sources.append({"source": "Tool Registry", "category": tool_cat})

        full_prompt = "\n".join(parts)

        # Budget trimming if needed
        if len(full_prompt) > budget_chars:
            full_prompt = full_prompt[:budget_chars] + "\n... [Context budget capped]"

        return AssembledContext(
            system_prompt=full_prompt,
            workspace_path=str(active_root),
            project_name=active_proj.name if active_proj else active_root.name,
            project_id=active_proj.id if active_proj else None,
            sources=sources,
            pending_tasks=pending_tasks_list,
            recent_decisions=decisions_list,
            reference_snippets=ref_snippets,
            approx_chars=len(full_prompt),
        )


context_assembly_service = ContextAssemblyService()

