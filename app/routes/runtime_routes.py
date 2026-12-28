"""
Clanker V2 Agent Runtime Gateway Routes (`/api/runtime`).

Exposes isolated DeepSeek Harness lifecycle, capability-aware model selection,
SSE session streaming, cancellation, and explicit human-approval resolution.
"""
from __future__ import annotations

from datetime import datetime, timedelta
import json
import uuid
from pathlib import Path
from typing import Any, Literal, Optional

from fastapi import APIRouter, Header, HTTPException
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field

from app.core.config import settings
from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.runtime.base import ApprovalOutcome
from app.runtime.dsh_adapter import dsh_runtime_adapter
from app.runtime.execution_policy import classify_task, probe_deployment_capabilities
from app.runtime.router import TaskRole, model_router
from app.runtime.safe_tools import get_system_snapshot
from app.services.image_gen_service import GENERATED_DIR, image_gen_service
from app.services.ollama_proxy_service import ollama_proxy_service
from app.services.ollama_service import ollama_service

logger = get_logger(__name__)

router = APIRouter(prefix="/api/runtime", tags=["runtime"])
media_router = APIRouter(prefix="/api/media", tags=["media"])


class RuntimeChatRequest(BaseModel):
    prompt: str = Field(..., min_length=1)
    model: Optional[str] = None
    task_role: TaskRole = "general"
    cwd: Optional[str] = None
    permission_mode: Literal["read-only", "workspace-write", "danger-full-access"] = "workspace-write"
    time_zone: Optional[str] = None


class RuntimeModelSelectRequest(BaseModel):
    model: str = Field(..., min_length=1)
    role: Literal["general", "coder"] = "general"


class ApprovalActionRequest(BaseModel):
    outcome: ApprovalOutcome


class TaskClassifyRequest(BaseModel):
    prompt: str = Field(..., min_length=1)
    has_active_workspace: bool = False
    has_attached_docs: bool = False


class McpToolCallRequest(BaseModel):
    tool: str = Field(..., min_length=1)
    arguments: dict[str, Any] = Field(default_factory=dict)
    conversation_id: Optional[int] = None


def _execute_mcp_tool(tool_name: str, args: dict[str, Any], conversation_id: Optional[int] = None) -> tuple[bool, dict[str, Any]]:
    """Execute one Clanker capability tool for DeepSeek Harness MCP against live services."""
    from app.services.memory_service import memory_service
    from app.services.obsidian_vault_service import obsidian_vault_service
    from app.services.reminder_service import reminder_service
    from app.services.web_search_service import web_search_service

    logger.info(f"[MCP] Executing tool='{tool_name}' keys={sorted(args.keys())}")
    db = SessionLocal()
    try:
        if tool_name == "remember_fact":
            from app.runtime.brain_intelligence import save_structured_memory

            content = str(args.get("content") or "").strip()
            if not content:
                return False, {"error": "content is required"}
            title = str(args.get("title") or content[:48]).strip()
            category = str(args.get("category") or "user_preference").strip().lower()
            tags = args.get("tags") if isinstance(args.get("tags"), list) else None
            links = args.get("links") if isinstance(args.get("links"), list) else None
            res = save_structured_memory(
                db,
                title=title,
                content=content,
                category=category,
                project=str(args.get("project") or ""),
                tags=[str(t) for t in tags] if tags else None,
                links=[str(lk) for lk in links] if links else None,
                source=str(args.get("source") or "user_explicit"),
            )
            return bool(res.get("saved")), res

        if tool_name == "update_project_checkpoint":
            from app.runtime.brain_intelligence import update_project_checkpoint

            res = update_project_checkpoint(
                project=str(args.get("project") or ""),
                summary=str(args.get("summary") or ""),
                completed=args.get("completed") if isinstance(args.get("completed"), list) else None,
                remaining=args.get("remaining") if isinstance(args.get("remaining"), list) else None,
                decisions=args.get("decisions") if isinstance(args.get("decisions"), list) else None,
                constraints=args.get("constraints") if isinstance(args.get("constraints"), list) else None,
            )
            return bool(res.get("success")), res

        if tool_name == "brain_maintenance":
            from app.runtime.brain_intelligence import run_brain_maintenance

            res = run_brain_maintenance()
            return bool(res.get("available")), res

        if tool_name == "forget_memory":
            title_or_path = str(args.get("title_or_path") or "").strip()
            q = str(args.get("query") or "").strip()
            deleted_vault = None
            deleted_sql = 0
            if title_or_path and obsidian_vault_service.is_available():
                try:
                    deleted_vault = obsidian_vault_service.delete_note(title_or_path)
                except FileNotFoundError:
                    deleted_vault = {"deleted": False, "error": f"Note '{title_or_path}' not found"}
            if q or title_or_path:
                term = q or title_or_path
                for m in memory_service.search(db, term, limit=10):
                    if memory_service.delete(db, m.id):
                        deleted_sql += 1
            return True, {"vault": deleted_vault, "sqlite_deleted": deleted_sql}

        if tool_name == "recall_memory":
            query = str(args.get("query") or "").strip()
            if not query:
                return False, {"error": "query is required"}
            vault_hits = []
            if obsidian_vault_service.is_available():
                try:
                    vault_hits = obsidian_vault_service.search_notes(query, limit=4)
                except Exception as exc:
                    logger.warning(f"[MCP] Vault recall warning: {exc}")
            sql_hits = memory_service.get_relevant(db, query, limit=5)
            structured = memory_service.format_context_prompt(db, query=query)
            return True, {
                "query": query,
                "vault_notes": [
                    {
                        "title": note.title,
                        "path": note.relative_path,
                        "score": round(float(score), 2),
                        "snippet": str(note.summary or note.content or "")[:400],
                    }
                    for note, score in vault_hits
                ],
                "sqlite_memories": [
                    {"id": m.id, "tags": getattr(m, "tags", ""), "content": m.content}
                    for m in sql_hits
                ],
                "structured_summary": structured or "",
            }

        if tool_name == "set_timer":
            label = str(args.get("label") or "Timer").strip()
            try:
                dur_sec = max(1, min(int(args.get("duration_seconds") or 60), 7 * 24 * 3600))
            except Exception:
                return False, {"error": "duration_seconds must be a positive integer"}
            target_dt = datetime.now() + timedelta(seconds=dur_sec)
            rem = reminder_service.create_reminder(
                db=db,
                title=label,
                category="specific",
                description=f"Timer ({dur_sec}s) created via DeepSeek Harness",
                target_time=target_dt,
                spoken_phrase=f"Timer complete: {label}",
                action_type="speak",
            )
            return True, {
                "created": True,
                "timer_id": rem.id,
                "label": rem.title,
                "duration_seconds": dur_sec,
                "target_time": target_dt.isoformat(timespec="seconds"),
                "status": rem.status,
            }

        if tool_name == "list_timers":
            now = datetime.now()
            rows = reminder_service.list_reminders(db, category="specific", status="active")
            items = []
            for r in rows:
                rem_sec = int((r.target_time - now).total_seconds()) if r.target_time else None
                items.append(
                    {
                        "timer_id": r.id,
                        "label": r.title,
                        "target_time": r.target_time.isoformat(timespec="seconds") if r.target_time else None,
                        "remaining_seconds": rem_sec,
                        "status": r.status,
                    }
                )
            return True, {"count": len(items), "timers": items}

        if tool_name == "cancel_timer":
            tid = args.get("timer_id")
            label = str(args.get("label") or "").strip().lower()
            if tid is not None:
                ok = reminder_service.dismiss(db, int(tid))
                return ok, {"cancelled": ok, "timer_id": int(tid)}
            if label:
                rows = reminder_service.list_reminders(db, category="specific", status="active")
                for r in rows:
                    if label in r.title.lower():
                        reminder_service.dismiss(db, r.id)
                        return True, {"cancelled": True, "timer_id": r.id, "label": r.title}
                return False, {"cancelled": False, "error": f"No active timer matching '{label}'"}
            return False, {"error": "Provide timer_id or label"}

        if tool_name == "web_search":
            query = str(args.get("query") or "").strip()
            max_res = int(args.get("max_results") or 5)
            res = web_search_service.search(query, max_results=max_res)
            return (not bool(res.get("error"))), res

        if tool_name == "read_webpage":
            url = str(args.get("url") or "").strip()
            max_chars = int(args.get("max_chars") or 3500)
            res = web_search_service.fetch_page(url, max_chars=max_chars)
            return (not bool(res.get("error"))), res

        if tool_name == "generate_image":
            prompt = str(args.get("prompt") or "").strip()
            size = str(args.get("size") or "").strip()
            neg = str(args.get("negative_prompt") or "").strip() or None
            steps_arg = args.get("steps")
            seed_arg = args.get("seed")
            req_id_arg = str(args.get("request_id") or "").strip() or None
            conv_id_arg = args.get("conversation_id") if args.get("conversation_id") is not None else conversation_id
            try:
                conv_id_int = int(conv_id_arg) if conv_id_arg is not None else None
            except (TypeError, ValueError):
                conv_id_int = conversation_id

            resolved_rid, resolved_cid, ctx = image_gen_service.resolve_request_context(
                request_id=req_id_arg,
                conversation_id=conv_id_int,
                prompt=prompt,
            )

            expected_subject = ""
            expected_user_prompt = ""
            if ctx:
                expected_subject = str(ctx.get("expected_subject") or "").strip()
                expected_user_prompt = str(ctx.get("user_prompt") or "").strip()
                exp_prompt = str(ctx.get("expected_prompt") or "").strip()
                exp_neg = str(ctx.get("expected_negative") or "").strip()
                exp_size = str(ctx.get("expected_size") or "").strip()
                exp_steps = ctx.get("expected_steps")

                # Prevent LLM tool calls from silently substituting a different subject on planned requests
                if expected_subject and exp_prompt:
                    subj_words = [w for w in expected_subject.lower().replace(",", " ").split() if len(w) >= 3 and w not in {"the", "and", "with", "for", "simple", "image", "picture"}]
                    p_low = prompt.lower()
                    if subj_words and not any(w in p_low for w in subj_words):
                        logger.warning(
                            f"[MCP:generate_image] Subject drift blocked (conv={resolved_cid}, req={resolved_rid}): "
                            f"expected={expected_subject!r}, llm_prompt={prompt!r} -> restoring planned prompt."
                        )
                        prompt = exp_prompt

                # Preserve planned negative prompt when LLM omits it
                if not neg and exp_neg:
                    neg = exp_neg
                # Preserve planned safe dimensions unless explicitly empty
                if exp_size and (not size or size in ("1024x768", "768x1024", "1024x1024")):
                    if size and size != exp_size:
                        logger.info(
                            f"[MCP:generate_image] Restoring safe size {exp_size} (LLM requested {size}) for conv={resolved_cid}"
                        )
                    size = exp_size
                if exp_steps is not None and (steps_arg is None or (isinstance(steps_arg, int) and steps_arg > 35)):
                    steps_arg = exp_steps

            if not size:
                size = "512x512"

            kwargs: dict[str, Any] = {
                "size": size,
                "conversation_id": resolved_cid if resolved_cid is not None else conv_id_int,
                "request_id": resolved_rid or req_id_arg,
                "subject": expected_subject,
                "user_prompt": expected_user_prompt,
            }
            if neg is not None:
                kwargs["negative_prompt"] = neg
            if steps_arg is not None:
                try:
                    kwargs["steps"] = int(steps_arg)
                except (TypeError, ValueError):
                    return False, {"error": "steps must be an integer between 1 and 60."}
            if seed_arg is not None:
                try:
                    kwargs["seed"] = int(seed_arg)
                except (TypeError, ValueError):
                    return False, {"error": "seed must be an integer."}

            logger.info(
                f"[MCP:generate_image] conv={kwargs['conversation_id']} req={kwargs['request_id']} "
                f"size={size} steps={kwargs.get('steps')} prompt={prompt!r} negative={kwargs.get('negative_prompt')!r}"
            )
            res = image_gen_service.generate(prompt, **kwargs)
            return bool(res.get("success")), res

        # ── Repo Capture & Intelligence MCP tools ───────────────────────────
        if tool_name in (
            "capture_repository",
            "list_captured_repositories",
            "inspect_repository",
            "search_repository",
            "get_repository_file",
            "refresh_repository",
            "remove_repository",
        ):
            from app.services.reference_library_service import reference_library_service
            from app.services.repo_intelligence import wrap_untrusted_repo_data

            if tool_name == "capture_repository":
                url = str(args.get("url") or "").strip()
                if not url:
                    return False, {"error": "url is required"}
                res = reference_library_service.add_repository_by_url(
                    url=url,
                    custom_name=args.get("display_name") or None,
                    category=args.get("category") or None,
                    branch=args.get("branch") or None,
                    description=args.get("description") or None,
                    confirm_overwrite=bool(args.get("confirm_overwrite", False)),
                    async_index=False,
                )
                return True, res

            if tool_name == "list_captured_repositories":
                repos = reference_library_service.list_repositories(
                    search=args.get("search") or None,
                    language=args.get("language") or None,
                    category=args.get("category") or None,
                )
                compact = [
                    {
                        "id": r["id"],
                        "name": r["name"],
                        "display_name": r.get("display_name") or r["name"],
                        "url": r.get("url"),
                        "branch": r.get("branch"),
                        "commit_hash": (r.get("commit_hash") or "")[:12],
                        "capture_date": r.get("import_date") or r.get("indexed_at"),
                        "description": r.get("description"),
                        "language": r.get("language"),
                        "frameworks": r.get("frameworks") or [r.get("framework")],
                        "license": r.get("license_spdx"),
                        "index_status": r.get("index_status", "ready"),
                        "indexed_chunks": r.get("indexed_files_count", 0),
                    }
                    for r in repos
                ]
                return True, {"count": len(compact), "repositories": compact}

            if tool_name == "inspect_repository":
                repo_key = str(args.get("repo") or "").strip()
                if not repo_key:
                    return False, {"error": "repo is required"}
                repo = reference_library_service.get_repository(repo_key)
                if not repo:
                    return False, {"error": f"Captured repository '{repo_key}' not found."}
                analysis = repo.get("analysis") or {}
                compact_analysis = {
                    "description": analysis.get("description") or repo.get("description") or "",
                    "primary_language": analysis.get("primary_language") or repo.get("language"),
                    "languages": (analysis.get("languages") or [])[:6],
                    "frameworks": (analysis.get("frameworks") or [])[:8],
                    "license": analysis.get("license") or repo.get("license_spdx"),
                    "total_files": analysis.get("total_files"),
                    "total_lines": analysis.get("total_lines"),
                    "entry_points": (analysis.get("entry_points") or [])[:10],
                    "design_patterns": (analysis.get("design_patterns") or [])[:8],
                    "dependencies": (analysis.get("dependencies") or [])[:20],
                    "apis_and_routes": (analysis.get("apis_and_routes") or [])[:12],
                    "database_artifacts": (analysis.get("database_artifacts") or [])[:8],
                    "config_env_vars": (analysis.get("config_env_vars") or [])[:12],
                    "build_instructions": (analysis.get("build_instructions") or [])[:5],
                    "reusable_components": (analysis.get("reusable_components") or [])[:10],
                    "top_files": [f["file_path"] for f in (repo.get("files") or [])[:35]],
                }
                analysis_text = wrap_untrusted_repo_data(
                    f"{repo['name']}:intelligence",
                    json.dumps(compact_analysis, ensure_ascii=True),
                )
                return True, {
                    "id": repo["id"],
                    "name": repo["name"],
                    "display_name": repo.get("display_name") or repo["name"],
                    "url": repo.get("url"),
                    "branch": repo.get("branch"),
                    "commit_hash": (repo.get("commit_hash") or "")[:12],
                    "index_status": repo.get("index_status"),
                    "file_count": len(repo.get("files") or []),
                    "untrusted_analysis": analysis_text,
                }

            if tool_name == "search_repository":
                query = str(args.get("query") or "").strip()
                if not query:
                    return False, {"error": "query is required"}
                eff_limit = max(1, min(8, int(args.get("limit") or 3)))
                hits = reference_library_service.search_references(
                    query=query,
                    repo=args.get("repo") or None,
                    language=args.get("language") or None,
                    framework=args.get("framework") or None,
                    search_mode=str(args.get("search_mode") or "hybrid"),
                    limit=eff_limit,
                )
                fenced = [
                    {
                        "repo": h.get("repo_name"),
                        "file_path": h.get("file_path"),
                        "lines": f"{h.get('line_start', 1)}-{h.get('line_end', 1)}",
                        "match_type": h.get("match_type"),
                        "score": h.get("score"),
                        "symbols": str(h.get("symbols") or "")[:140],
                        "license": h.get("license_spdx"),
                        "snippet": wrap_untrusted_repo_data(
                            f"{h.get('repo_name')}/{h.get('file_path')}",
                            str(h.get("content") or "")[:1100],
                        ),
                    }
                    for h in hits
                ]
                return True, {"query": query, "count": len(fenced), "results": fenced}

            if tool_name == "get_repository_file":
                repo_key = str(args.get("repo") or "").strip()
                rel_path = str(args.get("rel_path") or "").strip()
                max_lines = max(1, min(400, int(args.get("max_lines") or 160)))
                res = reference_library_service.read_reference_file(
                    repo_id=repo_key,
                    rel_path=rel_path,
                    max_lines=max_lines,
                    fence_untrusted=True,
                )
                return True, res

            if tool_name == "refresh_repository":
                repo_key = str(args.get("repo") or "").strip()
                if not repo_key:
                    return False, {"error": "repo is required"}
                res = reference_library_service.refresh_repository(repo_key, force_reindex=bool(args.get("force", False)))
                return True, res

            if tool_name == "remove_repository":
                repo_key = str(args.get("repo") or "").strip()
                if not repo_key:
                    return False, {"error": "repo is required"}
                if not bool(args.get("confirm", False)):
                    return False, {"error": "Explicit confirm=true is required before removing a captured repository."}
                res = reference_library_service.delete_repository(
                    repo_key,
                    delete_files=bool(args.get("delete_files", True)),
                    confirm=True,
                )
                return True, res

        return False, {"error": f"Unsupported MCP tool: {tool_name}"}
    except Exception as exc:
        logger.error(f"[MCP] Tool '{tool_name}' failed: {exc}")
        return False, {"error": str(exc)}
    finally:
        db.close()


@router.post("/mcp/call")
def call_mcp_tool(
    req: McpToolCallRequest,
    authorization: Optional[str] = Header(default=None),
):
    """Loopback-authenticated MCP tool execution endpoint used by `clanker_mcp_server.py`."""
    if not ollama_proxy_service.verify_auth(authorization):
        raise HTTPException(status_code=401, detail="Invalid or missing loopback MCP token.")
    ok, result = _execute_mcp_tool(req.tool, req.arguments, req.conversation_id)
    return {"ok": ok, "tool": req.tool, "result": result}


class ImageGenConfigRequest(BaseModel):
    provider: Optional[str] = None
    comfyui_url: Optional[str] = None
    comfyui_model: Optional[str] = None
    comfyui_workflow_path: Optional[str] = None
    comfyui_timeout: Optional[int] = None
    comfyui_steps: Optional[int] = None
    comfyui_unload_ollama: Optional[bool] = None


@router.get("/mobile/info")
def get_mobile_access_info():
    """Return dynamic LAN IPv4 mobile URL, firewall status, isolation check, and voice HTTPS note."""
    from app.services.mobile_service import get_mobile_info

    return get_mobile_info()


@router.get("/mobile/health")
def get_mobile_access_health():
    """End-to-end health check for mobile clients connecting through Clanker's single backend port."""
    from app.services.mobile_service import get_mobile_health

    return get_mobile_health()


@router.get("/mobile/qr")
def get_mobile_access_qr():
    """Serve a crisp scannable SVG QR code containing the dynamic LAN URL."""
    from fastapi.responses import Response
    from app.services.mobile_service import detect_lan_ipv4, render_qr_svg

    lan_url = f"http://{detect_lan_ipv4()}:{int(settings.APP_PORT)}"
    return Response(content=render_qr_svg(lan_url), media_type="image/svg+xml", headers={"Cache-Control": "no-store"})


@router.get("/gpu/status")
def get_gpu_resource_status(refresh: bool = False):
    """Return live GPU temp, utilization, VRAM, RAM, memory pressure, and FIFO queue state."""
    from app.services.gpu_resource_manager import gpu_resource_manager

    return gpu_resource_manager.get_status(force_refresh=refresh)


@router.post("/gpu/release")
def release_gpu_resources():
    """Gracefully unload cached Ollama and ComfyUI models from GPU VRAM."""
    from app.services.gpu_resource_manager import gpu_resource_manager

    return gpu_resource_manager.release_all()


@router.get("/brain/maintenance")
def get_brain_maintenance():
    """Return read-only Obsidian Brain health report (duplicates, broken wikilinks, stale checkpoints)."""
    from app.runtime.brain_intelligence import run_brain_maintenance

    return run_brain_maintenance()


@router.get("/image-gen/status")
def get_image_gen_status():
    """Return live image-generation backend status and non-secret configuration."""
    return image_gen_service.get_status()


@router.patch("/image-gen/config")
def update_image_gen_config(req: ImageGenConfigRequest):
    """Persist non-secret image-generation provider settings to `.env` and live config."""
    try:
        return image_gen_service.update_config(
            provider=req.provider,
            comfyui_url=req.comfyui_url,
            comfyui_model=req.comfyui_model,
            comfyui_workflow_path=req.comfyui_workflow_path,
            comfyui_timeout=req.comfyui_timeout,
            comfyui_steps=req.comfyui_steps,
            comfyui_unload_ollama=req.comfyui_unload_ollama,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/image-gen/gallery")
def list_generated_images(conversation_id: Optional[int] = None, limit: int = 40):
    """List persisted generated images stored under `data/generated_images/`."""
    return {"images": image_gen_service.list_generated_images(conversation_id=conversation_id, limit=limit)}


@router.get("/timers")
def list_active_timers():
    """Return active timed reminders with remaining seconds for lightweight UI HUD display."""
    _ok, result = _execute_mcp_tool("list_timers", {})
    return result


@router.post("/timers/{timer_id}/cancel")
def cancel_active_timer(timer_id: int):
    """Cancel an active timer by ID."""
    ok, result = _execute_mcp_tool("cancel_timer", {"timer_id": timer_id})
    if not ok:
        raise HTTPException(status_code=404, detail=result.get("error") or "Timer not found.")
    return result


@router.get("/capabilities/summary")
async def capabilities_summary():
    """Return honest live readiness status for every integrated Clanker V2 capability."""
    from app.services.obsidian_vault_service import obsidian_vault_service
    caps = await ollama_proxy_service.probe_model_capabilities(settings.OLLAMA_MODEL)
    img_status = image_gen_service.get_status()
    return {
        "harness_enabled": bool(settings.V2_RUNTIME_ENABLED),
        "harness_available": dsh_runtime_adapter.is_available(),
        "primary_model": settings.OLLAMA_MODEL,
        "model_capabilities": caps,
        "capabilities": {
            "image_understanding": {
                "ready": bool(caps.get("vision")) or bool(settings.DOC_VISION_MODEL),
                "provider": settings.OLLAMA_MODEL if caps.get("vision") else (settings.DOC_VISION_MODEL or "ocr-fallback"),
                "vision_native": bool(caps.get("vision")),
            },
            "image_generation": img_status,
            "timers": {"ready": True, "provider": "sqlite+apscheduler"},
            "memory": {
                "ready": True,
                "obsidian_available": obsidian_vault_service.is_available(),
                "vault_path": str(obsidian_vault_service.get_vault_path()) if obsidian_vault_service.is_available() else None,
            },
            "web_search": {"ready": True, "provider": "ddgs+bs4"},
            "diagrams": {"ready": True, "provider": "mermaid"},
        },
    }


@media_router.get("/generated/{filename}")
def serve_generated_image(filename: str):
    """Safely serve generated image assets stored in `data/generated_images/`."""
    base = GENERATED_DIR.resolve()
    target = (base / filename).resolve()
    if not target.is_relative_to(base) or not target.exists() or not target.is_file():
        raise HTTPException(status_code=404, detail="Generated image not found.")
    media_type = "image/svg+xml" if target.suffix.lower() == ".svg" else None
    return FileResponse(str(target), media_type=media_type)


@router.get("/health")
async def get_runtime_health():
    """Return combined status of the V2 Agent Runtime, Ollama, and active model."""
    rt_health = await dsh_runtime_adapter.health()
    ollama_health = await ollama_service.check_health()
    return {
        "v2_enabled": bool(getattr(settings, "V2_RUNTIME_ENABLED", False)),
        "runtime": rt_health.to_dict(),
        "ollama": ollama_health,
        "models_dir": getattr(settings, "OLLAMA_MODELS_DIR", "E:\\OllamaModels"),
        "default_model": settings.OLLAMA_MODEL,
        "coder_model": settings.OLLAMA_CODER_MODEL,
    }


@router.get("/models")
async def list_runtime_models():
    """Discover installed Ollama models enriched with verified tool/vision/thinking flags."""
    try:
        catalog = await ollama_proxy_service.list_openai_models()
        return {
            "models": catalog["data"],
            "default_model": settings.OLLAMA_MODEL,
            "coder_model": settings.OLLAMA_CODER_MODEL,
        }
    except Exception as exc:
        return {
            "models": [],
            "default_model": settings.OLLAMA_MODEL,
            "coder_model": settings.OLLAMA_CODER_MODEL,
            "error": str(exc),
        }


@router.post("/model")
async def select_runtime_model(req: RuntimeModelSelectRequest):
    """Select active general or coding model with capability inspection."""
    caps = await ollama_proxy_service.probe_model_capabilities(req.model)
    if req.role == "coder":
        settings.OLLAMA_CODER_MODEL = req.model
    else:
        settings.OLLAMA_MODEL = req.model
    return {
        "model": req.model,
        "role": req.role,
        "capabilities": caps,
        "tool_capable": bool(caps.get("tools")),
    }


@router.post("/route")
async def route_model_for_task(
    task_role: TaskRole = "general",
    requested_model: Optional[str] = None,
    require_tools: bool = False,
):
    """Preview capability-aware model selection for a given task role."""
    return await model_router.route(
        task_role=task_role,
        requested_model=requested_model,
        require_tools=require_tools,
    )


@router.post("/start")
async def start_runtime(cwd: Optional[str] = None, model: Optional[str] = None):
    """Explicitly warm up the persistent DeepSeek Harness runtime process."""
    ok = await dsh_runtime_adapter.start(cwd=cwd, model=model)
    health = await dsh_runtime_adapter.health()
    if not ok:
        raise HTTPException(status_code=503, detail=health.error or "Failed to start DeepSeek Harness.")
    return {"started": True, "runtime": health.to_dict()}


@router.post("/stop")
async def stop_runtime():
    """Gracefully stop the persistent DeepSeek Harness runtime process."""
    await dsh_runtime_adapter.stop()
    return {"stopped": True}


@router.get("/safe-tools/workspace-snapshot")
def safe_workspace_snapshot(workspace_path: Optional[str] = None):
    """Phase 1 READ-tier safe tool endpoint exposing redacted workspace snapshot."""
    return get_system_snapshot(workspace_path)


@router.get("/capabilities")
def get_execution_capabilities(workspace_path: Optional[str] = None):
    """Inspect real deployment CLIs, non-secret auth presence, and workspace readiness."""
    from app.services.integration_manager import integration_manager
    deploy_caps = probe_deployment_capabilities(workspace_path)
    return {
        "deployment": deploy_caps,
        "active_coding_engine": integration_manager.get_active_engine(),
        "dsh_available": dsh_runtime_adapter.is_available(),
    }


@router.post("/classify")
def classify_user_task(req: TaskClassifyRequest):
    """Classify a prompt into ANSWER, PLAN, CREATE, MODIFY, EXECUTE, or RESEARCH."""
    return classify_task(
        req.prompt,
        has_active_ws=req.has_active_workspace,
        has_attached_docs=req.has_attached_docs,
    ).to_dict()


@router.get("/approvals")
def list_pending_approvals(session_id: Optional[str] = None):
    """List tool execution requests currently awaiting explicit user approval."""
    return [a.to_dict() for a in dsh_runtime_adapter.list_pending_approvals(session_id)]


@router.post("/approvals/{request_id}")
async def resolve_approval(request_id: str, req: ApprovalActionRequest):
    """Resolve a pending approval request (`allowed-once`, `rejected`, or `cancelled`)."""
    ok = await dsh_runtime_adapter.resolve_approval(request_id, req.outcome)
    if not ok:
        raise HTTPException(status_code=404, detail="Pending approval not found or already resolved.")
    return {"request_id": request_id, "outcome": req.outcome, "resolved": True}


@router.post("/sessions/{session_id}/cancel")
async def cancel_runtime_session(session_id: str):
    """Request cooperative cancellation for an active runtime session."""
    cancelled = await dsh_runtime_adapter.cancel_session(session_id)
    return {"session_id": session_id, "cancelled": cancelled}


@router.post("/sessions/{session_id}/chat")
async def stream_runtime_chat(session_id: str, req: RuntimeChatRequest):
    """Stream one conversational/agent turn through DeepSeek Harness via SSE."""
    resolved_session = (session_id or "").strip() or f"clanker-{uuid.uuid4().hex[:12]}"
    route_info = await model_router.route(
        task_role=req.task_role,
        requested_model=req.model,
        require_tools=False,
    )
    selected_model = route_info["model"]

    async def sse_generator():
        try:
            async for ev in dsh_runtime_adapter.run_stream(
                session_id=resolved_session,
                prompt=req.prompt,
                model=selected_model,
                cwd=req.cwd,
                permission_mode=req.permission_mode,
                time_zone=req.time_zone,
            ):
                yield f"data: {json.dumps(ev.to_sse_dict())}\n\n"
            yield "data: [DONE]\n\n"
        except Exception as exc:
            logger.error(f"Runtime SSE error ({resolved_session}): {exc}")
            yield f"data: {json.dumps({'type': 'error', 'text': str(exc)})}\n\n"
            yield "data: [DONE]\n\n"

    return StreamingResponse(
        sse_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )
