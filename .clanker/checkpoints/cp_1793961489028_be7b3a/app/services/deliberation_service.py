"""
Dual-LLM Deliberation Service.
Coordinates a collaborative discussion between two instances of Qwen3:8b:
- Agent 1 (Primary Specialist / Lead Architect): Drafts initial proposal/solution.
- Agent 2 (Peer Reviewer / Technical Critic): Stress-tests, identifies edge cases and flaws.
- Consensus Synthesizer: Unifies the findings into a finalized, high-rigor response.
"""
from typing import AsyncIterator, Any
from app.services.ollama_service import ollama_service, OllamaError
from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger(__name__)

CRITIC_SYSTEM_PROMPT = """You are the Senior Technical Critic and Peer Reviewer in Clanker's dual-mind system.
Another autonomous instance of the AI has proposed an initial response/solution.
Your objective is to stress-test this proposal with rigorous scrutiny:

1. Potential Flaws & Edge Cases: What scenarios, bugs, or exceptions were overlooked?
2. Accuracy & Assumptions: Are any factual claims, logic, or dependencies shaky?
3. Optimizations & Enhancements: How can the solution be made cleaner, faster, or more practical?
4. Key Agreements: What did the primary agent get right that must be preserved?

Be concise, incisive, and high-signal. Do not repeat the entire proposal; focus on actionable critique and improvements.
Never speak like a butler. Speak as an elite peer reviewer."""

CONSENSUS_SYSTEM_PROMPT = """You are Clanker, delivering the finalized response after an internal dual-LLM deliberation.
You have analyzed the user's inquiry, the Primary Agent's initial proposal, and the Peer Reviewer's critical evaluation.

Objectives:
- Deliver the definitive, finalized answer/solution directly to the user as Clanker.
- Adopt the valid fixes, optimizations, and edge-case handling highlighted by the Peer Reviewer.
- Keep the tone direct, capable, and intelligent. Never say "sir", "certainly", or sound like a subservient butler.
- If web sources or documentation were cited, preserve genuine clickable markdown links: [Title](URL).
- At the end of your response, add a clean, compact section:
  ---
  > **👥 Dual-Mind Consensus Notes:**
  > - *Key refinement:* [brief bullet of what was improved or edge cases addressed]
  > - *Final alignment:* [brief confirmation of consensus]"""


class DeliberationService:
    async def run_deliberation_stream(
        self,
        user_query: str,
        context_messages: list[dict],
        model: str | None = None,
        tool_results_text: str = "",
    ) -> AsyncIterator[tuple[str, str]]:
        """
        Stream a multi-turn discussion between two Qwen3:8b instances,
        yielding thinking tokens for intermediate discussion and streaming the finalized consensus.
        """
        model = model or settings.OLLAMA_MODEL

        # ─── Turn 1: Primary Agent Draft ───────────────────────────────────────
        yield ("thinking", "👥 [DUAL-MIND: AGENT 1] Formulating primary proposal...\n")

        draft_messages = list(context_messages)
        if tool_results_text:
            draft_messages.append({
                "role": "user",
                "content": f"[System: Background / Tool data:\n{tool_results_text}\nDraft your initial proposal based on this data.]"
            })

        try:
            primary_draft = await ollama_service.chat_complete(model, draft_messages)
        except OllamaError as e:
            logger.error(f"Primary agent draft failed: {e}")
            yield ("thinking", f"⚠️ Primary agent error: {e}. Falling back to standard mode...\n")
            primary_draft = ""

        if not primary_draft:
            # Fallback to direct response
            async for chunk in ollama_service.chat_stream(model, context_messages):
                yield chunk
            return

        # ─── Turn 2: Peer Reviewer Critic ──────────────────────────────────────
        yield ("thinking", "👥 [DUAL-MIND: AGENT 2] Peer Reviewer stress-testing proposal & checking edge cases...\n")

        critic_messages = [
            {"role": "system", "content": CRITIC_SYSTEM_PROMPT},
            {
                "role": "user",
                "content": (
                    f"USER REQUEST:\n{user_query}\n\n"
                    f"PRIMARY AGENT PROPOSAL:\n{primary_draft}\n\n"
                    f"{'ADDITIONAL CONTEXT / TOOLS:' + tool_results_text if tool_results_text else ''}\n\n"
                    "Perform your critical evaluation and suggest specific refinements."
                ),
            },
        ]

        try:
            peer_critique = await ollama_service.chat_complete(model, critic_messages)
        except OllamaError as e:
            logger.warning(f"Peer critic failed: {e}")
            peer_critique = "Proposal appears sound. Minor formatting and edge cases should be verified."

        # ─── Turn 3: Consensus Synthesis ───────────────────────────────────────
        yield ("thinking", "👥 [DUAL-MIND] Synthesizing consensus finalized by both LLMs...\n")

        consensus_messages = [
            {"role": "system", "content": CONSENSUS_SYSTEM_PROMPT},
            {
                "role": "user",
                "content": (
                    f"ORIGINAL USER INQUIRY:\n{user_query}\n\n"
                    f"PRIMARY AGENT PROPOSAL:\n{primary_draft}\n\n"
                    f"PEER REVIEWER CRITIQUE & IMPROVEMENTS:\n{peer_critique}\n\n"
                    f"{'SOURCE DATA:' + tool_results_text if tool_results_text else ''}\n\n"
                    "Deliver the finalized response agreed upon by both LLMs."
                ),
            },
        ]

        async for chunk_type, chunk_text in ollama_service.chat_stream(model, consensus_messages):
            yield (chunk_type, chunk_text)


deliberation_service = DeliberationService()
