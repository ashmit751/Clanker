"""Configuration loader for Clanker Forge (`forge.toml`)."""

from __future__ import annotations

import os
import tomllib
from pathlib import Path
from typing import Optional

from pydantic import BaseModel, Field


class OllamaConfig(BaseModel):
    host: str = "http://localhost:11434"
    chat_model: str = "qwen3:8b"
    planner_model: str = "qwen3:8b"
    coder_model: str = "qwen3:8b"
    explainer_model: str = "qwen3:8b"
    embed_model: str = "nomic-embed-text"
    num_ctx: int = 8192
    timeout_s: float = 120.0
    embed_timeout_s: float = 60.0


class IngestConfig(BaseModel):
    repos_yaml: str = "repos.yaml"
    repos_dir: str = "data/repos"
    manifest_file: str = "data/repos/manifest.json"
    max_file_bytes: int = 204800
    chunk_max_chars: int = 1800
    chunk_overlap_chars: int = 150
    embed_batch_size: int = 24


class RetrieveConfig(BaseModel):
    chroma_dir: str = "data/chroma"
    collection_name: str = "clanker_forge_repos"
    top_k: int = 6
    vector_weight: float = 0.6
    bm25_weight: float = 0.4
    rrf_k: int = 60


class PipelineConfig(BaseModel):
    min_plan_steps: int = 3
    max_plan_steps: int = 8
    max_verify_retries: int = 2
    runs_dir: str = "data/runs"
    think: bool = False


class SandboxConfig(BaseModel):
    timeout_s: float = 15.0
    enable_lint: bool = True
    enable_typecheck: bool = True


class ApiConfig(BaseModel):
    host: str = "127.0.0.1"
    port: int = 8420


class ForgeConfig(BaseModel):
    root_dir: Path = Field(default_factory=lambda: Path.cwd())
    ollama: OllamaConfig = Field(default_factory=OllamaConfig)
    ingest: IngestConfig = Field(default_factory=IngestConfig)
    retrieve: RetrieveConfig = Field(default_factory=RetrieveConfig)
    pipeline: PipelineConfig = Field(default_factory=PipelineConfig)
    sandbox: SandboxConfig = Field(default_factory=SandboxConfig)
    api: ApiConfig = Field(default_factory=ApiConfig)

    def resolve_path(self, rel_or_abs: str) -> Path:
        """Resolve a path relative to the Forge root directory."""
        p = Path(rel_or_abs)
        if p.is_absolute():
            return p
        return (self.root_dir / p).resolve()

    @property
    def prompts_dir(self) -> Path:
        return self.root_dir / "prompts"

    @property
    def evals_dir(self) -> Path:
        return self.root_dir / "evals"


def find_forge_root(start_dir: Optional[Path] = None) -> Path:
    """Locate the directory containing `forge.toml`."""
    env_root = os.environ.get("FORGE_ROOT")
    if env_root:
        candidate = Path(env_root).resolve()
        if candidate.exists():
            return candidate

    cur = (start_dir or Path.cwd()).resolve()
    for path in [cur, *cur.parents]:
        if (path / "forge.toml").exists():
            return path
        nested = path / "clanker-forge"
        if (nested / "forge.toml").exists():
            return nested

    pkg_root = Path(__file__).resolve().parent.parent
    if (pkg_root / "forge.toml").exists():
        return pkg_root
    return cur


def load_config(config_path: Optional[Path] = None) -> ForgeConfig:
    """Load `forge.toml` cleanly with typed defaults."""
    if config_path is not None:
        resolved = config_path.resolve()
        root_dir = resolved.parent
    else:
        root_dir = find_forge_root()
        resolved = root_dir / "forge.toml"

    raw: dict = {}
    if resolved.exists():
        with open(resolved, "rb") as f:
            raw = tomllib.load(f)

    cfg = ForgeConfig(root_dir=root_dir, **raw)
    return cfg
