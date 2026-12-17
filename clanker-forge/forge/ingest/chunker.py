"""File walking and syntax/heading-aware chunking for repository ingestion."""

from __future__ import annotations

import ast
import fnmatch
import hashlib
import os
import re
from pathlib import Path
from typing import Iterator, Optional

from forge.models import ChunkRecord, RepoEntry

SKIP_DIRS = frozenset({
    ".git",
    "node_modules",
    "dist",
    "build",
    "out",
    ".next",
    ".nuxt",
    "target",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    "venv",
    ".venv",
    "coverage",
    ".turbo",
    ".cache",
})

SKIP_FILENAMES = frozenset({
    "package-lock.json",
    "pnpm-lock.yaml",
    "yarn.lock",
    "bun.lockb",
    "poetry.lock",
    "uv.lock",
    "Pipfile.lock",
    "Cargo.lock",
    "Gemfile.lock",
    "composer.lock",
    "go.sum",
})

BINARY_EXTENSIONS = frozenset({
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".bmp", ".svg",
    ".pdf", ".zip", ".tar", ".gz", ".7z", ".rar", ".whl", ".jar",
    ".exe", ".dll", ".so", ".dylib", ".bin", ".woff", ".woff2", ".ttf",
    ".eot", ".mp3", ".mp4", ".wav", ".ogg", ".pyc", ".pyd", ".class",
    ".sqlite", ".db", ".map", ".min.js", ".min.css",
})

EXTENSION_LANGUAGES: dict[str, str] = {
    ".py": "python",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".js": "javascript",
    ".jsx": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".go": "go",
    ".rs": "rust",
    ".java": "java",
    ".md": "markdown",
    ".mdx": "markdown",
    ".yaml": "yaml",
    ".yml": "yaml",
    ".toml": "toml",
    ".json": "json",
    ".sh": "bash",
    ".sql": "sql",
}

_TS_JS_BLOCK_RE = re.compile(
    r"^(?:export\s+)?(?:default\s+)?(?:async\s+)?"
    r"(?:function\s+([A-Za-z0-9_$]+)|class\s+([A-Za-z0-9_$]+)|"
    r"interface\s+([A-Za-z0-9_$]+)|type\s+([A-Za-z0-9_$]+)\s*=|"
    r"(?:const|let)\s+([A-Za-z0-9_$]+)\s*=\s*(?:async\s*)?\([^)]*\)\s*=>)"
)
_GENERIC_DEF_RE = re.compile(
    r"^(?:pub\s+)?(?:async\s+)?(?:fn|func|def|class|struct|impl|interface)\s+([A-Za-z0-9_]+)"
)
_MD_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$")


def _try_tree_sitter_language(ext: str) -> bool:
    """Detect whether `tree_sitter` bindings are installed locally (optional)."""
    try:
        import tree_sitter  # type: ignore  # noqa: F401
        return ext in (".py", ".ts", ".tsx", ".js", ".jsx")
    except ImportError:
        return False


def detect_language(path: Path) -> str:
    return EXTENSION_LANGUAGES.get(path.suffix.lower(), "text")


def is_binary_file(path: Path, sample_bytes: Optional[bytes] = None) -> bool:
    if path.suffix.lower() in BINARY_EXTENSIONS or path.name.endswith(".min.js") or path.name.endswith(".min.css"):
        return True
    if sample_bytes is not None:
        return b"\x00" in sample_bytes
    try:
        with open(path, "rb") as f:
            head = f.read(4096)
        return b"\x00" in head
    except OSError:
        return True


def _matches_any(rel_posix: str, patterns: list[str]) -> bool:
    for pat in patterns:
        norm = pat.strip().strip("/").replace("\\", "/")
        if not norm:
            continue
        if rel_posix == norm or rel_posix.startswith(f"{norm}/"):
            return True
        if fnmatch.fnmatch(rel_posix, norm) or fnmatch.fnmatch(rel_posix, f"*/{norm}"):
            return True
    return False


def iter_repo_files(repo_dir: Path, entry: RepoEntry, max_file_bytes: int = 204800) -> Iterator[Path]:
    """Walk eligible source/doc files inside a repository clone respecting rules and size cap."""
    if not repo_dir.exists():
        return

    for root, dirs, files in os.walk(repo_dir):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not d.startswith("."))
        root_path = Path(root)
        for fname in sorted(files):
            if fname in SKIP_FILENAMES:
                continue
            fpath = root_path / fname
            if fpath.suffix.lower() not in EXTENSION_LANGUAGES:
                continue

            rel_posix = fpath.relative_to(repo_dir).as_posix()
            if entry.exclude_paths and _matches_any(rel_posix, entry.exclude_paths):
                continue
            if entry.include_paths and not _matches_any(rel_posix, entry.include_paths):
                continue

            try:
                sz = fpath.stat().st_size
            except OSError:
                continue
            if sz == 0 or sz > max_file_bytes:
                continue
            if is_binary_file(fpath):
                continue
            yield fpath


def _split_oversized(
    lines: list[str],
    start_line: int,
    symbol: str,
    max_chars: int,
    overlap_chars: int,
) -> list[tuple[int, int, str, str]]:
    """Split an oversized block on blank lines / fixed character budgets."""
    full_text = "\n".join(lines).strip()
    if not full_text:
        return []
    if len(full_text) <= max_chars:
        return [(start_line, start_line + len(lines) - 1, symbol, full_text)]

    out: list[tuple[int, int, str, str]] = []
    cur: list[str] = []
    cur_chars = 0
    chunk_start = start_line

    for offset, line in enumerate(lines):
        if cur and (cur_chars + len(line) + 1 > max_chars):
            text = "\n".join(cur).strip()
            if text:
                out.append((chunk_start, start_line + offset - 1, symbol, text))
            # Retain brief trailing overlap lines
            overlap_lines: list[str] = []
            ov_chars = 0
            for prev_line in reversed(cur):
                if ov_chars + len(prev_line) > overlap_chars:
                    break
                overlap_lines.insert(0, prev_line)
                ov_chars += len(prev_line) + 1
            cur = overlap_lines
            cur_chars = ov_chars
            chunk_start = max(start_line, start_line + offset - len(overlap_lines))

        cur.append(line)
        cur_chars += len(line) + 1

    tail = "\n".join(cur).strip()
    if tail:
        out.append((chunk_start, start_line + len(lines) - 1, symbol, tail))
    return out


def chunk_markdown(
    text: str,
    max_chars: int = 1800,
    overlap_chars: int = 150,
) -> list[tuple[int, int, str, str]]:
    """Chunk Markdown cleanly by heading boundaries (`#`, `##`, `###`, ...)."""
    lines = text.splitlines()
    sections: list[tuple[int, list[str], str]] = []
    cur_lines: list[str] = []
    cur_start = 1
    heading_stack: list[tuple[int, str]] = []
    cur_heading = "Overview"

    for idx, line in enumerate(lines, start=1):
        m = _MD_HEADING_RE.match(line)
        if m:
            if any(l.strip() for l in cur_lines):
                sections.append((cur_start, cur_lines, cur_heading))
            level = len(m.group(1))
            title = m.group(2).strip()
            while heading_stack and heading_stack[-1][0] >= level:
                heading_stack.pop()
            heading_stack.append((level, title))
            cur_heading = " > ".join(t for _, t in heading_stack)
            cur_start = idx
            cur_lines = [line]
        else:
            cur_lines.append(line)

    if any(l.strip() for l in cur_lines):
        sections.append((cur_start, cur_lines, cur_heading))

    chunks: list[tuple[int, int, str, str]] = []
    for sec_start, sec_lines, heading in sections:
        chunks.extend(_split_oversized(sec_lines, sec_start, heading, max_chars, overlap_chars))
    return chunks


def _chunk_python_ast(
    text: str,
    max_chars: int,
    overlap_chars: int,
) -> Optional[list[tuple[int, int, str, str]]]:
    """Use Python's built-in AST to extract exact function/class ranges."""
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return None

    lines = text.splitlines()
    top_defs = [
        node for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
        and hasattr(node, "lineno") and hasattr(node, "end_lineno")
    ]
    if not top_defs:
        return _split_oversized(lines, 1, "module", max_chars, overlap_chars)

    chunks: list[tuple[int, int, str, str]] = []
    cursor = 1

    # Module header (imports/constants before first definition)
    first_start = top_defs[0].lineno
    if first_start > 1:
        header_lines = lines[: first_start - 1]
        if any(l.strip() for l in header_lines):
            chunks.extend(_split_oversized(header_lines, 1, "module_header", max_chars, overlap_chars))
        cursor = first_start

    for node in top_defs:
        start = node.lineno
        end = node.end_lineno or start
        if start > cursor:
            gap_lines = lines[cursor - 1 : start - 1]
            if any(l.strip() for l in gap_lines):
                chunks.extend(_split_oversized(gap_lines, cursor, "module_body", max_chars, overlap_chars))

        # Include decorators if present cleanly
        dec_list = getattr(node, "decorator_list", [])
        if dec_list:
            start = min(start, min(d.lineno for d in dec_list))
        sym_lines = lines[start - 1 : end]
        kind = "class" if isinstance(node, ast.ClassDef) else "def"
        chunks.extend(_split_oversized(sym_lines, start, f"{kind} {node.name}", max_chars, overlap_chars))
        cursor = end + 1

    if cursor <= len(lines):
        tail_lines = lines[cursor - 1 :]
        if any(l.strip() for l in tail_lines):
            chunks.extend(_split_oversized(tail_lines, cursor, "module_tail", max_chars, overlap_chars))

    return chunks


def chunk_code_heuristic(
    text: str,
    language: str,
    max_chars: int = 1800,
    overlap_chars: int = 150,
) -> list[tuple[int, int, str, str]]:
    """Chunk code cleanly by top-level symbol boundaries (or AST for Python)."""
    if language == "python":
        ast_chunks = _chunk_python_ast(text, max_chars, overlap_chars)
        if ast_chunks is not None:
            return ast_chunks

    lines = text.splitlines()
    blocks: list[tuple[int, list[str], str]] = []
    cur_lines: list[str] = []
    cur_start = 1
    cur_sym = "top_level"

    for idx, line in enumerate(lines, start=1):
        is_top_level = len(line) > 0 and not line[0].isspace()
        matched_sym: Optional[str] = None
        if is_top_level:
            m_ts = _TS_JS_BLOCK_RE.match(line.strip())
            m_gen = _GENERIC_DEF_RE.match(line.strip())
            if m_ts:
                matched_sym = next((g for g in m_ts.groups() if g), "symbol")
            elif m_gen:
                matched_sym = m_gen.group(1)

        if matched_sym and cur_lines and any(l.strip() for l in cur_lines):
            blocks.append((cur_start, cur_lines, cur_sym))
            cur_start = idx
            cur_lines = [line]
            cur_sym = matched_sym
        else:
            if matched_sym and not any(l.strip() for l in cur_lines):
                cur_sym = matched_sym
            cur_lines.append(line)

    if any(l.strip() for l in cur_lines):
        blocks.append((cur_start, cur_lines, cur_sym))

    chunks: list[tuple[int, int, str, str]] = []
    for blk_start, blk_lines, sym in blocks:
        chunks.extend(_split_oversized(blk_lines, blk_start, sym, max_chars, overlap_chars))
    return chunks


def chunk_file(
    file_path: Path,
    repo_root: Path,
    entry: RepoEntry,
    max_chars: int = 1800,
    overlap_chars: int = 150,
) -> tuple[str, list[ChunkRecord]]:
    """Read, hash, and split a single repository file into typed `ChunkRecord`s."""
    raw_bytes = file_path.read_bytes()
    file_sha = hashlib.sha256(raw_bytes).hexdigest()
    text = raw_bytes.decode("utf-8", errors="replace")
    rel_posix = file_path.relative_to(repo_root).as_posix()
    lang = detect_language(file_path)

    # Optionally check tree-sitter availability without hard requirement
    _ = _try_tree_sitter_language(file_path.suffix.lower())

    if lang == "markdown":
        raw_chunks = chunk_markdown(text, max_chars=max_chars, overlap_chars=overlap_chars)
    else:
        raw_chunks = chunk_code_heuristic(text, lang, max_chars=max_chars, overlap_chars=overlap_chars)

    records: list[ChunkRecord] = []
    for idx, (s_line, e_line, sym, body) in enumerate(raw_chunks):
        cid_raw = f"{entry.name}::{rel_posix}::{idx}::{s_line}-{e_line}"
        cid = hashlib.sha1(cid_raw.encode("utf-8")).hexdigest()
        records.append(
            ChunkRecord(
                chunk_id=cid,
                repo=entry.name,
                file_path=rel_posix,
                language=lang,
                license=entry.license,
                tags=list(entry.tags),
                heading_or_symbol=sym,
                start_line=s_line,
                end_line=e_line,
                content=body,
                file_sha256=file_sha,
            )
        )
    return file_sha, records
