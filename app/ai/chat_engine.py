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
    deliberate: bool = False,
    checkpoint_id: str | None = None,
    display_message: str | None = None,
) -> AsyncIterator[tuple[str, str]]:
    """
    Full chat pipeline with streaming.
    Supports single-turn direct response, tool execution, and dual-LLM deliberation.
    """
    model = model or settings.OLLAMA_MODEL

    # Save user message if this is a fresh transmission (store only actual user prompt, not transient IDE context)
    if save_user_message:
        msg_to_store = display_message or user_message
        if not display_message and "USER REQUEST:\n" in user_message:
            msg_to_store = user_message.split("USER REQUEST:\n", 1)[1].strip()
        conversation_service.add_message(db, conversation_id, "user", msg_to_store, checkpoint_id=checkpoint_id)

    # Get conversation history (excluding the user message we are answering)
    messages = conversation_service.get_messages(db, conversation_id)
    history = [
        {"role": m.role, "content": m.content}
        for m in messages[:-1]  # exclude the current user message at the tail
    ]

    # Build full message list with context
    ollama_messages = build_messages(db, history, user_message)

    # Extract actual user prompt text for intent checks
    user_prompt_only = user_message.split("USER REQUEST:\n", 1)[1].strip() if "USER REQUEST:\n" in user_message else user_message
    user_lower = user_prompt_only.lower()

    # ── Check for Action & Terminal Execution Intent ─────────────────────────
    action_keywords = (
        "host", "serve", "server", "install", "npm", "pip", "run", "start",
        "test", "build", "execute", "edit", "fix", "create", "write", "make",
        "turn", "change", "update", "modify", "replace", "add", "remove", "delete",
        "page", "landing", "table", "button", "header", "footer", "card", "nav",
        "design", "style", "css", "html", "js", "ts", "component", "code",
        "terminal", "git", "deploy", "setup", "compile", "refactor", "implement",
        "add package", "install package", "start website", "host website", "launch",
        "try again", "do it", "own man", "on your own", "run stuff"
    )
    is_host_request = any(k in user_lower for k in ("host", "serve", "preview", "start server", "run dev", "start website", "host website", "launch site"))
    is_action_request = any(k in user_lower for k in action_keywords)
    is_retry = any(k in user_lower for k in ("try again", "retry", "repeat", "redo", "again", "fix", "still", "not working", "fails", "failed", "error"))

    if is_retry and ollama_messages and ollama_messages[-1]["role"] == "user":
        anti_repeat_note = (
            "\n\n[ANTI-REPETITION MANDATE: The user is retrying or indicating that the previous response did not work. "
            "DO NOT repeat your previous response, command, or explanation. "
            "Change your strategy, identify the root cause, and take a direct, new approach.]"
        )
        ollama_messages[-1]["content"] += anti_repeat_note

    if is_host_request and ollama_messages and ollama_messages[-1]["role"] == "user":
        host_directive = (
            "\n\n[MANDATORY HOSTING DIRECTIVE: The user wants to host and preview this project locally. "
            "Call <TOOL_CALL>{\"tool\": \"host_project\", \"args\": {}}</TOOL_CALL> right now to start the local dev or preview server. "
            "DO NOT claim the project is hosted without executing the host_project tool. "
            "DO NOT execute 'npm start' unless 'package.json' exists in this project.]"
        )
        ollama_messages[-1]["content"] += host_directive
    elif is_action_request and ollama_messages and ollama_messages[-1]["role"] == "user":
        action_directive = (
            "\n\n[MANDATORY CODING & ACTION DIRECTIVE: The user wants you to actively write, edit, or create files to fulfill their request right now. "
            "DO NOT just describe the changes, give advice, or talk about READMEs or deployment. "
            "DO NOT output manual markdown code blocks for the user to copy. "
            "You MUST call the workspace tools right now: "
            "<TOOL_CALL>{\"tool\": \"write_workspace_file\", \"args\": {\"file_path\": \"...\", \"content\": \"...\"}}</TOOL_CALL> "
            "or <TOOL_CALL>{\"tool\": \"edit_workspace_file\", \"args\": {\"file_path\": \"...\", \"old_str\": \"...\", \"new_str\": \"...\"}}</TOOL_CALL> "
            "or <TOOL_CALL>{\"tool\": \"run_terminal_command\", \"args\": {\"command\": \"...\"}}</TOOL_CALL>. "
            "Apply the actual changes to the files now.]"
        )
        ollama_messages[-1]["content"] += action_directive

    # ── Check for Dual-Mind Deliberation Intent ────────────────────────────────
    # Direct coding / action requests ALWAYS take priority over theoretical deliberation
    deliberation_triggers = (
        "both llms", "both the llms", "both models", "second model", "second llm",
        "peer review", "dual mind", "dual model", "deliberate",
        "two models", "two llms", "discuss with your model", "discuss with each other",
        "council of models", "cross check each other", "discuss some work",
        "discuss this work", "finalized by both", "both of the llms",
    )
    is_explicit_deliberation_text = any(t in user_lower for t in deliberation_triggers)
    is_deliberation = (bool(deliberate) or is_explicit_deliberation_text) and not is_action_request

    if is_deliberation:
        from app.services.deliberation_service import CRITIC_SYSTEM_PROMPT, CONSENSUS_SYSTEM_PROMPT

        yield ("thinking", "👥 [DUAL-MIND PROTOCOL] Initializing two-agent collaboration (Qwen3:8b Prime & Critic)...\n")
        yield ("thinking", "👥 [AGENT 1 - LEAD ARCHITECT] Formulating primary proposal...\n")

        agent1_messages = list(ollama_messages)
        agent1_messages.append({
            "role": "user",
            "content": (
                "[System Protocol: You are Agent 1 (Lead Architect) in a dual-mind deliberation. "
                "Draft your comprehensive proposal or solution directly in clear, detailed text. "
                "A secondary instance of Qwen3:8b will review and stress-test your proposal in the next turn before consensus is finalized. "
                "If you need external real-time data, use web_search. Otherwise, provide your full technical draft.]"
            ),
        })

        agent1_response = ""
        try:
            async for chunk_type, chunk in ollama_service.chat_stream(model, agent1_messages):
                if chunk_type == "content":
                    agent1_response += chunk
                elif chunk_type == "thinking":
                    yield ("thinking", chunk)
        except OllamaError as e:
            error_msg = f"⚠️ Primary agent error: {e}"
            conversation_service.add_message(db, conversation_id, "assistant", error_msg)
            yield ("content", f"\n\n{error_msg}")
            return

        # Check if Agent 1 requested tools (e.g. web_search)
        tool_calls = extract_tool_calls(agent1_response)
        tool_results_text = ""
        if tool_calls:
            tool_results = []
            for call in tool_calls:
                t_name = call.get("tool", "")
                t_args = call.get("args", {})
                if t_name == "web_search":
                    yield ("thinking", f"Searching the web for: \"{t_args.get('query')}\"...\n")
                elif t_name == "read_webpage":
                    yield ("thinking", f"Reading webpage: {t_args.get('url', '')[:60]}...\n")
                else:
                    yield ("thinking", f"Executing tool: {t_name}...\n")
                res = registry.execute(t_name, t_args, db)
                tool_results.append({"tool": t_name, "result": res})
            tool_results_text = json.dumps(tool_results, indent=2)

        # Agent 2: Peer Reviewer Critic
        yield ("thinking", "\n👥 [AGENT 2 - SENIOR CRITIC] Rigorously stress-testing proposal & checking edge cases...\n")
        clean_proposal = strip_tool_calls(agent1_response).strip() or "Standard proposal"
        critic_messages = [
            {"role": "system", "content": CRITIC_SYSTEM_PROMPT},
            {
                "role": "user",
                "content": (
                    f"USER REQUEST:\n{user_prompt_only}\n\n"
                    f"PRIMARY AGENT PROPOSAL:\n{clean_proposal}\n\n"
                    f"{'RETRIEVED DATA:' + tool_results_text if tool_results_text else ''}\n\n"
                    "Perform your critical evaluation, challenge weak assumptions, identify bugs/edge cases, and suggest concrete refinements."
                ),
            },
        ]
        try:
            peer_critique = await ollama_service.chat_complete(model, critic_messages)
        except Exception as e:
            logger.warning(f"Peer critic failed: {e}")
            peer_critique = "Proposal is functionally sound. Ensure clean edge case handling."

        # Consensus Synthesizer
        yield ("thinking", "\n👥 [CONSENSUS SYNTHESIZER] Converging findings into finalized response agreed upon by both models...\n")
        consensus_messages = [
            {"role": "system", "content": CONSENSUS_SYSTEM_PROMPT},
            {
                "role": "user",
                "content": (
                    f"ORIGINAL USER INQUIRY:\n{user_prompt_only}\n\n"
                    f"PRIMARY AGENT PROPOSAL:\n{clean_proposal}\n\n"
                    f"PEER REVIEWER CRITIQUE & IMPROVEMENTS:\n{peer_critique}\n\n"
                    f"{'RETRIEVED DATA:' + tool_results_text if tool_results_text else ''}\n\n"
                    "Deliver the finalized response agreed upon by both LLMs."
                ),
            },
        ]

        final_response = ""
        try:
            async for c_type, c_chunk in ollama_service.chat_stream(model, consensus_messages):
                if c_type == "content":
                    final_response += c_chunk
                yield (c_type, c_chunk)
        except Exception as e:
            logger.error(f"Consensus stream failed: {e}")
            fallback = f"{clean_proposal}\n\n*(Peer critique: {peer_critique[:200]}...)*"
            yield ("content", fallback)
            final_response = fallback

        clean_final = strip_tool_calls(final_response).strip() or "Deliberation complete."
        conversation_service.add_message(db, conversation_id, "assistant", clean_final)

        all_messages = conversation_service.get_messages(db, conversation_id)
        msg_count = len(all_messages)
        should_title = (msg_count == 2) or (msg_count > 2 and msg_count % 6 == 0)
        if should_title:
            import asyncio
            asyncio.create_task(_auto_title(conversation_id, all_messages, model))
        return

    full_response = ""
    is_tool_mode = False
    buffered_content = ""
    yielded_content = ""

    try:
        async for chunk_type, chunk in ollama_service.chat_stream(model, ollama_messages):
            if chunk_type == "thinking":
                yield ("thinking", chunk)
                continue

            full_response += chunk

            if is_tool_mode:
                continue

            # Check if any tool call marker has appeared anywhere in full_response
            tool_markers = ("<TOOL_CALL", '{"tool":', '{\n  "tool":', '```json\n{"tool"', '```tool_call')
            has_tool_marker = any(marker in full_response for marker in tool_markers)
            if has_tool_marker:
                is_tool_mode = True
                buffered_content = ""
                yield ("thinking", "Executing system directive...")
                continue

            # Buffer ambiguous trailing characters that could be the start of a tool block
            tail = (buffered_content + chunk)
            if any(tail.endswith(m) for m in ("<", "<T", "<TO", "<TOO", "<TOOL", "<TOOL_", "<TOOL_C", "{", '{"', '{"t', '`', '``', '```')):
                buffered_content += chunk
                continue

            # Flush buffered characters if it's safe conversational text
            to_send = buffered_content + chunk
            buffered_content = ""
            yielded_content += to_send
            yield ("content", to_send)

    except OllamaError as e:
        error_msg = f"⚠️ {e}"
        conversation_service.add_message(db, conversation_id, "assistant", error_msg)
        yield ("content", f"\n\n{error_msg}")
        return

    # Flush remaining buffer if not in tool mode
    if buffered_content and not is_tool_mode:
        yield ("content", buffered_content)
        yielded_content += buffered_content
        buffered_content = ""

    # Check for tool calls in the response
    tool_calls = extract_tool_calls(full_response)
    if tool_calls:
        tool_results = []
        research_tools = {"web_search", "read_webpage"}
        has_research = any(call.get("tool") in research_tools for call in tool_calls)

        for call in tool_calls:
            tool_name = call.get("tool", "")
            tool_args = call.get("args", {})
            if tool_name == "web_search":
                q = tool_args.get("query", "")
                yield ("thinking", f"Searching the web for: \"{q}\"...\n")
            elif tool_name == "read_webpage":
                u = tool_args.get("url", "")
                yield ("thinking", f"Reading webpage: {u[:60]}...\n")
            elif tool_name in ("run_workspace_command", "run_terminal_command", "execute_terminal_command", "run_command", "execute_command"):
                c = tool_args.get("command", "")
                yield ("thinking", f"💻 Terminal: executing `{c}`...\n")
            else:
                yield ("thinking", f"Executing directive: {tool_name}...\n")
            logger.info(f"Executing tool: {tool_name} args={tool_args}")
            result = registry.execute(tool_name, tool_args, db)
            tool_results.append({"tool": tool_name, "result": result})

        # Format tool results for clean follow-up
        tool_result_text = json.dumps(tool_results, indent=2)

        workspace_tools = {
            "list_workspace_files",
            "read_workspace_file",
            "search_workspace_code",
            "write_workspace_file",
            "edit_workspace_file",
            "git_status",
            "git_commit",
            "git_push",
            "git_pull",
            "git_diff",
            "run_workspace_command",
            "run_terminal_command",
            "execute_terminal_command",
            "run_command",
            "execute_command",
            "host_project",
            "stop_project_host",
            "create_project",
            "list_background_processes",
            "stop_background_process",
        }
        has_workspace = any(call.get("tool") in workspace_tools for call in tool_calls)

        if has_research:
            follow_up_instruction = (
                f"[System: Web research results:\n{tool_result_text}\n\n"
                "Instructions for your response:\n"
                "- Synthesize and answer the user's inquiry thoroughly, accurately, and clearly using the research results.\n"
                "- Include specific details, dates/timelines, and factual answers found in the results.\n"
                "- If you need to read the full page of a specific result to answer thoroughly, you may call read_webpage.\n"
                "- Provide clickable markdown links for all cited sources in the format [Source Title](URL).\n"
                "- Distinguish between newer information from the web search and older knowledge.\n"
                "- Keep your tone direct, intelligent, and capable — never say 'sir' or sound like a formal butler.\n"
                "- Do NOT invent sources or URLs; only link to genuine URLs from the search results.\n"
                "- Do NOT output any raw JSON, tool call tags, or code blocks for the response.]"
            )
        elif has_workspace:
            follow_up_instruction = (
                f"[System: Workspace & Terminal execution results:\n{tool_result_text}\n\n"
                "Instructions for your response:\n"
                "- Report what you executed, the exact terminal output, and what was achieved (e.g. packages installed, server URL if hosting, tests run, files modified).\n"
                "- If a dev server or website was launched in the background, confirm that the server is now running live and specify the host URL/port.\n"
                "- Keep your tone direct, intelligent, and capable as an engineering partner. Never sound formal or sycophantic.\n"
                "- Do NOT output raw JSON or tool tags in your final text.]"
            )
        else:
            follow_up_instruction = (
                f"[System: Tool execution result:\n{tool_result_text}\n"
                "Now reply directly to the user as Clanker. Keep it natural, casual, and concise (1-2 sentences). "
                "Confirm what was done. Never say 'sir', 'certainly', or sound like a formal butler. "
                "Do NOT output any JSON, code blocks, or tool tags.]"
            )

        follow_up_messages = ollama_messages + [
            {"role": "assistant", "content": full_response},
            {"role": "user", "content": follow_up_instruction},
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

        # Check if the model made a secondary tool call (e.g. run_terminal_command after edit_workspace_file, or read_webpage after web_search)
        second_tool_calls = extract_tool_calls(follow_up_text)
        if second_tool_calls:
            second_tool_results = []
            for call in second_tool_calls:
                t_name = call.get("tool", "")
                t_args = call.get("args", {})
                if t_name == "read_webpage":
                    u = t_args.get("url", "")
                    yield ("thinking", f"Reading article content: {u[:60]}...\n")
                elif t_name in ("run_workspace_command", "run_terminal_command", "execute_terminal_command", "run_command", "execute_command"):
                    c = t_args.get("command", "")
                    yield ("thinking", f"💻 Terminal: executing `{c}`...\n")
                else:
                    yield ("thinking", f"Executing directive: {t_name}...\n")
                res = registry.execute(t_name, t_args, db)
                second_tool_results.append({"tool": t_name, "result": res})

            has_sec_workspace = any(call.get("tool") in workspace_tools for call in second_tool_calls)
            if has_sec_workspace:
                final_instruction = (
                    f"[System: Terminal and workspace execution results:\n{json.dumps(second_tool_results, indent=2)}\n\n"
                    "Instructions for your response:\n"
                    "- Report the terminal execution results, output, and exit status clearly.\n"
                    "- Confirm what was changed or executed.\n"
                    "- Do NOT output raw JSON or tool tags.]"
                )
            else:
                final_instruction = (
                    f"[System: Tool execution results:\n{json.dumps(second_tool_results, indent=2)}\n\n"
                    "Synthesize everything and answer the user thoroughly with dates, details, and clickable markdown links [Title](URL) if web sources were queried. "
                    "Do NOT output any JSON or tool tags.]"
                )
            final_messages = follow_up_messages + [
                {"role": "assistant", "content": follow_up_text},
                {"role": "user", "content": final_instruction},
            ]
            final_follow_up_text = ""
            try:
                async for f_type, f_chunk in ollama_service.chat_stream(model, final_messages):
                    if f_type == "content":
                        final_follow_up_text += f_chunk
                    yield (f_type, f_chunk)
                follow_up_text = final_follow_up_text
            except Exception as e3:
                logger.error(f"Second follow-up streaming failed: {e3}")

        clean_follow_up = strip_tool_calls(follow_up_text).strip()
        final_text = clean_follow_up or strip_tool_calls(yielded_content).strip() or "Done."
        conversation_service.add_message(db, conversation_id, "assistant", final_text)
    else:
        clean_text = strip_tool_calls(full_response).strip()
        conversation_service.add_message(db, conversation_id, "assistant", clean_text)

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
    import asyncio
    # Defer title generation briefly so Ollama GPU runner is never held up when user sends consecutive messages
    await asyncio.sleep(4.0)

    from app.core.database import SessionLocal
    title_db = SessionLocal()
    try:
        # Collect user turns only (up to 4) for a compact context snapshot
        user_turns = [m.content for m in messages if m.role == "user"][:4]
        transcript = "\n".join(f"- {t[:100]}" for t in user_turns)

        titling_messages = [
            {
                "role": "system",
                "content": (
                    "Direct response only. Do NOT think or explain. "
                    "Reply with ONLY a 2 to 5 word title summarizing the user's intent. "
                    "No punctuation, no quotes."
                ),
            },
            {
                "role": "user",
                "content": f"Title:\n{transcript}",
            },
        ]

        raw = await ollama_service.chat_complete(
            model,
            titling_messages,
            options={"num_predict": 12, "temperature": 0.2},
        )

        # Sanitize: strip quotes/punctuation, cap at 6 words
        title = raw.strip().strip('"\'').replace("\n", " ")
        words = title.split()[:6]
        title = " ".join(words).strip(" .,!?:;-")

        if title:
            conv = conversation_service.get_conversation(title_db, conversation_id)
            if conv and conv.title.startswith("CLANKER CODE:"):
                logger.info(f"Preserving dedicated project workflow title for conversation {conversation_id}: '{conv.title}'")
                return
            conversation_service.rename_conversation(title_db, conversation_id, title)
            logger.info(f"Auto-titled conversation {conversation_id}: '{title}'")

    except Exception as e:
        logger.warning(f"Auto-title failed for conversation {conversation_id}: {e}")
    finally:
        title_db.close()
