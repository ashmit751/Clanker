"""
Chat API routes — conversation management and streaming chat.
"""
import asyncio
from datetime import datetime
from typing import Optional, List
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session
from app.core.database import get_db
from app.models.conversation import Message
from app.services.conversation_service import conversation_service
from app.ai.chat_engine import chat_stream
from app.core.logging import get_logger

from app.services.agent_orchestrator import agent_orchestrator
from app.services.intent_discovery_service import intent_discovery_service
from app.services.unified_orchestrator import unified_orchestrator

logger = get_logger(__name__)

router = APIRouter(prefix="/api/chat", tags=["chat"])


class CreateConversationRequest(BaseModel):
    title: str = "New Conversation"


class RenameConversationRequest(BaseModel):
    title: str


class PinConversationRequest(BaseModel):
    is_pinned: Optional[bool] = None


class SendMessageRequest(BaseModel):
    message: str
    raw_user_message: Optional[str] = None
    model: Optional[str] = None
    deliberate: Optional[bool] = False
    checkpoint_id: Optional[str] = None
    mode: Optional[str] = "build"
    answers: Optional[dict] = None
    folder_path: Optional[str] = None
    document_ids: Optional[List[int]] = None
    use_v2_runtime: Optional[bool] = None


class RegenerateRequest(BaseModel):
    message_id: Optional[int] = None
    model: Optional[str] = None
    deliberate: Optional[bool] = False


class EditAndSendRequest(BaseModel):
    message_id: int
    message: str
    model: Optional[str] = None
    deliberate: Optional[bool] = False


class BranchConversationRequest(BaseModel):
    message_id: int
    title: Optional[str] = None


class SwitchMessageVersionRequest(BaseModel):
    version_index: int


class UndoToMessageRequest(BaseModel):
    message_id: int
    folder_path: Optional[str] = None
    restore_files: bool = True
    revert_files: Optional[bool] = None
    delete_target: bool = False


def _serialize_message(m: Message) -> dict:
    versions = conversation_service.get_message_versions(m)
    active_idx = int(getattr(m, "active_version", 0) or 0)
    if active_idx < 0 or active_idx >= len(versions):
        active_idx = len(versions) - 1
    return {
        "id": m.id,
        "role": m.role,
        "content": m.content,
        "checkpoint_id": getattr(m, "checkpoint_id", None),
        "versions": versions,
        "active_version": active_idx,
        "version_count": len(versions),
        "created_at": m.created_at.isoformat(),
    }


def _extract_previous_image_context(messages: list[Message]) -> tuple[str, dict]:
    """
    Find the most recent generated image in `messages` (strictly within the same conversation).
    Prefers full untruncated sidecar metadata JSON over legacy 80-char markdown alt text.
    """
    import re as _re
    from app.services.image_gen_service import image_gen_service

    for _m in reversed(messages or []):
        if _m.role == "assistant" and "/api/media/generated/" in (_m.content or ""):
            _mm = _re.search(r"!\[([^\]]*)\]\(/api/media/generated/([^\)\s]+)\)", _m.content or "")
            if not _mm:
                continue
            alt_text = (_mm.group(1) or "").strip()
            filename = (_mm.group(2) or "").strip()
            sidecar = image_gen_service.get_image_metadata(filename)
            if sidecar:
                return str(sidecar.get("prompt") or alt_text).strip(), sidecar
            return alt_text, {"filename": filename, "prompt": alt_text}
    return "", {}


def _dsh_session_key(conv) -> str:
    epoch = int(getattr(conv, "runtime_epoch", 0) or 0)
    uid = getattr(conv, "session_uid", None)
    base = f"conv-{conv.id}-{uid}" if uid else f"conv-{conv.id}"
    return base if epoch <= 0 else f"{base}-e{epoch}"


def _build_dsh_prompt_with_history(preceding_messages: list[Message], current_prompt: str, max_chars: int = 6000) -> str:
    """Seed a fresh DSH epoch/branch session with compact preceding history (bounded for 8k num_ctx)."""
    if not preceding_messages:
        return current_prompt
    lines: list[str] = []
    total = 0
    for m in reversed(preceding_messages[-12:]):
        role_label = "User" if m.role == "user" else "Assistant"
        snippet = (m.content or "").strip()
        if len(snippet) > 1200:
            snippet = snippet[:1200] + "…"
        entry = f"{role_label}: {snippet}"
        if total + len(entry) > max_chars:
            break
        lines.append(entry)
        total += len(entry)
    if not lines:
        return current_prompt
    lines.reverse()
    return (
        "[Prior conversation context — continue seamlessly from this history:]\n"
        + "\n\n".join(lines)
        + "\n\n[Current user message:]\n"
        + current_prompt
    )


@router.get("/diagnostics")
def get_chat_diagnostics():
    """Get live generation performance metrics and diagnostics."""
    from app.services.telemetry_service import telemetry_service
    return telemetry_service.get_diagnostics()


@router.get("/conversations")
def list_conversations(db: Session = Depends(get_db)):
    convs = conversation_service.list_conversations(db)
    return [
        {
            "id": c.id,
            "title": c.title,
            "is_pinned": bool(c.is_pinned),
            "parent_conversation_id": getattr(c, "parent_conversation_id", None),
            "branch_from_message_id": getattr(c, "branch_from_message_id", None),
            "branch_count": conversation_service.count_branches(db, c.id),
            "created_at": c.created_at.isoformat(),
            "updated_at": c.updated_at.isoformat(),
            "message_count": len(c.messages),
        }
        for c in convs
    ]


@router.post("/conversations")
def create_conversation(req: CreateConversationRequest, db: Session = Depends(get_db)):
    conv = conversation_service.create_conversation(db, req.title)
    return {
        "id": conv.id,
        "title": conv.title,
        "is_pinned": bool(conv.is_pinned),
        "parent_conversation_id": None,
        "branch_from_message_id": None,
        "branch_count": 0,
        "created_at": conv.created_at.isoformat(),
    }


@router.get("/conversations/{conversation_id}")
def get_conversation(conversation_id: int, db: Session = Depends(get_db)):
    conv = conversation_service.get_conversation(db, conversation_id)
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found")
    msgs = conversation_service.get_messages(db, conversation_id)
    return {
        "id": conv.id,
        "title": conv.title,
        "is_pinned": bool(conv.is_pinned),
        "parent_conversation_id": getattr(conv, "parent_conversation_id", None),
        "branch_from_message_id": getattr(conv, "branch_from_message_id", None),
        "branch_info": conversation_service.get_branch_info(db, conversation_id),
        "created_at": conv.created_at.isoformat(),
        "updated_at": conv.updated_at.isoformat(),
        "messages": [_serialize_message(m) for m in msgs],
    }


@router.patch("/conversations/{conversation_id}/rename")
def rename_conversation(
    conversation_id: int,
    req: RenameConversationRequest,
    db: Session = Depends(get_db),
):
    conv = conversation_service.rename_conversation(db, conversation_id, req.title)
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found")
    return {"id": conv.id, "title": conv.title}


@router.patch("/conversations/{conversation_id}/pin")
@router.post("/conversations/{conversation_id}/pin")
def pin_conversation(
    conversation_id: int,
    req: Optional[PinConversationRequest] = None,
    db: Session = Depends(get_db),
):
    pinned = req.is_pinned if req else None
    conv = conversation_service.toggle_pin(db, conversation_id, pinned)
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found")
    return {"id": conv.id, "is_pinned": bool(conv.is_pinned)}


@router.delete("/conversations/{conversation_id}")
def delete_conversation(conversation_id: int, db: Session = Depends(get_db)):
    success = conversation_service.delete_conversation(db, conversation_id)
    if not success:
        raise HTTPException(status_code=404, detail="Conversation not found")
    return {"deleted": True}


@router.delete("/conversations/{conversation_id}/messages")
def clear_conversation(conversation_id: int, db: Session = Depends(get_db)):
    conversation_service.clear_conversation(db, conversation_id)
    return {"cleared": True}


@router.post("/conversations/{conversation_id}/send")
async def send_message(
    conversation_id: int,
    req: SendMessageRequest,
    db: Session = Depends(get_db),
):
    """Stream a chat response using Server-Sent Events."""
    conv = conversation_service.get_conversation(db, conversation_id)
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found")

    if not req.message.strip():
        raise HTTPException(status_code=400, detail="Message cannot be empty")

    async def event_generator():
        import json
        from app.core.database import SessionLocal
        stream_db = SessionLocal()
        try:
            if req.folder_path:
                from app.services.workspace_service import workspace_service
                from app.services.workspace_manager import workspace_manager
                workspace_service.set_active_workspace(req.folder_path)
                workspace_manager.set_active_workspace(req.folder_path)

            prompt_clean = req.raw_user_message or req.message
            if "USER REQUEST:\n" in prompt_clean:
                prompt_clean = prompt_clean.split("USER REQUEST:\n", 1)[1].strip()

            from app.core.config import settings
            from app.services.workspace_service import workspace_service
            active_ws = req.folder_path or (
                str(workspace_service.get_active_workspace())
                if workspace_service.get_active_workspace()
                else None
            )
            use_v2 = bool(req.use_v2_runtime) if req.use_v2_runtime is not None else bool(
                getattr(settings, "V2_RUNTIME_ENABLED", False)
            )
            if use_v2:
                from app.runtime.dsh_adapter import dsh_runtime_adapter
                if not dsh_runtime_adapter.is_available():
                    yield f"data: {json.dumps({'type': 'stage', 'text': 'DeepSeek Harness unavailable — falling back to V1 runtime...'})}\n\n"
                else:
                    from app.runtime.router import model_router
                    route_info = await model_router.route(
                        task_role="general",
                        requested_model=req.model,
                        require_tools=False,
                    )
                    chosen_model = route_info["model"]
                    live_conv = conversation_service.get_conversation(stream_db, conversation_id)
                    existing_msgs = conversation_service.get_messages(stream_db, conversation_id)

                    # Check for attached images (multimodal vision) or documents (RAG excerpts)
                    attached_image_blocks: list[dict] = []
                    attached_doc_notes: list[str] = []
                    if req.document_ids:
                        import base64
                        from pathlib import Path as _P
                        from app.models.document import Document as _Doc
                        from app.services.document_retrieval_service import document_retrieval_service
                        img_exts = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"}
                        for doc_id in req.document_ids:
                            doc_obj = stream_db.get(_Doc, doc_id)
                            if not doc_obj:
                                continue
                            ext = (doc_obj.file_ext or "").lower()
                            orig_path = _P(doc_obj.stored_path or "")
                            if ext in img_exts and orig_path.exists():
                                try:
                                    from PIL import Image as _PILImage
                                    with _PILImage.open(orig_path) as _im:
                                        _im.verify()
                                    raw_bytes = orig_path.read_bytes()
                                    b64 = base64.b64encode(raw_bytes).decode("ascii")
                                    mime = doc_obj.mime_type or f"image/{ext.lstrip('.')}"
                                    attached_image_blocks.append({
                                        "type": "image_url",
                                        "image_url": {"url": f"data:{mime};base64,{b64}"},
                                    })
                                    attached_doc_notes.append(f"[Attached image: {doc_obj.filename}]")
                                except Exception as img_err:
                                    attached_doc_notes.append(f"[Image '{doc_obj.filename}' could not be read: {img_err}]")
                            else:
                                try:
                                    hits = document_retrieval_service.search_chunks(stream_db, prompt_clean, document_ids=[doc_id], top_k=4)
                                    if hits:
                                        excerpts = "\n".join(f"- [{doc_obj.filename} p.{h.get('page_number', '?')}]: {str(h.get('content', ''))[:400]}" for h in hits)
                                        attached_doc_notes.append(f"[Document context from {doc_obj.filename}]\n{excerpts}")
                                except Exception:
                                    pass

                    # If image(s) are attached, route through vision-capable local model via loopback Ollama proxy
                    from app.runtime.image_intelligence import classify_visual_request, render_structured_svg
                    from app.runtime.brain_intelligence import build_brain_context
                    import re as _re

                    # Extract full untruncated metadata of the most recent generated image in THIS thread only
                    previous_image_prompt, previous_image_meta = _extract_previous_image_context(existing_msgs or [])

                    pre_plan = classify_visual_request(
                        prompt_clean,
                        has_image_attachment=bool(attached_image_blocks),
                        previous_image_prompt=previous_image_prompt,
                        previous_image_meta=previous_image_meta,
                    )

                    # If image(s) are attached, analyze via vision model first.
                    # For reference-based generation ("turn this sketch into..."), feed analysis into Harness/ComfyUI.
                    # For analysis-only requests, return the vision answer directly without generating.
                    reference_description = ""
                    if attached_image_blocks:
                        from app.services.ollama_proxy_service import ollama_proxy_service
                        vision_route = await model_router.route(
                            task_role="general",
                            requested_model=settings.DOC_VISION_MODEL or None,
                            require_vision=True,
                        )
                        vision_model = vision_route["model"]
                        if not (vision_route.get("capabilities") or {}).get("vision"):
                            yield f"data: {json.dumps({'type': 'stage', 'text': 'No vision-capable model detected; using OCR text fallback...'})}\n\n"
                            try:
                                ocr_hits = document_retrieval_service.search_chunks(
                                    stream_db,
                                    prompt_clean or "text",
                                    document_ids=req.document_ids,
                                    top_k=4,
                                )
                                if ocr_hits:
                                    ocr_excerpts = "\n".join(
                                        f"- [{h.get('filename', 'image')} p.{h.get('page_number', 1)}]: {str(h.get('content', ''))[:600]}"
                                        for h in ocr_hits
                                    )
                                    reference_description = ocr_excerpts[:400]
                                    attached_doc_notes.append(f"[OCR extracted text fallback]\n{ocr_excerpts}")
                            except Exception:
                                pass
                        elif pre_plan.action == "reference_transform":
                            yield f"data: {json.dumps({'type': 'stage', 'text': f'Analyzing reference image with {vision_model}...'})}\n\n"
                            ref_prompt = (
                                "Describe the attached reference image concisely for recreation: "
                                "main subject, layout, shapes, colors, linework/style, and key details to preserve. "
                                "Do not invent unreadable details."
                            )
                            ref_msgs = [
                                {"role": "user", "content": [{"type": "text", "text": ref_prompt}, *attached_image_blocks]},
                            ]
                            ref_parts: list[str] = []
                            async for sse_line in ollama_proxy_service.chat_completions_stream({"model": vision_model, "messages": ref_msgs, "max_completion_tokens": 384}):
                                if not sse_line.startswith("data: "):
                                    continue
                                raw_p = sse_line[6:].strip()
                                if raw_p == "[DONE]":
                                    break
                                try:
                                    obj = json.loads(raw_p)
                                except Exception:
                                    continue
                                delta = ((obj.get("choices") or [{}])[0].get("delta") or {})
                                if delta.get("content"):
                                    ref_parts.append(delta["content"])
                            reference_description = "".join(ref_parts).strip()
                            if reference_description:
                                attached_doc_notes.append(f"[Reference image analysis]\n{reference_description[:600]}")
                        else:
                            yield f"data: {json.dumps({'type': 'stage', 'text': f'Analyzing {len(attached_image_blocks)} image(s) with {vision_model}...'})}\n\n"
                            conversation_service.add_message(
                                stream_db,
                                conversation_id,
                                "user",
                                prompt_clean + ("\n" + "\n".join(attached_doc_notes) if attached_doc_notes else ""),
                                checkpoint_id=req.checkpoint_id,
                            )
                            user_content = [{"type": "text", "text": prompt_clean}, *attached_image_blocks]
                            vision_msgs = [
                                {"role": "system", "content": "You are Clanker. Analyze attached image(s) carefully, read visible text accurately, and answer the user directly. Use Mermaid ```mermaid blocks if a diagram helps explain."},
                                {"role": "user", "content": user_content},
                            ]
                            collected_v: list[str] = []
                            async for sse_line in ollama_proxy_service.chat_completions_stream({"model": vision_model, "messages": vision_msgs, "max_completion_tokens": 1536}):
                                if not sse_line.startswith("data: "):
                                    continue
                                raw_p = sse_line[6:].strip()
                                if raw_p == "[DONE]":
                                    break
                                try:
                                    obj = json.loads(raw_p)
                                except Exception:
                                    continue
                                if obj.get("error"):
                                    yield f"data: {json.dumps({'type': 'error', 'text': obj['error'].get('message', str(obj['error']))})}\n\n"
                                    break
                                delta = ((obj.get("choices") or [{}])[0].get("delta") or {})
                                if delta.get("content"):
                                    collected_v.append(delta["content"])
                                    yield f"data: {json.dumps({'type': 'content', 'text': delta['content']})}\n\n"
                            if collected_v:
                                conversation_service.add_message(stream_db, conversation_id, "assistant", "".join(collected_v))
                            yield "data: [DONE]\n\n"
                            return

                    # Re-plan with any extracted reference image description
                    visual_plan = classify_visual_request(
                        prompt_clean,
                        has_image_attachment=bool(attached_image_blocks),
                        previous_image_prompt=previous_image_prompt,
                        previous_image_meta=previous_image_meta,
                        reference_description=reference_description,
                    )

                    # Deterministic SVG rendering for exact-text posters, exact-text logos, and technical blueprints
                    if visual_plan.action in ("svg_poster", "svg_logo", "svg_blueprint"):
                        svg_label = visual_plan.action.replace("_", " ")
                        yield f"data: {json.dumps({'type': 'stage', 'text': f'Rendering structured {svg_label}...'})}\n\n"
                        conversation_service.add_message(
                            stream_db,
                            conversation_id,
                            "user",
                            prompt_clean,
                            checkpoint_id=req.checkpoint_id,
                        )
                        svg_res = render_structured_svg(visual_plan, prompt_clean, conversation_id=conversation_id)
                        reply_text = (
                            f"Created a structured SVG {visual_plan.action.replace('svg_', '')} preserving exact wording (`{svg_res['exact_text']}`):\n\n"
                            f"{svg_res['markdown']}"
                        )
                        conversation_service.add_message(stream_db, conversation_id, "assistant", reply_text)
                        yield f"data: {json.dumps({'type': 'content', 'text': reply_text})}\n\n"
                        yield "data: [DONE]\n\n"
                        return

                    if live_conv and not getattr(live_conv, "session_uid", None):
                        conversation_service.ensure_session_uid(stream_db, conversation_id)
                        live_conv = conversation_service.get_conversation(stream_db, conversation_id)
                    cur_epoch = int(getattr(live_conv, "runtime_epoch", 0) or 0) if live_conv else 0
                    cur_seeded = int(getattr(live_conv, "seeded_epoch", 0) or 0) if live_conv else 0
                    session_key = _dsh_session_key(live_conv) if live_conv else f"conv-{conversation_id}"
                    effective_user_prompt = prompt_clean
                    context_prefix_blocks: list[str] = []
                    if attached_doc_notes:
                        context_prefix_blocks.extend(attached_doc_notes)
                    # Adaptive Obsidian Brain recall (skips trivial greetings/unrelated questions)
                    try:
                        brain_ctx = build_brain_context(stream_db, prompt_clean)
                        if brain_ctx:
                            context_prefix_blocks.append(brain_ctx)
                    except Exception:
                        pass
                    if context_prefix_blocks:
                        effective_user_prompt = "\n\n".join(context_prefix_blocks) + "\n\n" + prompt_clean
                    from app.services.image_gen_service import image_gen_service
                    is_diffusion_plan = visual_plan.action in ("diffusion", "reference_transform")
                    req_id = image_gen_service.begin_request(
                        conversation_id,
                        expected_subject=visual_plan.subject if is_diffusion_plan else "",
                        expected_prompt=visual_plan.enhanced_prompt if is_diffusion_plan else "",
                        expected_negative=visual_plan.negative_prompt if is_diffusion_plan else "",
                        expected_size=visual_plan.size if is_diffusion_plan else "",
                        expected_steps=visual_plan.steps if is_diffusion_plan else None,
                        user_prompt=prompt_clean,
                    )
                    visual_directive = visual_plan.to_internal_directive(
                        conversation_id=conversation_id,
                        request_id=req_id,
                    )
                    if visual_directive:
                        if is_diffusion_plan:
                            ar = visual_plan.metadata.get("aspect_ratio", "square")
                            yield f"data: {json.dumps({'type': 'stage', 'text': f'Planning {ar} image ({visual_plan.size})...'})}\n\n"
                        effective_user_prompt += "\n\n" + visual_directive
                    should_seed = bool(live_conv and cur_epoch > cur_seeded and existing_msgs)
                    dsh_prompt = (
                        _build_dsh_prompt_with_history(existing_msgs, effective_user_prompt)
                        if should_seed
                        else effective_user_prompt
                    )
                    if should_seed:
                        conversation_service.mark_epoch_seeded(stream_db, conversation_id, cur_epoch)
                    conversation_service.add_message(
                        stream_db,
                        conversation_id,
                        "user",
                        prompt_clean,
                        checkpoint_id=req.checkpoint_id,
                    )
                    collected_content: list[str] = []
                    perm_mode = getattr(settings, "DSH_PERMISSION_MODE", "workspace-write")
                    had_dsh_error = False
                    try:
                        async for ev in dsh_runtime_adapter.run_stream(
                            session_id=session_key,
                            prompt=dsh_prompt,
                            model=chosen_model,
                            cwd=active_ws,
                            permission_mode=perm_mode,
                        ):
                            if ev.type == "content" and ev.text:
                                collected_content.append(ev.text)
                            elif ev.type == "error":
                                had_dsh_error = True
                            if ev.type == "done":
                                break
                            if ev.type == "tool_call":
                                yield f"data: {json.dumps({'type': 'tool_call', 'text': ev.text, 'data': ev.data})}\n\n"
                                yield f"data: {json.dumps({'type': 'thinking', 'text': f'🔧 {ev.text}\\n'})}\n\n"
                            elif ev.type == "tool_result":
                                yield f"data: {json.dumps({'type': 'tool_result', 'text': ev.text, 'data': ev.data})}\n\n"
                                status_icon = "⚠️" if ev.data.get("is_error") else "✓"
                                yield f"data: {json.dumps({'type': 'thinking', 'text': f'{status_icon} {ev.text}\\n'})}\n\n"
                            elif ev.type == "approval_request":
                                yield f"data: {json.dumps({'type': 'approval_request', 'text': ev.text, 'data': ev.data})}\n\n"
                            else:
                                yield f"data: {json.dumps(ev.to_sse_dict())}\n\n"
                        req_assets = image_gen_service.end_request(req_id)
                    except Exception:
                        image_gen_service.end_request(req_id)
                        raise

                    # If DSH skipped calling generate_image on an explicit/follow-up diffusion plan
                    # (e.g. "try again" returning chat text), execute the planned generation directly.
                    if is_diffusion_plan and not req_assets and not had_dsh_error:
                        import asyncio as _asyncio
                        img_label = visual_plan.subject or "image"
                        logger.info(
                            f"[Chat] DSH omitted generate_image on {visual_plan.action} (conv={conversation_id}, "
                            f"req={req_id}, subject={visual_plan.subject!r}); executing planned generation directly."
                        )
                        yield f"data: {json.dumps({'type': 'stage', 'text': f'Generating {img_label} ({visual_plan.size})...'})}\n\n"
                        fallback_res = await _asyncio.to_thread(
                            image_gen_service.generate,
                            visual_plan.enhanced_prompt,
                            size=visual_plan.size,
                            conversation_id=conversation_id,
                            request_id=req_id,
                            negative_prompt=visual_plan.negative_prompt,
                            steps=visual_plan.steps,
                            subject=visual_plan.subject,
                            user_prompt=prompt_clean,
                        )
                        if fallback_res.get("success") and fallback_res.get("url"):
                            req_assets = [fallback_res]
                            collected_content = []
                        elif fallback_res.get("error"):
                            err_note = f"\n\nImage generation failed: {fallback_res['error']}"
                            collected_content.append(err_note)
                            yield f"data: {json.dumps({'type': 'content', 'text': err_note})}\n\n"

                    # Guarantee ONLY THIS request's generated image(s) are embedded inline & persisted
                    final_text = "".join(collected_content)
                    for asset in req_assets:
                        asset_url = str(asset.get("url") or "")
                        if asset_url and asset_url not in final_text:
                            fallback_alt = visual_plan.subject or "Generated image"
                            embed = ("" if not final_text else "\n\n") + (asset.get("markdown") or f"![{fallback_alt}]({asset_url})")
                            collected_content.append(embed)
                            final_text += embed
                            yield f"data: {json.dumps({'type': 'content', 'text': embed})}\n\n"
                    if collected_content:
                        conversation_service.add_message(
                            stream_db,
                            conversation_id,
                            "assistant",
                            final_text,
                        )
                    yield "data: [DONE]\n\n"
                    return

            async for chunk_type, text in unified_orchestrator.orchestrate_request(
                db=stream_db,
                conversation_id=conversation_id,
                user_message=req.message,
                raw_user_message=req.raw_user_message,
                model=req.model,
                deliberate=bool(req.deliberate),
                checkpoint_id=req.checkpoint_id,
                mode=req.mode,
                answers=req.answers,
                folder_path=req.folder_path,
                document_ids=req.document_ids,
            ):
                payload = json.dumps({"type": chunk_type, "text": text})
                yield f"data: {payload}\n\n"
            yield "data: [DONE]\n\n"
        except Exception as e:
            logger.error(f"Stream error: {e}")
            err_payload = json.dumps({"type": "error", "text": str(e)})
            yield f"data: {err_payload}\n\n"
        finally:
            stream_db.close()

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


class DiscoveryRequest(BaseModel):
    prompt: str


@router.post("/discovery/questions")
def get_discovery_questions(req: DiscoveryRequest):
    """Retrieve adaptive questions and selectable options for a project request."""
    intent = intent_discovery_service.classify_intent(req.prompt)
    questions = intent_discovery_service.determine_questions_needed(intent, req.prompt)
    return {
        "intent": intent,
        "questions": [q.dict() for q in questions],
        "question_count": len(questions),
    }


class CancelTaskRequest(BaseModel):
    task_id: str


@router.post("/agent/cancel")
def cancel_agent_task(req: CancelTaskRequest):
    """Cancel an active agent task."""
    cancelled = agent_orchestrator.cancel_task(req.task_id)
    return {"task_id": req.task_id, "cancelled": cancelled}


@router.post("/conversations/{conversation_id}/regenerate")
async def regenerate_last_message(
    conversation_id: int,
    req: Optional[RegenerateRequest] = None,
    db: Session = Depends(get_db),
):
    """
    Retry/regenerate an assistant response (latest by default, or any specific `message_id`).
    Preserves prior response versions on the same message row — never duplicates rows and
    never loses the previous response if generation fails or is aborted.
    """
    conv = conversation_service.get_conversation(db, conversation_id)
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found")

    messages = conversation_service.get_messages(db, conversation_id)
    if not messages:
        raise HTTPException(status_code=400, detail="No messages in conversation to regenerate")

    req_msg_id = req.message_id if req else None
    target_assistant: Message | None = None
    if req_msg_id is not None:
        target_assistant = db.get(Message, req_msg_id)
        if not target_assistant or target_assistant.conversation_id != conversation_id:
            raise HTTPException(status_code=404, detail="Message not found in conversation")
        if target_assistant.role != "assistant":
            raise HTTPException(status_code=400, detail="Only assistant messages can be retried")
        # Truncate any messages strictly after the retried assistant message
        conversation_service.delete_messages_after(db, conversation_id, target_assistant.id)
        messages = conversation_service.get_messages(db, conversation_id)
        preceding = [m for m in messages if m.id < target_assistant.id]
    elif messages[-1].role == "assistant":
        target_assistant = messages[-1]
        preceding = messages[:-1]
    else:
        preceding = messages

    user_msgs = [m for m in preceding if m.role == "user"]
    if not user_msgs:
        raise HTTPException(status_code=400, detail="No preceding user message found to retry")

    last_user_message = user_msgs[-1]
    last_user_content = str(last_user_message.content)
    last_user_id = int(last_user_message.id)
    context_before_user = [m for m in preceding if m.id < last_user_id]
    model_name = req.model if req else None
    deliberate_flag = bool(req.deliberate) if req else False
    target_asst_id = target_assistant.id if target_assistant else None

    # Preserve exact stored image prompt/metadata on Retry (never reconstruct blindly from history!)
    from app.runtime.image_intelligence import classify_visual_request
    from app.services.image_gen_service import image_gen_service
    target_img_prompt, target_img_meta = _extract_previous_image_context([target_assistant] if target_assistant else [])
    prev_img_prompt, prev_img_meta = _extract_previous_image_context(context_before_user)
    if target_img_prompt:
        retry_visual_plan = classify_visual_request(
            "try again",
            previous_image_prompt=target_img_prompt,
            previous_image_meta=target_img_meta,
        )
    else:
        retry_visual_plan = classify_visual_request(
            last_user_content,
            previous_image_prompt=prev_img_prompt,
            previous_image_meta=prev_img_meta,
        )
    is_retry_image = retry_visual_plan.action in ("diffusion", "reference_transform")

    # Bump runtime_epoch so DSH creates a clean resynced session without stale pre-retry answers
    new_epoch = conversation_service.bump_runtime_epoch(db, conversation_id)
    conversation_service.mark_epoch_seeded(db, conversation_id, new_epoch)
    retry_uid = conversation_service.ensure_session_uid(db, conversation_id)
    retry_session_key = f"conv-{conversation_id}-{retry_uid}-e{new_epoch}"

    async def event_generator():
        import asyncio as _asyncio
        import json
        from app.core.database import SessionLocal
        stream_db = SessionLocal()
        try:
            from app.core.config import settings
            collected: list[str] = []
            had_error = False

            if is_retry_image:
                # Deterministic isolated regeneration: exact same intended subject/prompt/params, fresh seed
                req_id = image_gen_service.begin_request(
                    conversation_id,
                    expected_subject=retry_visual_plan.subject,
                    expected_prompt=retry_visual_plan.enhanced_prompt,
                    expected_negative=retry_visual_plan.negative_prompt,
                    expected_size=retry_visual_plan.size,
                    expected_steps=retry_visual_plan.steps,
                    user_prompt=last_user_content,
                )
                try:
                    retry_label = retry_visual_plan.subject or "image"
                    logger.info(
                        f"[Retry] Regenerating image for conv={conversation_id}, target_msg={target_asst_id}, "
                        f"req={req_id}, subject={retry_visual_plan.subject!r}, size={retry_visual_plan.size}, "
                        f"steps={retry_visual_plan.steps}"
                    )
                    yield f"data: {json.dumps({'type': 'stage', 'text': f'Regenerating {retry_label} ({retry_visual_plan.size})...'})}\n\n"
                    regen_res = await _asyncio.to_thread(
                        image_gen_service.generate,
                        retry_visual_plan.enhanced_prompt,
                        size=retry_visual_plan.size,
                        conversation_id=conversation_id,
                        request_id=req_id,
                        negative_prompt=retry_visual_plan.negative_prompt,
                        steps=retry_visual_plan.steps,
                        seed=None,  # Fresh seed for natural visual variation on same subject
                        subject=retry_visual_plan.subject,
                        user_prompt=last_user_content,
                    )
                    image_gen_service.end_request(req_id)
                except Exception:
                    image_gen_service.end_request(req_id)
                    raise
                if regen_res.get("success") and regen_res.get("markdown"):
                    md = regen_res["markdown"]
                    collected.append(md)
                    yield f"data: {json.dumps({'type': 'content', 'text': md})}\n\n"
                else:
                    had_error = True
                    err_msg = regen_res.get("error") or "Image regeneration failed."
                    yield f"data: {json.dumps({'type': 'error', 'text': err_msg})}\n\n"
            elif getattr(settings, "V2_RUNTIME_ENABLED", False):
                from app.runtime.dsh_adapter import dsh_runtime_adapter
                from app.services.workspace_service import workspace_service
                retry_dsh_prompt = _build_dsh_prompt_with_history(context_before_user, last_user_content)
                if dsh_runtime_adapter.is_available():
                    ws = workspace_service.get_active_workspace()
                    async for ev in dsh_runtime_adapter.run_stream(
                        session_id=retry_session_key,
                        prompt=retry_dsh_prompt,
                        model=model_name or settings.OLLAMA_MODEL,
                        cwd=str(ws) if ws else None,
                        permission_mode=getattr(settings, "DSH_PERMISSION_MODE", "workspace-write"),
                    ):
                        if ev.type == "content" and ev.text:
                            collected.append(ev.text)
                        elif ev.type == "error":
                            had_error = True
                        if ev.type == "done":
                            break
                        yield f"data: {json.dumps(ev.to_sse_dict())}\n\n"
                else:
                    had_error = False
                    async for chunk_type, text in chat_stream(
                        stream_db, conversation_id, last_user_content, model_name, save_user_message=False, deliberate=deliberate_flag
                    ):
                        if chunk_type == "content" and text:
                            collected.append(text)
                        yield f"data: {json.dumps({'type': chunk_type, 'text': text})}\n\n"
            else:
                # V1 chat_stream appends a new assistant row internally; keep preceding DB clean by
                # temporarily letting chat_stream generate, then merging into target_assistant if present.
                async for chunk_type, text in chat_stream(
                    stream_db, conversation_id, last_user_content, model_name, save_user_message=False, deliberate=deliberate_flag
                ):
                    if chunk_type == "content" and text:
                        collected.append(text)
                    yield f"data: {json.dumps({'type': chunk_type, 'text': text})}\n\n"

            final_text = "".join(collected).strip()
            updated_msg: Message | None = None
            if target_asst_id is not None and final_text and not had_error:
                # If V1 chat_stream inserted a new trailing row, remove that duplicate row so we version cleanly
                all_now = conversation_service.get_messages(stream_db, conversation_id)
                for extra in all_now:
                    if extra.id > target_asst_id and extra.role == "assistant":
                        conversation_service.delete_message(stream_db, extra.id)
                updated_msg = conversation_service.record_message_version(stream_db, target_asst_id, "".join(collected))
            elif target_asst_id is None and final_text and not had_error:
                all_now = conversation_service.get_messages(stream_db, conversation_id)
                if all_now and all_now[-1].role == "assistant" and all_now[-1].id > last_user_id:
                    updated_msg = all_now[-1]
                else:
                    updated_msg = conversation_service.add_message(stream_db, conversation_id, "assistant", "".join(collected))

            if updated_msg is not None:
                yield f"data: {json.dumps({'type': 'message_meta', 'data': _serialize_message(updated_msg)})}\n\n"
            yield "data: [DONE]\n\n"
        except Exception as e:
            logger.error(f"Stream error on regenerate: {e}")
            err_payload = json.dumps({"type": "error", "text": str(e)})
            yield f"data: {err_payload}\n\n"
            yield "data: [DONE]\n\n"
        finally:
            stream_db.close()

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/conversations/{conversation_id}/messages/{message_id}/version")
def switch_message_version(
    conversation_id: int,
    message_id: int,
    req: SwitchMessageVersionRequest,
    db: Session = Depends(get_db),
):
    """Switch between saved response versions for an assistant message."""
    msg = db.get(Message, message_id)
    if not msg or msg.conversation_id != conversation_id:
        raise HTTPException(status_code=404, detail="Message not found in conversation")
    try:
        updated = conversation_service.switch_message_version(db, message_id, req.version_index)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if not updated:
        raise HTTPException(status_code=404, detail="Message not found")
    return _serialize_message(updated)


@router.post("/conversations/{conversation_id}/edit-and-send")
async def edit_and_send(
    conversation_id: int,
    req: EditAndSendRequest,
    db: Session = Depends(get_db),
):
    """Edit a user prompt, prune subsequent messages, and stream a fresh response."""
    conv = conversation_service.get_conversation(db, conversation_id)
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found")

    cleaned_message = req.message.strip()
    if not cleaned_message:
        raise HTTPException(status_code=400, detail="Message cannot be empty")

    target_msg = db.get(Message, req.message_id)
    if not target_msg or target_msg.conversation_id != conversation_id:
        raise HTTPException(status_code=404, detail="Message not found")

    if target_msg.role != "user":
        raise HTTPException(status_code=400, detail="Only user messages can be edited and re-sent")

    # Delete all subsequent messages strictly after this message
    conversation_service.delete_messages_after(db, conversation_id, req.message_id)
    # Update the target user message's content (preserves original created_at/order)
    conversation_service.update_message(db, req.message_id, cleaned_message)
    # Bump runtime_epoch so DSH never answers using stale post-edit messages
    new_epoch = conversation_service.bump_runtime_epoch(db, conversation_id)
    conversation_service.mark_epoch_seeded(db, conversation_id, new_epoch)
    edit_uid = conversation_service.ensure_session_uid(db, conversation_id)
    edit_session_key = f"conv-{conversation_id}-{edit_uid}-e{new_epoch}"
    preceding = [m for m in conversation_service.get_messages(db, conversation_id) if m.id < req.message_id]
    edit_dsh_prompt = _build_dsh_prompt_with_history(preceding, cleaned_message)

    async def event_generator():
        import json
        from app.core.database import SessionLocal
        stream_db = SessionLocal()
        try:
            from app.core.config import settings
            if getattr(settings, "V2_RUNTIME_ENABLED", False):
                from app.runtime.dsh_adapter import dsh_runtime_adapter
                from app.services.workspace_service import workspace_service
                if dsh_runtime_adapter.is_available():
                    collected: list[str] = []
                    ws = workspace_service.get_active_workspace()
                    async for ev in dsh_runtime_adapter.run_stream(
                        session_id=edit_session_key,
                        prompt=edit_dsh_prompt,
                        model=req.model or settings.OLLAMA_MODEL,
                        cwd=str(ws) if ws else None,
                        permission_mode=getattr(settings, "DSH_PERMISSION_MODE", "workspace-write"),
                    ):
                        if ev.type == "content" and ev.text:
                            collected.append(ev.text)
                        if ev.type == "done":
                            break
                        yield f"data: {json.dumps(ev.to_sse_dict())}\n\n"
                    if collected:
                        saved = conversation_service.add_message(stream_db, conversation_id, "assistant", "".join(collected))
                        yield f"data: {json.dumps({'type': 'message_meta', 'data': _serialize_message(saved)})}\n\n"
                    yield "data: [DONE]\n\n"
                    return
            async for chunk_type, text in chat_stream(
                stream_db, conversation_id, cleaned_message, req.model, save_user_message=False, deliberate=bool(req.deliberate)
            ):
                payload = json.dumps({"type": chunk_type, "text": text})
                yield f"data: {payload}\n\n"
            yield "data: [DONE]\n\n"
        except Exception as e:
            logger.error(f"Stream error on edit-and-send: {e}")
            err_payload = json.dumps({"type": "error", "text": str(e)})
            yield f"data: {err_payload}\n\n"
            yield "data: [DONE]\n\n"
        finally:
            stream_db.close()

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/conversations/{conversation_id}/branch", status_code=201)
def branch_conversation(
    conversation_id: int,
    req: BranchConversationRequest,
    db: Session = Depends(get_db),
):
    """Create a new independent persistent conversation branched from `message_id`."""
    try:
        branch, copied = conversation_service.branch_conversation(
            db, conversation_id, req.message_id, title=req.title
        )
    except ValueError as exc:
        msg = str(exc)
        status_code = 404 if "not found" in msg.lower() else 400
        raise HTTPException(status_code=status_code, detail=msg)
    return {
        "id": branch.id,
        "title": branch.title,
        "is_pinned": bool(branch.is_pinned),
        "parent_conversation_id": branch.parent_conversation_id,
        "branch_from_message_id": branch.branch_from_message_id,
        "branch_info": conversation_service.get_branch_info(db, branch.id),
        "created_at": branch.created_at.isoformat(),
        "updated_at": branch.updated_at.isoformat(),
        "messages": [_serialize_message(m) for m in copied],
    }


@router.get("/conversations/{conversation_id}/branches")
def get_conversation_branches(
    conversation_id: int,
    db: Session = Depends(get_db),
):
    """Retrieve parent, sibling, and child branch navigation info for a conversation."""
    conv = conversation_service.get_conversation(db, conversation_id)
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found")
    return conversation_service.get_branch_info(db, conversation_id)


@router.post("/conversations/{conversation_id}/undo-to-message")
def undo_to_message_route(
    conversation_id: int,
    req: UndoToMessageRequest,
    db: Session = Depends(get_db),
):
    """
    Roll back conversation history and optionally workspace files to a specific message point:
    1. Restores workspace files from the checkpoint created before this message.
    2. Deletes all subsequent messages strictly after this message (or deletes this message too if delete_target=True).
    3. Returns restored files and target message content so the user can edit/re-send.
    """
    from app.services.workspace_service import workspace_service
    conv = conversation_service.get_conversation(db, conversation_id)
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found")

    target_msg = db.get(Message, req.message_id)
    if not target_msg or target_msg.conversation_id != conversation_id:
        raise HTTPException(status_code=404, detail="Message not found")

    restored_files = []
    cp_id = target_msg.checkpoint_id
    should_restore = req.restore_files if req.revert_files is None else req.revert_files

    if should_restore and req.folder_path:
        # 1. Try message checkpoint_id
        if cp_id:
            try:
                res = workspace_service.restore_checkpoint(req.folder_path, cp_id, db)
                restored_files = res.get("restored_files", [])
            except Exception as e:
                logger.warning(f"Could not restore checkpoint {cp_id}: {e}")
        else:
            # 2. Fallback: list checkpoints in folder and pick latest available
            try:
                cps = workspace_service.list_checkpoints(req.folder_path, db)
                if cps:
                    res = workspace_service.restore_checkpoint(req.folder_path, cps[0]["checkpoint_id"], db)
                    restored_files = res.get("restored_files", [])
                    cp_id = cps[0]["checkpoint_id"]
            except Exception as e:
                logger.warning(f"Fallback checkpoint restore failed: {e}")

    # Delete all subsequent messages after target_msg
    deleted_subsequent = conversation_service.delete_messages_after(db, conversation_id, req.message_id)

    # If delete_target is requested (e.g. putting user message back into draft input for editing), remove target_msg too
    if req.delete_target:
        db.delete(target_msg)
        conv.updated_at = datetime.utcnow()
        db.commit()

    return {
        "success": True,
        "status": "success",
        "checkpoint_restored": bool(restored_files),
        "message_id": req.message_id,
        "checkpoint_id": cp_id,
        "restored_files": restored_files,
        "content": target_msg.content,
        "deleted_count": deleted_subsequent + (1 if req.delete_target else 0),
    }
