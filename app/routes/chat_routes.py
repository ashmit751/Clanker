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
    model: Optional[str] = None
    deliberate: Optional[bool] = False


class EditAndSendRequest(BaseModel):
    message_id: int
    message: str
    model: Optional[str] = None
    deliberate: Optional[bool] = False


class UndoToMessageRequest(BaseModel):
    message_id: int
    folder_path: Optional[str] = None
    restore_files: bool = True
    revert_files: Optional[bool] = None
    delete_target: bool = False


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
        "created_at": conv.created_at.isoformat(),
    }


@router.get("/conversations/{conversation_id}")
def get_conversation(conversation_id: int, db: Session = Depends(get_db)):
    conv = conversation_service.get_conversation(db, conversation_id)
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found")
    return {
        "id": conv.id,
        "title": conv.title,
        "is_pinned": bool(conv.is_pinned),
        "created_at": conv.created_at.isoformat(),
        "updated_at": conv.updated_at.isoformat(),
        "messages": [
            {
                "id": m.id,
                "role": m.role,
                "content": m.content,
                "checkpoint_id": getattr(m, "checkpoint_id", None),
                "created_at": m.created_at.isoformat(),
            }
            for m in conv.messages
        ],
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
                    conversation_service.add_message(
                        stream_db,
                        conversation_id,
                        "user",
                        prompt_clean,
                        checkpoint_id=req.checkpoint_id,
                    )
                    collected_content: list[str] = []
                    session_key = f"conv-{conversation_id}"
                    perm_mode = getattr(settings, "DSH_PERMISSION_MODE", "workspace-write")
                    async for ev in dsh_runtime_adapter.run_stream(
                        session_id=session_key,
                        prompt=prompt_clean,
                        model=chosen_model,
                        cwd=active_ws,
                        permission_mode=perm_mode,
                    ):
                        if ev.type == "content" and ev.text:
                            collected_content.append(ev.text)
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
                    if collected_content:
                        conversation_service.add_message(
                            stream_db,
                            conversation_id,
                            "assistant",
                            "".join(collected_content),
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
    """Regenerate the last assistant response."""
    conv = conversation_service.get_conversation(db, conversation_id)
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found")

    messages = conversation_service.get_messages(db, conversation_id)
    if not messages:
        raise HTTPException(status_code=400, detail="No messages in conversation to regenerate")

    # If the last message is assistant, delete it
    if messages[-1].role == "assistant":
        conversation_service.delete_last_assistant_message(db, conversation_id)
        messages = conversation_service.get_messages(db, conversation_id)

    # Find the latest user message
    user_msgs = [m for m in messages if m.role == "user"]
    if not user_msgs:
        raise HTTPException(status_code=400, detail="No user message found to retry")

    last_user_message = user_msgs[-1]
    model_name = req.model if req else None
    deliberate_flag = bool(req.deliberate) if req else False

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
                        session_id=f"conv-{conversation_id}",
                        prompt=last_user_message.content,
                        model=model_name or settings.OLLAMA_MODEL,
                        cwd=str(ws) if ws else None,
                        permission_mode=getattr(settings, "DSH_PERMISSION_MODE", "workspace-write"),
                    ):
                        if ev.type == "content" and ev.text:
                            collected.append(ev.text)
                        if ev.type == "done":
                            break
                        yield f"data: {json.dumps(ev.to_sse_dict())}\n\n"
                    if collected:
                        conversation_service.add_message(stream_db, conversation_id, "assistant", "".join(collected))
                    yield "data: [DONE]\n\n"
                    return
            async for chunk_type, text in chat_stream(
                stream_db, conversation_id, last_user_message.content, model_name, save_user_message=False, deliberate=deliberate_flag
            ):
                payload = json.dumps({"type": chunk_type, "text": text})
                yield f"data: {payload}\n\n"
            yield "data: [DONE]\n\n"
        except Exception as e:
            logger.error(f"Stream error on regenerate: {e}")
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

    if not req.message.strip():
        raise HTTPException(status_code=400, detail="Message cannot be empty")

    target_msg = db.get(Message, req.message_id)
    if not target_msg or target_msg.conversation_id != conversation_id:
        raise HTTPException(status_code=404, detail="Message not found")

    if target_msg.role != "user":
        raise HTTPException(status_code=400, detail="Only user messages can be edited and re-sent")

    # Delete all subsequent messages strictly after this message
    conversation_service.delete_messages_after(db, conversation_id, req.message_id)
    # Update the target user message's content
    conversation_service.update_message(db, req.message_id, req.message.strip())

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
                        session_id=f"conv-{conversation_id}",
                        prompt=req.message.strip(),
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
                        conversation_service.add_message(stream_db, conversation_id, "assistant", "".join(collected))
                    yield "data: [DONE]\n\n"
                    return
            async for chunk_type, text in chat_stream(
                stream_db, conversation_id, req.message.strip(), req.model, save_user_message=False, deliberate=bool(req.deliberate)
            ):
                payload = json.dumps({"type": chunk_type, "text": text})
                yield f"data: {payload}\n\n"
            yield "data: [DONE]\n\n"
        except Exception as e:
            logger.error(f"Stream error on edit-and-send: {e}")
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
