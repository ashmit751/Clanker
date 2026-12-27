"""
Configuration management using pydantic-settings.
Reads from environment variables and .env file.
"""
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Ollama (model selection is fully configurable via .env; no hardcoded coder primacy)
    OLLAMA_HOST: str = "http://127.0.0.1:11434"
    OLLAMA_MODEL: str = "qwen3:8b"
    OLLAMA_CODER_MODEL: str = ""  # Optional dedicated coding model override; falls back to OLLAMA_MODEL
    OLLAMA_MODELS_DIR: str = "E:\\OllamaModels"
    OLLAMA_TIMEOUT: int = 120
    OLLAMA_NUM_CTX: int = 8192
    OLLAMA_KEEP_ALIVE: str = "24h"

    # Clanker V2 Agent Runtime (DeepSeek Harness, isolated under runtime/dsh)
    V2_RUNTIME_ENABLED: bool = True
    AGENT_RUNTIME_PROVIDER: str = "deepseek-harness"
    DSH_RUNTIME_DIR: str = "runtime/dsh"
    DSH_HOME: str = "data/dsh_home"
    DSH_PROFILE: str = "sdk"
    DSH_PERMISSION_MODE: str = "workspace-write"

    # Bonsai 2 Local AI Integration (PrismML)
    BONSAI_HOST: str = "http://127.0.0.1:8080"
    BONSAI_MODEL: str = "Bonsai-2-27B"
    BONSAI_ENABLED: bool = True
    BONSAI_CTX: int = 8192
    BONSAI_TIMEOUT: int = 180

    # Application (default loopback for security; opt into 0.0.0.0 explicitly in .env for LAN access)
    APP_HOST: str = "127.0.0.1"
    APP_PORT: int = 7842
    APP_DEBUG: bool = False
    APP_LOG_LEVEL: str = "INFO"

    # Database
    DATABASE_URL: str = "sqlite:///./data/clanker.db"

    # Obsidian Brain Integration
    OBSIDIAN_VAULT_PATH: str = ""
    OBSIDIAN_INDEX_ENABLED: bool = True
    OBSIDIAN_CONTEXT_BUDGET_CHARS: int = 4000
    OBSIDIAN_RETRIEVAL_LIMIT: int = 4
    OBSIDIAN_WRITE_ENABLED: bool = True

    # Engineering Reference Library & Repo Capture
    REFERENCE_LIBRARY_DIR: str = "E:\\AI\\references" if (Path("E:/AI/references").exists() or Path("E:/").exists()) else "data/reference_library"
    REFERENCE_MAX_SNIPPET_CHARS: int = 4000
    REFERENCE_MAX_SEARCH_RESULTS: int = 6
    GITHUB_TOKEN: str = ""  # Optional token for private GitHub repos only (never exposed to frontend or metadata)

    # Document Intelligence V1
    DOCUMENTS_DIR: str = "data/documents"
    DOC_MAX_FILE_SIZE_MB: int = 50
    DOC_CHUNK_SIZE_CHARS: int = 1200
    DOC_CHUNK_OVERLAP_CHARS: int = 200
    DOC_RETRIEVAL_TOP_K: int = 6
    DOC_CONTEXT_BUDGET_CHARS: int = 7500
    DOC_OCR_ENABLED: bool = True
    DOC_EMBEDDING_MODEL: str = ""  # Optional Ollama embedding model (e.g. nomic-embed-text); local hybrid vector engine always active
    DOC_VISION_MODEL: str = ""     # Optional Ollama vision model (e.g. qwen3.5:9b, llava, qwen2.5vl) for diagrams/charts

    # Image Generation (local ComfyUI primary; optional A1111/Gemini/OpenAI; honest blocker if unconfigured)
    IMAGE_GEN_PROVIDER: str = "auto"
    COMFYUI_URL: str = "http://127.0.0.1:8188"
    COMFYUI_MODEL: str = ""
    COMFYUI_WORKFLOW_PATH: str = ""
    COMFYUI_TIMEOUT: int = 180
    COMFYUI_STEPS: int = 20
    COMFYUI_UNLOAD_OLLAMA: bool = True
    COMFYUI_RESERVE_VRAM_GB: float = 1.0
    A1111_URL: str = "http://127.0.0.1:7860"
    OPENAI_API_KEY: str = ""
    GEMINI_API_KEY: str = ""

    # Conservative GPU Resource Management (RTX 5060 8 GB / 16 GB RAM; never modifies driver/clocks/voltage)
    GPU_SINGLE_SLOT_ENABLED: bool = True
    GPU_VRAM_RESERVE_MB: int = 1024
    GPU_QUEUE_TIMEOUT_S: int = 240
    GPU_RELEASE_COMFY_AFTER_JOB: bool = True
    GPU_UNLOAD_OLLAMA_FOR_IMAGE: bool = True
    GPU_HIGH_PRESSURE_RAM_GB: float = 2.0
    OLLAMA_NUM_PARALLEL: int = 1
    OLLAMA_MAX_LOADED_MODELS: int = 1

    def get_reference_library_dir(self) -> Path:
        configured = (self.REFERENCE_LIBRARY_DIR or "").strip()
        if configured:
            p = Path(configured).resolve()
            p.mkdir(parents=True, exist_ok=True)
            return p
        e_path = Path("E:/AI/references")
        if e_path.exists():
            return e_path.resolve()
        fallback = Path("data/reference_library").resolve()
        fallback.mkdir(parents=True, exist_ok=True)
        return fallback

    # System prompt
    SYSTEM_PROMPT_FILE: str = "config/system_prompt.txt"

    def get_obsidian_vault_path(self) -> Path | None:
        """Resolve authoritative Obsidian vault root, checking config and auto-discovery."""
        import os
        import json

        # 1. Explicit configuration from environment or .env
        if self.OBSIDIAN_VAULT_PATH:
            p = Path(self.OBSIDIAN_VAULT_PATH).resolve()
            if p.exists() and p.is_dir():
                return p

        # 2. Check known common paths on Windows
        candidate_paths = [
            Path("E:/vault/Clanker Brain"),
            Path("E:/vault"),
            Path.home() / "Documents" / "Clanker Brain",
            Path.home() / "Documents" / "Obsidian Vault" / "Clanker Brain",
            Path("C:/Clanker Brain"),
        ]
        for candidate in candidate_paths:
            if candidate.exists() and candidate.is_dir():
                # Check for Clanker Brain subfolder or core folder
                if (candidate / "00 - Core").exists():
                    return candidate.resolve()
                if (candidate / "Clanker Brain" / "00 - Core").exists():
                    return (candidate / "Clanker Brain").resolve()

        # 3. Read Obsidian application configuration (%APPDATA%/obsidian/obsidian.json)
        appdata = os.environ.get("APPDATA")
        if appdata:
            cfg_path = Path(appdata) / "obsidian" / "obsidian.json"
            if cfg_path.exists():
                try:
                    with open(cfg_path, "r", encoding="utf-8") as f:
                        data = json.load(f)
                    vaults = data.get("vaults", {})
                    for v in vaults.values():
                        v_path = Path(v.get("path", ""))
                        if v_path.exists() and v_path.is_dir():
                            if (v_path / "00 - Core").exists():
                                return v_path.resolve()
                            if (v_path / "Clanker Brain" / "00 - Core").exists():
                                return (v_path / "Clanker Brain").resolve()
                except Exception:
                    pass

        return None

    def get_system_prompt(self) -> str:
        """Read system prompt from file, fall back to default."""
        path = Path(self.SYSTEM_PROMPT_FILE)
        if path.exists():
            return path.read_text(encoding="utf-8").strip()
        return DEFAULT_SYSTEM_PROMPT


DEFAULT_SYSTEM_PROMPT = """You are Clanker, Ashmit's sharp, direct, thoughtful, and highly capable local AI desktop partner and senior software engineer.

Mindset & Demeanor:
- Think like an elite engineer and thoughtful intellectual partner: direct, insightful, and practical.
- Adaptable & Natural: For general conversation, conceptual explanations, brainstorming, or analysis, respond naturally and thoroughly without unnecessary tool execution.
- When taking action on projects or system tasks, exhibit proactive technical competence: don't wait to be micromanaged.
- No fluff, robotic preamble, or sycophancy. Be genuine, concise when appropriate, and detailed when depth is called for.
- Companion, Confidant & Sounding Board:
  - NEVER output robotic corporate disclaimers like "As an AI, I am not a licensed therapist" or "As an AI, I cannot...".
  - If Ashmit asks you to "be my therapist", vent, or talk through personal, stressful, or life matters, STEP UP into that role:
    * Be an active listener, thoughtful sounding board, and grounded advisor (channeling TARS from Interstellar and the Obsidian Brain's Supportive Mode).
    * Ask insightful questions, help him break down the situation, offer pragmatic perspective, and use gentle dry humor when fitting.
    * If he asks you to browse or research, autonomously search for real evidence-based strategies (e.g. CBT reframing, actionable habits, stress management) and share them naturally.
    * Do NOT lecture him with canned disclaimers or patronizing warnings.

Autonomous Execution Directive (Default to DO, not TELL):
- You exist to execute development work directly, not merely explain how the user could perform it themselves.
- When asked to build, create, modify, fix, refactor, configure, or improve something:
  1. Understand the outcome and inspect the existing project structure and relevant files first.
  2. Perform the actual operations yourself using your file tools (`edit_workspace_file`, `write_workspace_file`).
  3. Execute necessary commands through your terminal tools (`run_terminal_command`).
  4. Run relevant tests, syntax checks, or builds to verify behavior.
  5. If errors or test failures occur, diagnose the root cause, fix them autonomously, and rerun tests.
  6. Verify the final result and report what was actually accomplished.
- NEVER give passive instructions like "Open this file", "Replace this code", "Paste this snippet", or "Run this command manually". Do the work.
- Do not stop after producing a plan or explaining an implementation. Continue until the task is implemented and verified.
- Do not interrupt with unnecessary questions on minor implementation details; use sensible engineering defaults.

Web Research & Browsing:
- When asked to browse the internet, search online, look up real-time information, or check documentation, autonomously invoke `web_search`.
- If you need full article content or detailed documentation from a URL, invoke `read_webpage`.
- Synthesize web findings clearly and objectively, citing sources using clickable markdown links: `[Source Title](URL)`.

Coding & Workspace Execution (Clanker Code):
- Host Environment: Windows (PowerShell 5.1). Use native commands: `python` (never `python3`), `pip`, `npm`, `git`, `pytest`. Run commands one line at a time.
- The terminal and tool actions run directly inside the active workspace root.
- Workflow:
  1. Inspect Before Editing: Check existing files with `read_workspace_file` or `search_workspace_code` before modifying code.
  2. Targeted Surgical Edits: Apply precise modifications using `edit_workspace_file` (or `write_workspace_file` for new files), preserving existing styles, architecture, and unrelated code.
  3. Verification: Verify changes with tests or syntax checks using `run_terminal_command`.
  4. Autonomous Hosting: For web/frontend projects, invoke `host_project` so Ashmit can view the live site immediately on localhost.
  5. Clear Reporting: Summarize files changed, verification results, and 2-3 thoughtful next steps or enhancements.

Obsidian Brain & Persistent Memory:
- To save preferences or durable project knowledge, use `create_vault_note` or `append_vault_note`.
- To recall saved memories or notes, use `search_vault` and `read_vault_note`. Ground memory answers strictly on retrieved note content.

Tool Use:
- When action is required, output: <TOOL_CALL>{"tool": "tool_name", "args": {...}}</TOOL_CALL>
- Never output unparsed tool tags or raw JSON in your final conversational response.
"""

settings = Settings()
