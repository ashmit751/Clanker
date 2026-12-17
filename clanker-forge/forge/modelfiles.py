"""Prompt loading & Ollama Modelfile generation/build utilities."""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from forge.config import ForgeConfig


@dataclass(frozen=True)
class RoleSpec:
    role_name: str
    prompt_file: str
    temperature: float
    num_ctx: int


ROLE_SPECS: dict[str, RoleSpec] = {
    "forge-coder": RoleSpec(
        role_name="forge-coder",
        prompt_file="forge-coder.md",
        temperature=0.2,
        num_ctx=8192,
    ),
    "forge-explainer": RoleSpec(
        role_name="forge-explainer",
        prompt_file="forge-explainer.md",
        temperature=0.4,
        num_ctx=8192,
    ),
    "forge-planner": RoleSpec(
        role_name="forge-planner",
        prompt_file="forge-planner.md",
        temperature=0.2,
        num_ctx=8192,
    ),
}


def load_role_system_prompt(cfg: ForgeConfig, role_name: str) -> str:
    """Compose role Markdown prompt together with `prompts/common_rules.md`."""
    spec = ROLE_SPECS.get(role_name)
    prompts_dir = cfg.prompts_dir

    common_path = prompts_dir / "common_rules.md"
    common_text = common_path.read_text(encoding="utf-8").strip() if common_path.exists() else ""

    role_text = ""
    if spec is not None:
        role_path = prompts_dir / spec.prompt_file
        if role_path.exists():
            role_text = role_path.read_text(encoding="utf-8").strip()

    parts = [p for p in (role_text, common_text) if p]
    return "\n\n".join(parts)


def render_modelfile(cfg: ForgeConfig, role_name: str, base_model: Optional[str] = None) -> str:
    """Render an Ollama `Modelfile` string for a given Forge role."""
    if role_name not in ROLE_SPECS:
        raise ValueError(f"Unknown Forge role '{role_name}'. Expected one of: {', '.join(ROLE_SPECS)}")

    spec = ROLE_SPECS[role_name]
    base = base_model or cfg.ollama.chat_model
    num_ctx = max(spec.num_ctx, cfg.ollama.num_ctx)
    sys_prompt = load_role_system_prompt(cfg, role_name).replace('"""', '\\"\\"\\"')

    return (
        f"FROM {base}\n"
        f"PARAMETER temperature {spec.temperature}\n"
        f"PARAMETER num_ctx {num_ctx}\n"
        f'SYSTEM """\n{sys_prompt}\n"""\n'
    )


def build_modelfiles(
    cfg: ForgeConfig,
    base_model: Optional[str] = None,
    roles: Optional[list[str]] = None,
    execute_create: bool = True,
) -> list[dict[str, str]]:
    """Write Modelfiles to `data/modelfiles/` and optionally run `ollama create`."""
    target_roles = roles or list(ROLE_SPECS.keys())
    out_dir = cfg.root_dir / "data" / "modelfiles"
    out_dir.mkdir(parents=True, exist_ok=True)

    results: list[dict[str, str]] = []
    for role in target_roles:
        mf_content = render_modelfile(cfg, role, base_model=base_model)
        mf_path = out_dir / f"{role}.Modelfile"
        mf_path.write_text(mf_content, encoding="utf-8")

        status = "written"
        detail = str(mf_path)
        if execute_create:
            proc = subprocess.run(
                ["ollama", "create", role, "-f", str(mf_path)],
                capture_output=True,
                text=True,
                timeout=120,
            )
            if proc.returncode != 0:
                err = (proc.stderr or proc.stdout or "").strip()
                raise RuntimeError(f"`ollama create {role}` failed: {err}")
            status = "created"
            detail = (proc.stdout or proc.stderr or "ok").strip()

        results.append({"role": role, "modelfile": str(mf_path), "status": status, "detail": detail})
    return results
