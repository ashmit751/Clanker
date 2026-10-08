"""
Chat orchestration — ties together Ollama, context, tools, and persistence.
"""
import json
from typing import AsyncIterator
from sqlalchemy.orm import Session
from app.core.config import settings
from app.services.ollama_service import ollama_service, OllamaError
from app.services.conversation_service import conversation_service
from app.ai.context_manager import build_messages
from app.ai.tools import registry, extract_tool_calls, strip_tool_calls
from app.core.logging import get_logger

logger = get_logger(__name__)

TOOL_RESULT_PREFIX = "[Tool result]"


async def chat_stream(
    db: Session,
    conversation_id: int,
    user_message: str,
    model: str | None = None,
    save_user_message: bool = True,
) -> AsyncIterator[str]:
    """
    Full chat pipeline with streaming.
    1. Save user message (if not already saved, e.g. on retry/edit)
    2. Build context
    3. Stream from Ollama
    4. Detect and execute tool calls mid-stream
    5. If tools were called, stream follow-up response
    6. Save assistant response
    7. Auto-title the conversation if needed
    8. Yield text chunks to caller
    """
    model = model or settings.OLLAMA_MODEL

    # Save user message if this is a fresh transmission
    if save_user_message:
        conversation_service.add_message(db, conversation_id, "user", user_message)

    # Get conversation history (excluding the user message we are answering)
    messages = conversation_service.get_messages(db, conversation_id)
    history = [
        {"role": m.role, "content": m.content}
        for m in messages[:-1]  # exclude the current user message at the tail
    ]

    # Build full message list with context
    ollama_messages = build_messages(db, history, user_message)

    full_response = ""
    is_tool_mode = False
    buffered_content = ""

    try:
        async for chunk_type, chunk in ollama_service.chat_stream(model, ollama_messages):
            if chunk_type == "thinking":
                yield ("thinking", chunk)
                continue

            full_response += chunk

            if is_tool_mode:
                continue

            # Check if current response looks like a tool call starting
            stripped = full_response.lstrip()
            if (
                stripped.startswith("<TOOL_CALL")
                or stripped.startswith('{"tool"')
                or stripped.startswith('{\n  "tool"')
                or stripped.startswith('```json\n{"tool"')
                or stripped.startswith('```tool_call')
            ):
                is_tool_mode = True
                yield ("thinking", "Executing system directive...")
                continue

            # Buffer initial few characters that could be the start of a tool block
            if len(stripped) < 14 and (
                stripped.startswith("<")
                or stripped.startswith("{")
                or stripped.startswith("`")
            ):
                buffered_content += chunk
                continue

            # Flush buffered characters if it turned out not to be a tool
            if buffered_content:
                yield ("content", buffered_content)
                buffered_content = ""

            yield ("content", chunk)

    except OllamaError as e:
        error_msg = f"⚠️ {e}"
        conversation_service.add_message(db, conversation_id, "assistant", error_msg)
        yield ("content", f"\n\n{error_msg}")
        return

    # Flush remaining buffer if not in tool mode
    if buffered_content and not is_tool_mode:
        yield ("content", buffered_content)
        buffered_content = ""

    # Check for tool calls in the response
    tool_calls = extract_tool_calls(full_response)
    if tool_calls:
        display_text = strip_tool_calls(full_response)
        tool_results = []

        for call in tool_calls:
            tool_name = call.get("tool", "")
            tool_args = call.get("args", {})
            logger.info(f"Executing tool: {tool_name} args={tool_args}")
            result = registry.execute(tool_name, tool_args, db)
            tool_results.append({"tool": tool_name, "result": result})

        # Format tool results for follow-up
        tool_result_text = json.dumps(tool_results, indent=2)
        follow_up_messages = ollama_messages + [
            {"role": "assistant", "content": full_response},
            {
                "role": "user",
                "content": (
                    f"Tool results:\n```json\n{tool_result_text}\n```\n"
                    "Now give the user a concise, confident, natural response confirming what was done. "
                    "Do not output any JSON, code blocks, or tool tags; speak to them directly like Jarvis."
                ),
            },
        ]

        follow_up_text = ""
        try:
            # Stream the natural language follow-up directly to the user
            async for f_type, f_chunk in ollama_service.chat_stream(model, follow_up_messages):
                if f_type == "content":
                    follow_up_text += f_chunk
                yield (f_type, f_chunk)
        except OllamaError as e:
            logger.error(f"Follow-up streaming failed, attempting chat_complete: {e}")
            try:
                follow_up_text = await ollama_service.chat_complete(model, follow_up_messages)
                if follow_up_text:
                    yield ("content", follow_up_text)
            except Exception as e2:
                logger.error(f"Fallback complete failed: {e2}")

        final_text = (display_text + "\n\n" + follow_up_text).strip() if display_text else follow_up_text
        if not final_text:
            final_text = "Action completed."
            yield ("content", final_text)

        conversation_service.add_message(db, conversation_id, "assistant", final_text)
    else:
        conversation_service.add_message(db, conversation_id, "assistant", full_response)

    # ── Auto-title ────────────────────────────────────────────────────────────
    # Refresh message count after saving
    all_messages = conversation_service.get_messages(db, conversation_id)
    msg_count = len(all_messages)

    # Title on 2nd message (first exchange complete), then refresh every 6 messages
    should_title = (msg_count == 2) or (msg_count > 2 and msg_count % 6 == 0)
    if should_title:
        import asyncio
        asyncio.create_task(_auto_title(conversation_id, all_messages, model))


async def _auto_title(conversation_id: int, messages: list, model: str) -> None:
    """
    Ask Ollama to produce a short conversation title (2-5 words, no punctuation).
    Runs silently in background — errors never surface to the user.
    """
    from app.core.database import SessionLocal
    title_db = SessionLocal()
    try:
        # Collect user turns only (up to 6) for a compact context snapshot
        user_turns = [m.content for m in messages if m.role == "user"][:6]
        transcript = "\n".join(f"- {t[:120]}" for t in user_turns)

        titling_messages = [
            {
                "role": "system",
                "content": (
                    "You are a conversation labeler. "
                    "Reply with ONLY a short title of 2-5 words that captures the main topic. "
                    "No quotes, no punctuation, no explanation. Just the title words."
                ),
            },
            {
                "role": "user",
                "content": f"Label this conversation:\n{transcript}",
            },
        ]

        raw = await ollama_service.chat_complete(model, titling_messages)

        # Sanitize: strip quotes/punctuation, cap at 6 words
        title = raw.strip().strip('"\'').replace("\n", " ")
        words = title.split()[:6]
        title = " ".join(words).strip(" .,!?:;-")

        if title:
            conversation_service.rename_conversation(title_db, conversation_id, title)
            logger.info(f"Auto-titled conversation {conversation_id}: '{title}'")

    except Exception as e:
        logger.warning(f"Auto-title failed for conversation {conversation_id}: {e}")
    finally:
        title_db.close()
