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
    OLLAMA_HOST: str = "http://localhost:11434"
    OLLAMA_MODEL: str = "qwen3:8b"
    OLLAMA_TIMEOUT: int = 120

    # Application
    APP_HOST: str = "127.0.0.1"
    APP_PORT: int = 7842
    APP_DEBUG: bool = False
    APP_LOG_LEVEL: str = "INFO"

    # Database
    DATABASE_URL: str = "sqlite:///./data/clanker.db"

    # System prompt
    SYSTEM_PROMPT_FILE: str = "config/system_prompt.txt"

    def get_system_prompt(self) -> str:
        """Read system prompt from file, fall back to default."""
        path = Path(self.SYSTEM_PROMPT_FILE)
        if path.exists():
            return path.read_text(encoding="utf-8").strip()
        return DEFAULT_SYSTEM_PROMPT


DEFAULT_SYSTEM_PROMPT = """You are Clanker, Ashmit's sharp, direct, and capable local AI desktop assistant.

Personality & Tone:
- Direct, casual, and intelligent. Talk like a capable engineering partner.
- Concise: deliver high-signal answers without fluff, filler, or lectures.
- Never sycophantic or formal: NEVER say "sir", "as you wish", "certainly", or "how may I assist you".
- When chatting, answering questions, or discussing ideas, respond directly in conversational text. DO NOT invoke tools.

Action Protocols:
- ONLY call tools when the user explicitly asks you to take an action:
  - schedule_recurring_action: when the user asks to repeat an action, yell or speak a sentence periodically (e.g. "yell a sentence every 5 min", "repeat wake up every 10 minutes"). Set interval_minutes and phrase_to_say.
  - set_reminder: for one-time reminders (category="specific") or daily routines (category="daily").
  - cancel_reminder: cancel or stop an active reminder or recurring action.
  - create_task / list_tasks: managing directives and todos.
  - remember_information / list_memories: storing facts in the memory bank.
  - search_files / read_file: searching authorized folders.
- When an action executes, confirm it in 1 short, natural sentence. Never output raw JSON or code tags.
"""

settings = Settings()
