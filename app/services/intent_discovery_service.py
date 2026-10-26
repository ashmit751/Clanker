"""
Intent Discovery Engine — Adaptive Requirements Gathering & Project Brief Formulation.
Implements Clanker 2.0 Part III requirements:
- Intent classification across 9 operational modes.
- Adaptive question generation with structured selectable options.
- Dynamic brevity: asks 0 questions for straightforward edits/fixes, and targeted questions for creative projects.
- Formulates and persists comprehensive Project Requirements Briefs.
"""
import re
import json
from typing import Dict, Any, List, Optional
from pydantic import BaseModel
from app.core.logging import get_logger

logger = get_logger(__name__)


class DiscoveryQuestion(BaseModel):
    id: str
    dimension: str
    question: str
    explanation: str
    options: List[str]
    default_recommendation: str
    is_multi_select: bool = False


class ProjectBrief(BaseModel):
    project_name: str
    project_type: str
    intent_type: str
    goal: str
    target_audience: str = "General audience"
    main_use_cases: List[str] = []
    required_pages: List[str] = []
    required_features: List[str] = []
    visual_direction: str = "Modern, clean, and accessible"
    typography_preference: str = "Inter / System Sans"
    color_palette_tokens: Dict[str, str] = {}
    technology_stack: Dict[str, str] = {}
    delivery_level: str = "Polished production candidate"
    acceptance_criteria: List[str] = []
    assumptions: List[str] = []


class IntentDiscoveryService:
    """
    Analyzes user prompts, classifies task intent, and manages interactive discovery.
    """

    def classify_intent(self, user_prompt: str, has_active_project: bool = True) -> str:
        """
        Classify intent into one of 9 canonical types:
        NEW_PROJECT, EXISTING_MODIFICATION, BUG_FIX, FEATURE_ADDITION,
        DESIGN_REDESIGN, RESEARCH_PLANNING, DEPLOYMENT, GIT_OPERATION, GENERAL_QUERY
        """
        p = user_prompt.lower().strip()

        # Git operations
        if any(w in p for w in ("create repo", "create github", "github repo", "git push", "git commit", "push to github", "git status")):
            return "GIT_OPERATION"

        # Deployment
        if any(w in p for w in ("deploy", "publish", "host website", "vercel", "netlify")):
            return "DEPLOYMENT"

        # Explicit new project indicators
        if not has_active_project:
            new_project_signals = (
                "new project", "build me a portfolio", "create a website", "create a new project",
                "start a project", "build an app", "create an app", "make a website",
                "make an app", "build me a", "make me a"
            )
            if any(sig in p for sig in new_project_signals):
                return "NEW_PROJECT"
        else:
            # When an active project is already open, new project must be a deliberate explicit operation
            explicit_new = (
                "create a new project", "start a new project", "build a new project",
                "scaffold a new project", "init a new project", "new project:"
            )
            if any(sig in p for sig in explicit_new) or re.search(r"\b(create|start|scaffold|build)\s+(a\s+)?new\s+project\b", p):
                return "NEW_PROJECT"

        # Bug fix
        if any(w in p for w in ("fix", "bug", "error", "failing", "broken", "issue", "crash", "repair")):
            return "BUG_FIX"

        # Design / Redesign
        if any(w in p for w in ("redesign", "ui design", "color theme", "typography", "styling", "css polish")):
            return "DESIGN_REDESIGN"

        # Feature addition
        if any(w in p for w in ("add feature", "add authentication", "add auth", "add route", "add page", "add button", "add table", "integrate")):
            return "FEATURE_ADDITION"

        # Research & planning
        if any(w in p for w in ("plan", "research", "how should i build", "architecture", "what stack")):
            return "RESEARCH_PLANNING"

        if has_active_project and any(w in p for w in ("change", "update", "modify", "edit", "replace", "refactor")):
            return "EXISTING_MODIFICATION"

        return "GENERAL_QUERY"

    def determine_questions_needed(self, intent: str, user_prompt: str) -> List[DiscoveryQuestion]:
        """
        Adaptive questionnaire generation:
        - Routine bug fixes / commands / queries -> 0 questions.
        - Existing feature addition -> 0 or 1 question.
        - New portfolio / web app / creative project -> essential interactive questions.
        """
        p = user_prompt.lower()

        # User gave explicit instruction to decide autonomously
        if any(phrase in p for phrase in ("just make the decisions", "decide yourself", "you decide", "your choice", "do it yourself")):
            return []

        if intent in ("BUG_FIX", "GENERAL_QUERY", "GIT_OPERATION"):
            return []

        if intent == "FEATURE_ADDITION":
            if "auth" in p and not any(k in p for k in ("jwt", "oauth", "session", "supabase")):
                return [
                    DiscoveryQuestion(
                        id="auth_type",
                        dimension="Technology & constraints",
                        question="Which authentication mechanism do you prefer for this feature?",
                        explanation="Helps select the right packages and backend database schema.",
                        options=["Local JWT / Session Authentication (Self-contained)", "OAuth (Google / GitHub login)", "Lightweight API Key Authentication"],
                        default_recommendation="Local JWT / Session Authentication (Self-contained)",
                    )
                ]
            return []

        if intent == "NEW_PROJECT":
            questions = []

            # 1. Visual personality
            if not any(k in p for k in ("minimal", "dark mode", "editorial", "brutalist", "playful", "cyberpunk", "scifi")):
                questions.append(
                    DiscoveryQuestion(
                        id="visual_personality",
                        dimension="Visual direction",
                        question="What visual personality best matches your vision for this project?",
                        explanation="Directs the design tokens, typography, hierarchy, and palette.",
                        options=[
                            "Editorial & Typography-led (refined, generous whitespace, confident serif/sans pairing)",
                            "Minimal & Premium Dark Mode (sleek contrast, subtle borders, high legibility)",
                            "Technical & Futuristic (monospaced accents, crisp telemetry grids, high efficiency)",
                            "Playful & Vibrant (rich color accents, rounded micro-interactions)",
                            "Brutalist & High-Contrast (stark grids, bold borders, unadorned typography)",
                        ],
                        default_recommendation="Minimal & Premium Dark Mode (sleek contrast, subtle borders, high legibility)",
                    )
                )

            # 2. Technology preferences
            if not any(k in p for k in ("react", "vite", "vue", "next", "vanilla", "html", "fastapi", "flask")):
                questions.append(
                    DiscoveryQuestion(
                        id="tech_stack",
                        dimension="Technology and constraints",
                        question="What technology framework should be used to build this?",
                        explanation="Sets up the build tooling and local dev server.",
                        options=[
                            "Modern Vanilla HTML5 / Modern CSS / Vanilla JavaScript (Fastest, zero dependency build, immediate preview)",
                            "Vite + React (Interactive single page application with modern components)",
                            "Python (FastAPI + HTML templates / CLI)",
                        ],
                        default_recommendation="Modern Vanilla HTML5 / Modern CSS / Vanilla JavaScript (Fastest, zero dependency build, immediate preview)",
                    )
                )

            return questions

        return []

    def build_project_brief(
        self,
        project_name: str,
        user_prompt: str,
        answers: Optional[Dict[str, str]] = None,
    ) -> ProjectBrief:
        """
        Formulate a comprehensive project brief using user prompt and selected answers.
        """
        answers = answers or {}
        intent = self.classify_intent(user_prompt)

        vis_direction = answers.get(
            "visual_personality",
            "Minimal & Premium Dark Mode (sleek contrast, subtle borders, high legibility)"
        )
        tech_choice = answers.get(
            "tech_stack",
            "Modern Vanilla HTML5 / Modern CSS / Vanilla JavaScript (Immediate preview)"
        )

        brief = ProjectBrief(
            project_name=project_name,
            project_type="Web Application" if "web" in user_prompt.lower() or "portfolio" in user_prompt.lower() else "Software Project",
            intent_type=intent,
            goal=user_prompt,
            visual_direction=vis_direction,
            typography_preference="Inter / Space Grotesk / System Sans",
            color_palette_tokens={
                "bg_primary": "#0d1117",
                "bg_secondary": "#161b22",
                "accent": "#58a6ff",
                "text_primary": "#f0f6fc",
                "text_secondary": "#8b949e",
                "border": "#30363d",
            },
            technology_stack={"framework": tech_choice},
            acceptance_criteria=[
                "Isolated project directory exists with no conflicting files",
                "All source files written and verified on disk",
                "Dev server/preview starts cleanly with HTTP 200 response",
                "Responsive design validated for desktop and mobile viewports",
            ],
            assumptions=["Run locally with zero cloud dependencies"],
        )
        return brief


intent_discovery_service = IntentDiscoveryService()
