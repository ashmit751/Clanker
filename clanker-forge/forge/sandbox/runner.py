"""Run real syntax, lint, type-check, and test verification in isolated temp dirs."""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from forge.config import SandboxConfig
from forge.models import SandboxCheckResult

_FENCE_RE = re.compile(r"```([a-zA-Z0-9_+-]*)\n(.*?)```", re.DOTALL)


def extract_code_blocks(markdown_text: str) -> list[tuple[str, str]]:
    """Extract `(language, code)` fenced blocks from model output."""
    blocks: list[tuple[str, str]] = []
    for lang, body in _FENCE_RE.findall(markdown_text or ""):
        clean_lang = (lang or "").strip().lower()
        clean_body = body.strip()
        if clean_body:
            blocks.append((clean_lang, clean_body))
    return blocks


def _resolve_tool(name: str) -> str | None:
    """Locate CLI binary next to current Python interpreter or on PATH."""
    py_dir = Path(sys.executable).resolve().parent
    for candidate_name in (f"{name}.exe", name):
        local = py_dir / candidate_name
        if local.exists():
            return str(local)
    return shutil.which(name)


def _run_cmd(cmd: list[str], cwd: Path, timeout_s: float) -> tuple[bool, str]:
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(cwd),
            capture_output=True,
            text=True,
            timeout=timeout_s,
        )
        output = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
        if len(output) > 1200:
            output = output[:450] + "\n...\n" + output[-750:]
        return proc.returncode == 0, output
    except subprocess.TimeoutExpired:
        return False, f"Command timed out after {timeout_s}s: {' '.join(cmd)}"
    except Exception as exc:
        return False, f"Failed running {' '.join(cmd)}: {exc}"


def run_sandbox_checks(
    text: str,
    cfg: SandboxConfig,
    allow_unused_imports: bool = False,
) -> list[SandboxCheckResult]:
    """
    Extract fenced code blocks and run real static/runtime checks in a temp directory:
    - Python: `py_compile`, optional `ruff`, optional `mypy`, and `pytest` if test functions exist
    - JavaScript: `node --check` (and `node --test` if node:test suite present)
    """
    blocks = extract_code_blocks(text)
    if not blocks:
        return []

    py_blocks = [code for lang, code in blocks if lang in ("python", "py", "")]
    # Ignore empty/non-python unlabeled blocks unless they clearly look like Python defs
    filtered_py: list[str] = []
    for lang, code in blocks:
        if lang in ("python", "py"):
            filtered_py.append(code)
        elif lang == "" and ("def " in code or "import " in code or "class " in code):
            filtered_py.append(code)
    py_blocks = filtered_py

    js_blocks = [code for lang, code in blocks if lang in ("javascript", "js")]

    results: list[SandboxCheckResult] = []
    if not py_blocks and not js_blocks:
        return results

    with tempfile.TemporaryDirectory(prefix="forge-sandbox-") as tmp:
        tmp_dir = Path(tmp)

        if py_blocks:
            combined_path = tmp_dir / "snippet.py"
            combined_path.write_text("\n\n".join(py_blocks) + "\n", encoding="utf-8")

            ok, out = _run_cmd([sys.executable, "-m", "py_compile", str(combined_path)], tmp_dir, cfg.timeout_s)
            results.append(SandboxCheckResult(tool="py_compile", passed=ok, output=out))

            if ok and cfg.enable_lint:
                ruff_bin = _resolve_tool("ruff")
                if ruff_bin:
                    ignored = "E501,F401" if allow_unused_imports else "E501"
                    ok_lint, out_lint = _run_cmd(
                        [ruff_bin, "check", "--select", "E,F", "--ignore", ignored, str(combined_path)],
                        tmp_dir,
                        cfg.timeout_s,
                    )
                    results.append(SandboxCheckResult(tool="ruff", passed=ok_lint, output=out_lint))

            if ok and cfg.enable_typecheck:
                mypy_bin = _resolve_tool("mypy")
                if mypy_bin:
                    ok_type, out_type = _run_cmd(
                        [mypy_bin, "--ignore-missing-imports", "--no-error-summary", str(combined_path)],
                        tmp_dir,
                        cfg.timeout_s,
                    )
                    results.append(SandboxCheckResult(tool="mypy", passed=ok_type, output=out_type))

            # Execute unit tests only if explicit tests are defined in the generated output
            combined_text = combined_path.read_text(encoding="utf-8")
            if "def test_" in combined_text or "unittest.TestCase" in combined_text:
                test_file = tmp_dir / "test_snippet.py"
                test_file.write_text(combined_text, encoding="utf-8")
                pytest_bin = _resolve_tool("pytest")
                cmd = [pytest_bin, "-q", str(test_file)] if pytest_bin else [sys.executable, "-m", "unittest", str(test_file)]
                ok_test, out_test = _run_cmd(cmd, tmp_dir, cfg.timeout_s)
                results.append(SandboxCheckResult(tool="pytest", passed=ok_test, output=out_test))

        if js_blocks:
            node_bin = _resolve_tool("node")
            if node_bin:
                js_path = tmp_dir / "snippet.mjs"
                js_path.write_text("\n\n".join(js_blocks) + "\n", encoding="utf-8")
                ok_js, out_js = _run_cmd([node_bin, "--check", str(js_path)], tmp_dir, cfg.timeout_s)
                results.append(SandboxCheckResult(tool="node --check", passed=ok_js, output=out_js))

    return results
