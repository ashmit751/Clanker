"""
Chat orchestration — ties together Ollama, context, tools, and persistence.
"""
import json
from typing import AsyncIterator, Any, Optional
from sqlalchemy.orm import Session
from app.core.config import settings
from app.services.ollama_service import ollama_service, OllamaError
from app.services.conversation_service import conversation_service
from app.ai.context_manager import build_messages
from app.ai.tools import registry, extract_tool_calls, strip_tool_calls
from app.core.logging import get_logger
from app.runtime.execution_policy import (
    TaskClass,
    build_execution_directive,
    classify_task,
    looks_like_passive_tutorial,
)

logger = get_logger(__name__)

TOOL_RESULT_PREFIX = "[Tool result]"


def _get_model_service(model_name: Optional[str]):
    """Route requests to BonsaiService if Bonsai is selected, else OllamaService."""
    m = (model_name or settings.OLLAMA_MODEL or "").lower()
    if "bonsai" in m:
        from app.services.bonsai_service import bonsai_service
        return bonsai_service
    return ollama_service


async def chat_stream(
    db: Session,
    conversation_id: int,
    user_message: str,
    model: str | None = None,
    save_user_message: bool = True,
    deliberate: bool = False,
    checkpoint_id: str | None = None,
    display_message: str | None = None,
    document_ids: list[int] | None = None,
) -> AsyncIterator[tuple[str, str]]:
    """
    Full chat pipeline with streaming.
    Supports single-turn direct response, tool execution, document RAG, and dual-LLM deliberation.
    """
    from app.services.workspace_service import workspace_service
    from app.services.document_retrieval_service import document_retrieval_service
    active_ws = workspace_service.get_active_workspace()
    has_active_workspace = bool(active_ws and active_ws.exists())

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

    # Extract actual user prompt text for intent checks & retrieval
    user_prompt_only = user_message.split("USER REQUEST:\n", 1)[1].strip() if "USER REQUEST:\n" in user_message else user_message
    user_lower = user_prompt_only.lower()

    # Retrieve relevant Document Intelligence context (if docs attached/linked/referenced)
    doc_context, doc_meta = document_retrieval_service.build_document_context(
        db=db,
        query=user_prompt_only,
        conversation_id=conversation_id,
        explicit_doc_ids=document_ids,
    )
    has_doc_context = bool(doc_context)
    if doc_meta:
        doc_names = ", ".join(d["filename"] for d in doc_meta[:3])
        yield ("stage", f"Retrieving sections from {doc_names}...")

    # Build full message list with context
    ollama_messages = build_messages(db, history, user_message, document_context=doc_context)

    # ── Check for Memory & Vault Intent ─────────────────────────────────────
    memory_save_keywords = (
        "remember that", "remember this", "save this to my brain",
        "save to my brain", "save to brain", "save this to brain",
        "save this in my brain", "save in my brain", "save to obsidian",
        "add this to my project notes", "add to project notes",
        "add this to project notes", "remember this preference",
        "keep this information for future conversations",
        "keep this in mind", "store this in my brain", "store this in brain",
        "save this memory", "update my note", "update the note",
        "update my clanker project notes", "update project notes",
        "add a section to my note", "add a section about", "append to note",
        "change my preference", "correct this detail in my note"
    )
    memory_recall_keywords = (
        "what does my brain say", "search my brain", "search your brain", "search notes for",
        "search my notes", "do you remember", "what did we decide",
        "check my notes", "check your brain", "check your memory",
        "what are my preferences", "what is my preference", "what is my favorite",
        "what is my preferred", "my preference for", "my preferred",
        "recall what", "recall the", "recall", "what is saved in my brain",
        "what do you remember", "what do you know about", "what did i say about",
        "according to your brain", "according to your memory", "according to my brain",
        "in your brain", "in your memory", "in my brain", "from your brain",
        "from your memory", "from the brain", "from memory",
        "search vault", "search brain", "find in brain", "read vault note", "look up my notes",
        "look up in your brain", "look up in brain", "vault notes", "obsidian notes",
        "notes in obsidian", "brain notes", "my notes in obsidian", "browse the vault",
        "browse vault", "search the vault", "check the vault", "check vault"
    )

    is_memory_save = any(k in user_lower for k in memory_save_keywords)
    is_memory_recall_raw = (
        any(k in user_lower for k in memory_recall_keywords) or
        ("brain" in user_lower and any(q in user_lower for q in ("what", "how", "tell", "check", "find", "search", "show", "recall", "look up", "who", "browse", "read"))) or
        ("vault" in user_lower and any(q in user_lower for q in ("what", "how", "tell", "check", "find", "search", "show", "recall", "look up", "who", "browse", "read", "notes", "contain"))) or
        ("memory" in user_lower and any(q in user_lower for q in ("what do you remember", "what is stored", "recall", "from memory", "in memory")))
    ) and not is_memory_save

    # ── Shared V2 Execution-First Task Classification ───────────────────────
    task_classification = classify_task(
        user_prompt_only,
        has_active_ws=has_active_workspace,
        has_attached_docs=has_doc_context,
    )

    # ── Check for Inquiry vs Action vs Web Research ─────────────────────────
    # Distinguish general explanations, conceptual questions, and conversation from tool mandates.
    # IMPORTANT: Polite phrasing ("Can you build...", "Could you deploy...") must NOT downgrade
    # actionable CREATE/MODIFY/EXECUTE requests into passive inquiries.
    is_inquiry = (not task_classification.requires_execution) and any(
        user_lower.startswith(q) for q in (
            "what is", "what are", "what does", "what do", "why does", "why is", "why do",
            "why cant", "why can't", "why couldn't", "why could not", "why did", "why didn't", "why don't",
            "can you", "could you", "are you able to", "do you have access", "is it possible to",
            "how does", "how do", "how can", "how to", "how would", "explain", "tell me about",
            "teach me", "can you explain", "give me", "suggest", "brainstorm",
            "write a poem", "write a story", "write an essay", "who is", "who was",
            "compare", "difference between", "meaning of"
        )
    )

    # Web search triggers (broad autonomous detection)
    has_browsing_verb = any(v in user_lower for v in ("browse", "search", "look up", "lookup", "surf", "check", "find out", "google", "ddg"))
    has_browsing_target = any(t in user_lower for t in ("internet", "web", "online", "google", "ddg", "duckduckgo", "net"))
    is_explicit_browse = has_browsing_verb and has_browsing_target

    web_search_triggers = (
        "search the web", "search online", "browse the web", "browse the internet",
        "browse internet", "browse online", "search internet", "search the internet",
        "search duckduckgo", "search ddg", "search google", "look up online",
        "look up on the internet", "look up on the web", "google it", "google ",
        "find online", "find on the web", "latest news on", "latest news about",
        "recent updates on", "current weather", "what is the price of",
        "current price of", "who won the", "who is the current"
    )
    is_web_search_pure = (is_explicit_browse or any(k in user_lower for k in web_search_triggers)) and not is_memory_save
    is_dual_research = is_web_search_pure and is_memory_recall_raw
    is_web_search = is_web_search_pure and not is_dual_research
    is_memory_recall = is_memory_recall_raw and not is_dual_research

    # True workspace action keywords (requires active workspace and not an informational question)
    action_keywords = (
        "edit file", "modify file", "update file", "edit the", "modify the",
        "change the code", "fix the bug", "fix the error", "fix the issue",
        "fix this", "refactor", "implement feature", "implement the",
        "add a new function", "add a route", "add an endpoint", "add test",
        "run command", "run terminal", "run test", "run the tests", "run pytest",
        "run npm", "npm install", "pip install", "build project", "host project",
        "start server", "start the dev server", "host website", "preview website",
        "git commit", "git push", "git pull", "git status", "git diff",
        "write to file", "create a file", "delete file", "remove file",
        "write the file", "save to file"
    )
    inspect_keywords = (
        "inspect workspace", "inspect project", "list files", "show files",
        "what files are in this project", "project structure", "architecture of this project",
        "entry point of this project", "inspect this repo", "explore the workspace",
        "inspect repo", "show directory"
    )

    is_host_request = has_active_workspace and not has_doc_context and any(k in user_lower for k in ("host the project", "preview the project", "host project", "serve project", "start server", "run dev", "start website", "host website", "launch site", "preview site"))
    is_action_request = has_active_workspace and not has_doc_context and not is_inquiry and not is_memory_save and not is_memory_recall and not is_web_search and (
        any(k in user_lower for k in action_keywords)
        or (task_classification.requires_execution and not task_classification.is_automation and not task_classification.is_memory)
    )
    is_inspect_request = has_active_workspace and not has_doc_context and not is_inquiry and not is_memory_recall and not is_web_search and any(k in user_lower for k in inspect_keywords)
    is_retry = any(k in user_lower for k in ("try again", "retry", "repeat", "redo", "again", "fix", "still", "not working", "fails", "failed", "error"))

    # Smart model selection:
    # If no model specified by caller, use specialized coder model for code modification / workspace action,
    # and versatile general model (qwen3:8b) for conversation, inquiries, and browsing.
    if not model:
        if has_active_workspace and is_action_request:
            model = settings.OLLAMA_CODER_MODEL or settings.OLLAMA_MODEL
        else:
            model = settings.OLLAMA_MODEL

    if is_retry and ollama_messages and ollama_messages[-1]["role"] == "user":
        anti_repeat_note = (
            "\n\n[ANTI-REPETITION MANDATE: The user is retrying or indicating that the previous response did not work. "
            "DO NOT repeat your previous response, command, or explanation. "
            "Change your strategy, identify the root cause, and take a direct, new approach.]"
        )
        ollama_messages[-1]["content"] += anti_repeat_note

    if is_dual_research and ollama_messages and ollama_messages[-1]["role"] == "user":
        dual_directive = (
            f"\n\n[AUTONOMOUS DUAL RESEARCH & MEMORY PROTOCOL:\n"
            f"The user has instructed you to consult BOTH the live web and your Obsidian Brain for: '{user_prompt_only}'.\n"
            "You MUST execute research across both sources:\n"
            "1. Search the Obsidian Brain using <TOOL_CALL>{\"tool\": \"search_vault\", \"args\": {\"query\": \"...\"}}</TOOL_CALL>.\n"
            "2. Search the live web using <TOOL_CALL>{\"tool\": \"web_search\", \"args\": {\"query\": \"...\"}}</TOOL_CALL>.\n"
            "Execute your first tool call now without refusal. Output your <TOOL_CALL> now.]"
        )
        ollama_messages[-1]["content"] += dual_directive
    elif is_web_search and ollama_messages and ollama_messages[-1]["role"] == "user":
        search_directive = (
            f"\n\n[AUTONOMOUS WEB RESEARCH PROTOCOL:\n"
            f"The user has instructed you to browse or search the live web for: '{user_prompt_only}'.\n"
            "You MUST autonomously execute the search on your first turn using <TOOL_CALL>{\"tool\": \"web_search\", \"args\": {\"query\": \"...\"}}</TOOL_CALL>.\n"
            "Formulate a high-relevance search query matching the user's intent. Do not give excuses or refuse.\n"
            "Output your <TOOL_CALL> now.]"
        )
        ollama_messages[-1]["content"] += search_directive
    elif is_memory_save and ollama_messages and ollama_messages[-1]["role"] == "user":
        memory_directive = (
            f"\n\n[MANDATORY OBSIDIAN BRAIN MEMORY PROTOCOL:\n"
            f"The user has made an explicit long-term memory request: '{user_prompt_only}'.\n"
            "You MUST use the Obsidian Brain tools to execute this immediately on your first turn:\n"
            "1. Search for existing relevant notes using <TOOL_CALL>{\"tool\": \"search_vault\", \"args\": {\"query\": \"...\"}}</TOOL_CALL>.\n"
            "2. If an appropriate note exists (e.g. project notes in '04 - Projects' or user preferences in '03 - Memory'), update or append to it using `update_vault_note` or `append_vault_note`.\n"
            "3. If no appropriate note exists, create one in the appropriate folder ('03 - Memory', '04 - Projects', '05 - Knowledge', etc.) using `create_vault_note`.\n"
            "4. Never say you remembered something without executing the tool.\n"
            "Output your <TOOL_CALL> now.]"
        )
        ollama_messages[-1]["content"] += memory_directive
    elif is_memory_recall and ollama_messages and ollama_messages[-1]["role"] == "user":
        recall_directive = (
            f"\n\n[MANDATORY OBSIDIAN BRAIN RECALL PROTOCOL:\n"
            f"The user is asking about previously stored information: '{user_prompt_only}'.\n"
            "1. Search the Obsidian Brain using <TOOL_CALL>{\"tool\": \"search_vault\", \"args\": {\"query\": \"...\"}}</TOOL_CALL> or read the relevant note using `read_vault_note`.\n"
            "2. Ground your response strictly on what you retrieve from the Obsidian Brain.\n"
            "3. If the information is not found in the vault, state honestly that the Brain does not contain it. Never invent or hallucinate memories.\n"
            "Output your <TOOL_CALL> now.]"
        )
        ollama_messages[-1]["content"] += recall_directive
    elif is_host_request and ollama_messages and ollama_messages[-1]["role"] == "user":
        host_directive = (
            "\n\n[HOSTING DIRECTIVE: The user wants to host and preview this project locally. "
            "Call <TOOL_CALL>{\"tool\": \"host_project\", \"args\": {}}</TOOL_CALL> right now to start the local dev or preview server. "
            "DO NOT claim the project is hosted without executing the host_project tool.]"
        )
        ollama_messages[-1]["content"] += host_directive
    elif is_action_request and ollama_messages and ollama_messages[-1]["role"] == "user":
        from app.services.integration_manager import integration_manager
        current_eng = integration_manager.get_active_engine()
        if current_eng == "mini-swe":
            engine_call = '<TOOL_CALL>{"tool": "delegate_to_mini_swe", "args": {"instruction": "..."}}</TOOL_CALL>'
            engine_desc = "delegate to mini-SWE-agent"
        else:
            engine_call = '<TOOL_CALL>{"tool": "delegate_to_codex", "args": {"instruction": "..."}}</TOOL_CALL>'
            engine_desc = "delegate to Codex CLI"

        action_directive = (
            "\n\n" + build_execution_directive(
                task_classification,
                workspace_path=str(active_ws) if active_ws else None,
            ) + "\n"
            f"1. For multi-file engineering, refactoring, or automated coding tasks, {engine_desc}: {engine_call}\n"
            "2. Or inspect and apply surgical file modifications: <TOOL_CALL>{\"tool\": \"edit_workspace_file\", \"args\": {\"file_path\": \"...\", \"target_text\": \"...\", \"replacement_text\": \"...\"}}</TOOL_CALL>\n"
            "3. Verify changes with terminal commands or tests: <TOOL_CALL>{\"tool\": \"run_terminal_command\", \"args\": {\"command\": \"...\"}}</TOOL_CALL>\n"
            "Output your <TOOL_CALL> now.]"
        )
        ollama_messages[-1]["content"] += action_directive
    elif is_inspect_request and ollama_messages and ollama_messages[-1]["role"] == "user":
        inspect_directive = (
            "\n\n[WORKSPACE INSPECTION DIRECTIVE:\n"
            "Ground your answer strictly in the real workspace. "
            "On your first turn, inspect the project using <TOOL_CALL>{\"tool\": \"list_workspace_files\", \"args\": {}}</TOOL_CALL> "
            "or <TOOL_CALL>{\"tool\": \"read_workspace_file\", \"args\": {\"file_path\": \"...\"}}</TOOL_CALL>.\n"
            "Only answer after observing real workspace contents.]"
        )
        ollama_messages[-1]["content"] += inspect_directive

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
        agent_svc = _get_model_service(model)
        try:
            async for chunk_type, chunk in agent_svc.chat_stream(model, agent1_messages):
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
            peer_critique = await agent_svc.chat_complete(model, critic_messages)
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
            async for c_type, c_chunk in agent_svc.chat_stream(model, consensus_messages):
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

    MAX_TOOL_TURNS = 6
    current_messages = list(ollama_messages)
    accumulated_content = ""
    executed_tools_history = []
    consecutive_failing_signatures = {}

    def _is_tool_failure(res: Any) -> bool:
        if not isinstance(res, dict):
            return False
        if res.get("error"):
            return True
        if res.get("success") is False:
            return True
        if res.get("exit_code") is not None and res.get("exit_code") != 0:
            return True
        return False

    import time
    for turn_idx in range(MAX_TOOL_TURNS):
        full_response = ""
        is_tool_mode = False
        buffered_content = ""
        yielded_turn_content = ""
        turn_start_time = time.time()
        first_token_time = None

        chat_svc = _get_model_service(model)
        try:
            async for chunk_type, chunk in chat_svc.chat_stream(model, current_messages):
                if first_token_time is None:
                    first_token_time = time.time()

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

                # Buffer ambiguous trailing characters strictly matching prospective tool prefixes
                tail = (buffered_content + chunk)
                is_potential_tool = (
                    any(tail.endswith(m) for m in ("<", "<T", "<TO", "<TOO", "<TOOL", "<TOOL_", "<TOOL_C", "<TOOL_CA", "<TOOL_CAL", "<TOOL_CALL", '{"tool', '{"tool":'))
                    and len(buffered_content) < 30
                )
                if is_potential_tool:
                    buffered_content += chunk
                    continue

                # Flush buffered characters if it's safe conversational text
                to_send = buffered_content + chunk
                buffered_content = ""
                yielded_turn_content += to_send
                yield ("content", to_send)

        except OllamaError as e:
            error_msg = f"⚠️ {e}"
            conversation_service.add_message(db, conversation_id, "assistant", error_msg)
            yield ("content", f"\n\n{error_msg}")
            return

        # Flush remaining buffer if not in tool mode
        if buffered_content and not is_tool_mode:
            yield ("content", buffered_content)
            yielded_turn_content += buffered_content
            buffered_content = ""

        accumulated_content += yielded_turn_content

        # Check for tool calls in the response
        tool_calls = extract_tool_calls(full_response)
        if not tool_calls:
            # Turn 0 enforcement: If user requested an action, inspection, memory operation, or web search, mandate tool use.
            # Also catch passive tutorial replies ("First, create...", "Step 1: ...") for actionable requests.
            passive_tutorial_detected = (
                task_classification.requires_execution
                and not task_classification.is_automation
                and looks_like_passive_tutorial(full_response)
            )
            if turn_idx == 0 and (is_action_request or is_inspect_request or is_memory_save or is_memory_recall or is_web_search or is_dual_research or passive_tutorial_detected):
                logger.info("Task requiring tool execution detected on turn 0 without tool calls. Enforcing tool execution.")
                yield ("thinking", "Executing autonomous action...\n")
                # Clear premature conversational text so it does not pollute the final response or prompt history
                accumulated_content = ""
                enforcement_msg = ""
                if is_dual_research:
                    enforcement_msg = (
                        f"\n\n[SYSTEM MANDATE: Execute research across BOTH the Obsidian Brain and live web for: '{user_prompt_only}'. "
                        "Call <TOOL_CALL>{\"tool\": \"search_vault\", \"args\": {\"query\": \"...\"}}</TOOL_CALL> or "
                        "<TOOL_CALL>{\"tool\": \"web_search\", \"args\": {\"query\": \"...\"}}</TOOL_CALL> now. Do not output text before executing.]"
                    )
                elif is_web_search:
                    enforcement_msg = (
                        f"\n\n[SYSTEM MANDATE: Execute web search immediately for: '{user_prompt_only}'. "
                        "Call <TOOL_CALL>{\"tool\": \"web_search\", \"args\": {\"query\": \"...\"}}</TOOL_CALL> now. Do not output text before executing.]"
                    )
                elif is_memory_save:
                    enforcement_msg = (
                        f"\n\n[SYSTEM MANDATE: Execute real tools to save or update memory for: '{user_prompt_only}'. "
                        "Search for existing notes first: <TOOL_CALL>{\"tool\": \"search_vault\", \"args\": {\"query\": \"...\"}}</TOOL_CALL> "
                        "or create/update directly with `create_vault_note`, `append_vault_note`, or `update_vault_note`. "
                        "Output your <TOOL_CALL> now.]"
                    )
                elif is_memory_recall:
                    enforcement_msg = (
                        f"\n\n[SYSTEM MANDATE: Search or read the Obsidian Brain for: '{user_prompt_only}'. "
                        "Call <TOOL_CALL>{\"tool\": \"search_vault\", \"args\": {\"query\": \"...\"}}</TOOL_CALL> or `read_vault_note` now.]"
                    )
                elif is_action_request or passive_tutorial_detected:
                    enforcement_msg = (
                        f"\n\n[SYSTEM MANDATE: Do NOT respond with a tutorial or instructions. "
                        f"Execute real tools to perform this action for: '{user_prompt_only}'. "
                        "If you need to inspect an existing file, call <TOOL_CALL>{\"tool\": \"read_workspace_file\", \"args\": {\"file_path\": \"...\"}}</TOOL_CALL>. "
                        "If you are modifying a file, call <TOOL_CALL>{\"tool\": \"edit_workspace_file\", \"args\": {\"file_path\": \"...\", \"target_text\": \"...\", \"replacement_text\": \"...\"}}</TOOL_CALL>. "
                        "Output your <TOOL_CALL> now.]"
                    )
                else:
                    enforcement_msg = (
                        f"\n\n[SYSTEM MANDATE: Inspect the actual workspace files before explaining the project. "
                        "Call <TOOL_CALL>{\"tool\": \"list_workspace_files\", \"args\": {}}</TOOL_CALL> or `read_workspace_file` now.]"
                    )
                current_messages[-1]["content"] += enforcement_msg
                continue

            # Turn > 0: If there was a tool failure or an action request where no edit has succeeded yet:
            has_failed_cmd = any(not t.get("success") for t in executed_tools_history)
            has_succeeded_edit = any(t.get("tool") in ("edit_workspace_file", "write_workspace_file") and t.get("success") for t in executed_tools_history)

            if turn_idx < 3 and (has_failed_cmd or (is_action_request and not has_succeeded_edit)):
                plan_markers = ("TOOL_CALL", "edit_workspace_file", "read_workspace_file", "run_terminal_command")
                if any(m in full_response for m in plan_markers):
                    logger.info(f"Turn {turn_idx}: Unresolved task/failure detected with unexecuted plan. Enforcing tool execution.")
                    yield ("thinking", "Enforcing tool execution...\n")
                    current_messages.append({"role": "assistant", "content": full_response})
                    current_messages.append({
                        "role": "user",
                        "content": (
                            "[SYSTEM ENFORCEMENT: You described a tool operation, but did not execute it. "
                            "You must invoke the actual tool using a valid <TOOL_CALL> tag. "
                            "Output your tool call now: <TOOL_CALL>{\"tool\": \"...\", \"args\": {...}}</TOOL_CALL>.]"
                        )
                    })
                    continue

            # Model output final text without further tool calls
            break

        # Execute all extracted tool calls with explicit execution IDs and lifecycle tracking
        tool_results = []
        any_turn_failure = False

        for i, call in enumerate(tool_calls):
            tool_name = call.get("tool", "")
            tool_args = call.get("args", {})
            call_id = f"call_t{turn_idx}_{i}_{tool_name}"

            # Loop / repeated action detection for failing operations
            call_sig = f"{tool_name}:{json.dumps(tool_args, sort_keys=True)}"
            if call_sig in consecutive_failing_signatures and consecutive_failing_signatures[call_sig] >= 2:
                yield ("thinking", f"⚠️ Loop detected: skipping repeated failing action `{tool_name}`...\n")
                loop_result = {
                    "error": (
                        f"Repeated failing tool call blocked. '{tool_name}' has already failed repeatedly with these exact arguments. "
                        "Stop repeating this identical command. Diagnose the root cause, inspect files, adapt your strategy, or report the blocker."
                    ),
                    "success": False,
                }
                tool_results.append({"call_id": call_id, "tool": tool_name, "success": False, "result": loop_result})
                any_turn_failure = True
                continue

            if tool_name == "web_search":
                q = tool_args.get("query", "")
                yield ("thinking", f"Searching the web for: \"{q}\"...\n")
            elif tool_name == "delegate_to_codex":
                ins = tool_args.get("instruction", "")
                yield ("thinking", f"⚡ Codex CLI: delegating engineering task: \"{ins[:60]}...\"\n")
            elif tool_name == "delegate_to_mini_swe":
                ins = tool_args.get("instruction", "")
                yield ("thinking", f"⚡ mini-SWE-agent: delegating autonomous coding task: \"{ins[:60]}...\"\n")
            elif tool_name == "read_webpage":
                u = tool_args.get("url", "")
                yield ("thinking", f"Reading webpage: {u[:60]}...\n")
            elif tool_name in ("run_workspace_command", "run_terminal_command", "execute_terminal_command", "run_command", "execute_command"):
                c = tool_args.get("command", "")
                yield ("thinking", f"💻 Terminal: executing `{c}`...\n")
            elif tool_name in ("read_workspace_file", "read_file"):
                fp = tool_args.get("file_path") or tool_args.get("path", "")
                yield ("thinking", f"📖 Reading file: {fp}...\n")
            elif tool_name in ("search_workspace_code", "search_files"):
                sq = tool_args.get("query", "")
                yield ("thinking", f"🔍 Searching code: \"{sq}\"...\n")
            elif tool_name in ("edit_workspace_file", "write_workspace_file"):
                fp = tool_args.get("file_path", "")
                yield ("thinking", f"✏️ Modifying workspace file: {fp}...\n")
            elif tool_name == "host_project":
                yield ("thinking", "🚀 Hosting project locally...\n")
            elif tool_name == "search_reference_library":
                q = tool_args.get("query", "")
                yield ("thinking", f"📚 Searching Reference Library for architectural patterns: \"{q}\"...\n")
            elif tool_name == "intake_reference_repository":
                u = tool_args.get("url", "")
                yield ("thinking", f"📥 Cloning reference repository into E:\\AI\\references: {u}...\n")
            elif tool_name == "read_reference_file":
                rf = tool_args.get("rel_path", "")
                yield ("thinking", f"🔍 Inspecting reference source pattern: {rf}...\n")
            elif tool_name in ("search_vault", "search_brain"):
                q = tool_args.get("query", "")
                yield ("thinking", f"🧠 Searching Obsidian Brain for: \"{q}\"...\n")
            elif tool_name in ("read_vault_note", "read_brain_note"):
                p = tool_args.get("note_path") or tool_args.get("path") or tool_args.get("title", "")
                yield ("thinking", f"📖 Reading Brain note: {p}...\n")
            elif tool_name in ("create_vault_note", "save_vault_memory", "write_note", "create_note", "save_memory"):
                t = tool_args.get("title", "")
                yield ("thinking", f"💾 Storing memory into Obsidian Brain: {t}...\n")
            elif tool_name in ("append_vault_note", "append_note"):
                p = tool_args.get("note_path") or tool_args.get("title", "")
                yield ("thinking", f"📝 Appending to Brain note: {p}...\n")
            elif tool_name in ("update_vault_note", "update_note", "edit_vault_note"):
                p = tool_args.get("note_path") or tool_args.get("title", "")
                yield ("thinking", f"✏️ Updating Brain note: {p}...\n")
            else:
                yield ("thinking", f"Executing directive: {tool_name}...\n")

            logger.info(f"[{call_id}] Executing tool: {tool_name} args={tool_args}")
            result = registry.execute(tool_name, tool_args, db)
            is_fail = _is_tool_failure(result)

            if is_fail:
                any_turn_failure = True
                consecutive_failing_signatures[call_sig] = consecutive_failing_signatures.get(call_sig, 0) + 1
            else:
                # Reset failing count if file was edited or command succeeded
                if tool_name in ("edit_workspace_file", "write_workspace_file", "create_vault_note", "save_vault_memory", "append_vault_note", "update_vault_note"):
                    consecutive_failing_signatures.clear()
                elif call_sig in consecutive_failing_signatures:
                    consecutive_failing_signatures.pop(call_sig, None)

            tool_results.append({
                "call_id": call_id,
                "tool": tool_name,
                "success": not is_fail,
                "result": result,
            })
            executed_tools_history.append({
                "call_id": call_id,
                "tool": tool_name,
                "args": tool_args,
                "success": not is_fail,
            })

        tool_result_text = json.dumps(tool_results, indent=2)

        has_vault_write = any(c.get("tool") in ("create_vault_note", "save_vault_memory", "append_vault_note", "update_vault_note", "write_note", "create_note", "save_memory", "append_note", "update_note", "edit_vault_note") for c in tool_calls)
        has_vault_read = any(c.get("tool") in ("read_vault_note", "read_brain_note") for c in tool_calls)
        has_vault_search = any(c.get("tool") in ("search_vault", "search_brain") for c in tool_calls)
        has_inspection = any(c.get("tool") in ("read_workspace_file", "list_workspace_files", "search_workspace_code") for c in tool_calls)
        has_edit = any(c.get("tool") in ("edit_workspace_file", "write_workspace_file") for c in tool_calls)
        has_cmd = any(c.get("tool") in ("run_workspace_command", "run_terminal_command", "execute_terminal_command", "run_command", "execute_command", "host_project") for c in tool_calls)
        has_research = any(c.get("tool") in ("web_search", "read_webpage") for c in tool_calls)

        # ── Claude-Code-Style Feedback Orchestration ─────────────────────────
        if any_turn_failure:
            follow_up_instruction = (
                f"[System: One or more tool operations failed.\n"
                f"Execution Results:\n{tool_result_text}\n\n"
                f"Adaptive Recovery Protocol for request: '{user_prompt_only}':\n"
                "1. Read the error output and identify the root cause.\n"
                "2. If target_text was not found in a note, do NOT retry update_vault_note. Instead, call `append_vault_note` or create a new note with `create_vault_note` in '03 - Memory'.\n"
                "3. Apply the fix immediately (e.g. check note path, syntax, target text).\n"
                "4. If a write was blocked due to read-only permissions (00 - Core, 01 - Personality, 02 - Tools), report the restriction honestly.\n"
                "5. Do NOT repeat the identical failing command without adapting your arguments.\n"
                "Output a valid <TOOL_CALL> to execute your recovery step now, or explain the blocker.]"
            )
        elif has_vault_write:
            follow_up_instruction = (
                f"[System: Obsidian Brain note saved/updated successfully:\n{tool_result_text}\n\n"
                "Memory Confirmation Protocol:\n"
                "Deliver your final confirmation to the user:\n"
                "1. Confirm clearly what specific fact, preference, or detail was saved or updated.\n"
                "2. Explicitly identify the note title and relative vault path (e.g., '03 - Memory/Preferences.md' or '04 - Projects/...').\n"
                "3. Keep your tone sharp, casual, and capable as Clanker. Do NOT output raw JSON or tool tags.]"
            )
        elif has_vault_read:
            if is_memory_save:
                follow_up_instruction = (
                    f"[System: Brain note read completed:\n{tool_result_text}\n\n"
                    "Now apply your update to the note using `update_vault_note` (for surgical replacement) or `append_vault_note` (to add a new entry/section).\n"
                    "Output your tool call now.]"
                )
            else:
                follow_up_instruction = (
                    f"[System: Brain note read completed:\n{tool_result_text}\n\n"
                    "Recall Protocol:\n"
                    "Synthesize and answer the user's question directly, accurately, and thoroughly using the retrieved note content above.\n"
                    "- Ground your response strictly in the retrieved facts.\n"
                    "- Include relevant context and details from the note.\n"
                    "- Do NOT output raw JSON or tool tags.]"
                )
        elif has_vault_search:
            search_calls = [r for r in tool_results if r.get("tool") in ("search_vault", "search_brain")]
            found_notes = []
            for sc in search_calls:
                res_obj = sc.get("result", {})
                if isinstance(res_obj, dict):
                    found_notes.extend(res_obj.get("notes", []))

            has_executed_web = any(t.get("tool") in ("web_search", "read_webpage") for t in executed_tools_history)

            if is_dual_research and not has_executed_web:
                follow_up_instruction = (
                    f"[System: Obsidian Brain search completed:\n{tool_result_text}\n\n"
                    f"Now execute the second part of the user's dual request: search the live web for '{user_prompt_only}'.\n"
                    "Call <TOOL_CALL>{\"tool\": \"web_search\", \"args\": {\"query\": \"...\"}}</TOOL_CALL> now.]"
                )
            elif is_memory_save:
                if found_notes:
                    best_title = found_notes[0].get("title", "")
                    follow_up_instruction = (
                        f"[System: Brain search completed with {len(found_notes)} matches:\n{tool_result_text}\n\n"
                        f"If appending to an existing note, call `append_vault_note(note_path='{best_title}', content='...')`.\n"
                        f"If storing a new preference or fact, create a note with `create_vault_note` in '03 - Memory' (e.g. title='User Preferences' or title='Testing Preferences').\n"
                        "Note: Only use `update_vault_note` if you know the exact target_text already in the note.\n"
                        "Output your tool call now.]"
                    )
                else:
                    follow_up_instruction = (
                        f"[System: Brain search completed (no existing note found):\n{tool_result_text}\n\n"
                        "Create a new note now using `create_vault_note` in '03 - Memory' (for user preferences/facts) or '04 - Projects' (for project notes).\n"
                        "Output your tool call now.]"
                    )
            else:
                if found_notes:
                    best_note = found_notes[0]
                    best_title = best_note.get("title", "")
                    follow_up_instruction = (
                        f"[System: Brain search completed with {len(found_notes)} matching notes:\n{tool_result_text}\n\n"
                        f"Note '{best_title}' was found. If you need its full content to answer the user's specific question, call `read_vault_note` now:\n"
                        f"<TOOL_CALL>{{\"tool\": \"read_vault_note\", \"args\": {{\"note_path\": \"{best_title}\"}}}}</TOOL_CALL>\n"
                        "Otherwise, synthesize your answer directly from the search result snippet above. Do NOT output raw JSON.]"
                    )
                else:
                    follow_up_instruction = (
                        f"[System: Brain search completed (no matching notes found):\n{tool_result_text}\n\n"
                        "State honestly to the user that no notes matching this query were found in your persistent memory.\n"
                        "Do NOT hallucinate or invent memories.]"
                    )
        elif has_inspection:
            if is_action_request:
                follow_up_instruction = (
                    f"[System: Workspace inspection completed:\n{tool_result_text}\n\n"
                    f"ACTION MANDATE FOR REQUEST: '{user_prompt_only}'\n"
                    "Now that you have inspected the real project files, apply your modification immediately using edit_workspace_file (or write_workspace_file).\n"
                    "- Target the exact existing lines discovered during inspection.\n"
                    "- Do NOT ask for user clarification or output conversational text.\n"
                    "- Output your <TOOL_CALL> now.]"
                )
            else:
                follow_up_instruction = (
                    f"[System: Workspace inspection completed:\n{tool_result_text}\n\n"
                    "Now provide your detailed, factual explanation of the project structure, technologies, entry point, and UI based strictly on the inspected workspace data above.\n"
                    "- Ground your answer in the real files observed.\n"
                    "- Do NOT output raw tool tags in your final answer.]"
                )
        elif has_edit:
            edited_files = [str(c.get("args", {}).get("file_path", "")).lower() for c in tool_calls]
            has_py = any(p.endswith(".py") for p in edited_files)
            has_web = any(p.endswith((".html", ".htm", ".css", ".js", ".jsx", ".tsx", ".vue")) for p in edited_files)
            has_tests_dir = bool(active_ws and (active_ws / "tests").exists())

            if has_py and has_tests_dir:
                follow_up_instruction = (
                    f"[System: Code modification applied successfully:\n{tool_result_text}\n\n"
                    "Verification & Summary:\n"
                    "You may verify changes by running tests using `run_terminal_command`, "
                    "or provide a clear summary of modifications made, verification status, and helpful next steps.\n"
                    "Do NOT output raw JSON.]"
                )
            elif has_web and is_host_request:
                follow_up_instruction = (
                    f"[System: File modification applied successfully:\n{tool_result_text}\n\n"
                    "Host the project locally to verify changes by calling:\n"
                    "<TOOL_CALL>{\"tool\": \"host_project\", \"args\": {}}</TOOL_CALL>\n"
                    "Output this tool call now.]"
                )
            else:
                follow_up_instruction = (
                    f"[System: File modification applied successfully:\n{tool_result_text}\n\n"
                    "Work complete. Deliver your final confirmation to the user:\n"
                    "- 📝 Changes Applied: Exact files modified and what was added/changed.\n"
                    "- Verification status or testing instructions.\n"
                    "- 2-3 thoughtful suggestions or enhancements.\n"
                    "- Do NOT output raw JSON.]"
                )
        elif has_cmd:
            follow_up_instruction = (
                f"[System: Terminal / Project execution completed:\n{tool_result_text}\n\n"
                "Final Reporting Protocol:\n"
                "Deliver your finalized response following this structure:\n"
                "1. Direct confirmation of completed actions and output.\n"
                "2. 📝 Changes Applied: Summary of files created or modified and logic changed (if applicable).\n"
                "3. Command output, exit status, and next steps.\n"
                "Keep your tone sharp, casual, and capable. Do NOT output raw JSON or tool tags.]"
            )
        elif has_research:
            has_executed_vault = any(t.get("tool") in ("search_vault", "read_vault_note", "search_brain", "read_brain_note") for t in executed_tools_history)

            if is_dual_research and not has_executed_vault:
                follow_up_instruction = (
                    f"[System: Web research results:\n{tool_result_text}\n\n"
                    f"Now execute the second part of the user's dual request: search your Obsidian Brain for '{user_prompt_only}'.\n"
                    "Call <TOOL_CALL>{\"tool\": \"search_vault\", \"args\": {\"query\": \"...\"}}</TOOL_CALL> now.]"
                )
            else:
                follow_up_instruction = (
                    f"[System: Research results:\n{tool_result_text}\n\n"
                    f"User request: '{user_prompt_only}'\n"
                    "Synthesize and answer the user's inquiry thoroughly, accurately, and clearly using the research results.\n"
                    "- Provide clickable markdown links for all cited web sources in the format [Source Title](URL).\n"
                    "- Ground any Obsidian Brain facts strictly on the retrieved note content.\n"
                    "- If the user asked you to adopt a role (e.g. coach, advisor, therapist, sounding board), deliver the response fully in character using the research and your TARS/Supportive personality.\n"
                    "- NEVER give generic corporate AI disclaimers (e.g. 'as an AI, I am not a therapist').\n"
                    "- If you need full text from any of the result URLs to provide a complete answer, invoke `read_webpage`.\n"
                    "- Do NOT output raw JSON in your final response.]"
                )
        else:
            follow_up_instruction = (
                f"[System: Tool execution results:\n{tool_result_text}\n\n"
                "Now reply directly to the user as Clanker. Keep it natural, casual, and concise. "
                "Confirm what was done. Do NOT output raw JSON.]"
            )

        current_messages.append({"role": "assistant", "content": full_response})
        current_messages.append({"role": "user", "content": follow_up_instruction})

    clean_final = strip_tool_calls(accumulated_content).strip()
    if is_action_request and not any(t.get("tool") in ("edit_workspace_file", "write_workspace_file") and t.get("success") for t in executed_tools_history):
        if "modified" in clean_final.lower() or "updated" in clean_final.lower() or "created" in clean_final.lower():
            clean_final = (clean_final + "\n\n*(Notice: No workspace files were modified during this execution turn.)*").strip()
    if is_memory_save and not any(t.get("tool") in ("create_vault_note", "save_vault_memory", "append_vault_note", "update_vault_note", "write_note", "create_note", "save_memory", "append_note", "update_note", "edit_vault_note") and t.get("success") for t in executed_tools_history):
        if any(w in clean_final.lower() for w in ("remembered", "saved", "stored", "added to your brain", "noted")):
            clean_final = (clean_final + "\n\n*(Notice: No Brain note was saved or modified during this execution turn.)*").strip()
    clean_final = clean_final or "Task complete."
    conversation_service.add_message(db, conversation_id, "assistant", clean_final)

    # ── Brain & Session Synchronization Hook ──────────────────────────────────
    if executed_tools_history:
        try:
            from app.services.brain_lifecycle_service import brain_lifecycle_service
            mod_files = [
                t.get("args", {}).get("file_path", "")
                for t in executed_tools_history
                if t.get("tool") in ("edit_workspace_file", "write_workspace_file")
            ]
            mod_files = [f for f in mod_files if f]
            brain_lifecycle_service.on_task_completed(
                task_id=f"chat_{conversation_id}_{len(all_messages) if 'all_messages' in locals() else 1}",
                summary=clean_final[:200],
                files_modified=mod_files,
                db=db,
                conversation_id=conversation_id,
            )
        except Exception as e:
            logger.debug(f"Brain post-turn synchronization skipped: {e}")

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

        title_svc = _get_model_service(model)
        try:
            raw = await title_svc.chat_complete(
                model,
                titling_messages,
                options={"num_predict": 16, "temperature": 0.2},
                think=False,
            )
        except TypeError:
            raw = await title_svc.chat_complete(
                model,
                titling_messages,
                options={"num_predict": 16, "temperature": 0.2},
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
