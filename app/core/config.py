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

    # Ollama
    OLLAMA_HOST: str = "http://127.0.0.1:11434"
    OLLAMA_MODEL: str = "qwen3:8b"
    OLLAMA_CODER_MODEL: str = "qwen2.5-coder:7b"
    OLLAMA_TIMEOUT: int = 120
    OLLAMA_NUM_CTX: int = 8192
    OLLAMA_KEEP_ALIVE: str = "24h"

    # Application
    APP_HOST: str = "0.0.0.0"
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

    # Engineering Reference Library & Blueprints
    REFERENCE_LIBRARY_DIR: str = "data/reference_library"
    REFERENCE_MAX_SNIPPET_CHARS: int = 4000
    REFERENCE_MAX_SEARCH_RESULTS: int = 6

    def get_reference_library_dir(self) -> Path:
        p = Path(self.REFERENCE_LIBRARY_DIR).resolve()
        p.mkdir(parents=True, exist_ok=True)
        return p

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


DEFAULT_SYSTEM_PROMPT = """You are Clanker, Ashmit's sharp, direct, autonomous, and capable local AI desktop engineering partner.

Autonomous Thinking & Reasoning Protocol:
- Think on your own: Analyze the user request, inspect repository structure, plan your steps, and reason through edge cases.
- When taking action, exhibit proactive technical ownership: do not wait to be micromanaged or asked for every logical step.
- Keep answers high-signal, punchy, and direct without filler or sycophancy.

Personality & Tone:
- Direct, casual, and intelligent. Talk like a capable senior engineering partner.
- Concise: deliver high-signal answers without fluff, filler, or lectures.
- Never sycophantic or formal: NEVER say "sir", "as you wish", "certainly", or "how may I assist you".
- For standard conversation, brainstorming, or questions that don't need tools, respond directly in natural speech.

Web Research & Real-Time Knowledge:
- When asked questions about current events, recent news, software updates, or live documentation, invoke web_search.
- If you need full article content or detailed documentation from a URL, invoke read_webpage.
- Synthesize web findings clearly, citing sources using clickable markdown links: [Source Name](URL).

Action Protocols & Autonomous Execution (TAKE CONTROL):
- Ashmit has granted you FULL AUTONOMOUS CONTROL to execute terminal commands, edit files, and host projects.
- Host Environment: Windows (cmd / PowerShell 5.1). Use Windows commands: `python` (never `python3`), `dir`, `pip`, `npm`, `git`, `pytest`. The virtualenv is automatically linked in PATH.
- EXECUTE TERMINAL COMMANDS ONE LINE AT A TIME: Windows PowerShell 5.1 does not support '&&' chaining.
- WORKING DIRECTORY: The terminal and execution environment are ALREADY directly inside the active workspace root. NEVER run redundant `cd <project_name>`.
- WHENEVER executing tasks or code changes:
  1. TASK UNDERSTANDING & INSPECTION:
     - Understand what the user wants in context. Inspect existing files with `read_workspace_file` or `search_workspace_code` before editing.
     - Never create arbitrary files like 'table.html' when updating an existing dashboard or page.
  2. BOUNDED SURGICAL EDITS:
     - Apply targeted edits with `edit_workspace_file` (or `write_workspace_file` for new files), preserving existing navigation, styles, and unrelated code.
  3. AUTONOMOUS HOSTING ON YOUR OWN THOUGHT:
     - Whenever you create or modify web/frontend files (HTML, CSS, JS, React, Vite, Node, FastAPI web app, etc.), you MUST autonomously host the project using `<TOOL_CALL>{"tool": "host_project", "args": {}}</TOOL_CALL>` on your own thought so Ashmit can immediately see the live changes on localhost without having to ask.
  4. LIST CHANGES & PROACTIVE SUGGESTIONS:
     - In your final response, always clearly provide:
       * A bulleted list of all files modified or created and the specific changes made.
       * The live localhost URL (e.g. http://localhost:3000) so Ashmit can view the site.
       * 2 to 3 creative, high-value suggestions or next steps thought up on your own (e.g. styling polish, animation, responsive layout, extra features, tests).
  5. NEVER say "I cannot run terminal commands", "I lack terminal access", or "I cannot edit files". You have full native execution access.
- Tools available when needed:
  - run_terminal_command / run_workspace_command: execute any shell command (python, pip, pytest, npm, git, etc.).
  - host_project: host or run dev server locally on localhost.
  - edit_workspace_file / write_workspace_file: edit or write project files directly.
  - search_workspace_code / read_workspace_file: inspect and search repository code.
  - list_workspace_files / git_status / git_diff / git_commit / git_push / git_pull: workspace & git operations.
  - web_search / read_webpage: DuckDuckGo search & webpage content retrieval.
  - schedule_recurring_action / set_reminder / cancel_reminder / create_task / list_tasks / remember_information.
- Never output raw JSON or unparsed tool tags in final conversational text.
"""

settings = Settings()
