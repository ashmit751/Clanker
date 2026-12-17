"""Unit tests for file filtering, code chunking, and markdown heading chunking."""

from pathlib import Path

from forge.ingest.chunker import chunk_code_heuristic, chunk_file, chunk_markdown, iter_repo_files
from forge.models import RepoEntry


def test_python_ast_chunking_splits_functions_and_classes():
    src = '''import os

CONST = 1

def alpha(x: int) -> int:
    """Return incremented value."""
    return x + 1

class Worker:
    def run(self) -> str:
        return "ok"
'''
    chunks = chunk_code_heuristic(src, language="python", max_chars=500, overlap_chars=40)
    symbols = [sym for _, _, sym, _ in chunks]
    assert "def alpha" in symbols
    assert "class Worker" in symbols
    alpha_chunk = next(c for c in chunks if c[2] == "def alpha")
    assert alpha_chunk[0] == 5
    assert "return x + 1" in alpha_chunk[3]


def test_typescript_heuristic_chunking_splits_symbols():
    src = '''export interface Item {
  id: string;
}

export function createItem(id: string): Item {
  return { id };
}

export class Store {
  items: Item[] = [];
}
'''
    chunks = chunk_code_heuristic(src, language="typescript", max_chars=500, overlap_chars=40)
    symbols = [sym for _, _, sym, _ in chunks]
    assert "Item" in symbols
    assert "createItem" in symbols
    assert "Store" in symbols


def test_markdown_chunking_tracks_headings():
    md = """# Root Guide

Intro paragraph.

## Auth Flow

Use bearer tokens cleanly.

### Token Refresh

Rotate refresh tokens on use.
"""
    chunks = chunk_markdown(md, max_chars=400, overlap_chars=20)
    headings = [sym for _, _, sym, _ in chunks]
    assert "Root Guide" in headings
    assert "Root Guide > Auth Flow" in headings
    assert "Root Guide > Auth Flow > Token Refresh" in headings


def test_iter_repo_files_skips_lockfiles_node_modules_binaries_and_large_files(tmp_path: Path):
    repo_dir = tmp_path / "sample-repo"
    (repo_dir / "src").mkdir(parents=True)
    (repo_dir / "node_modules" / "pkg").mkdir(parents=True)
    (repo_dir / "tests").mkdir()

    (repo_dir / "src" / "main.py").write_text("def ok():\n    return 1\n", encoding="utf-8")
    (repo_dir / "src" / "big.py").write_text("x = 1\n" * 60000, encoding="utf-8")  # > 200KB
    (repo_dir / "src" / "logo.png").write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00")
    (repo_dir / "package-lock.json").write_text('{"lockfileVersion": 3}', encoding="utf-8")
    (repo_dir / "node_modules" / "pkg" / "index.js").write_text("module.exports = 1;", encoding="utf-8")
    (repo_dir / "tests" / "test_main.py").write_text("def test_ok(): assert True", encoding="utf-8")

    entry = RepoEntry(
        name="sample-repo",
        url="https://example.com/sample-repo.git",
        license="MIT",
        tags=["python"],
        include_paths=["src", "tests"],
        exclude_paths=["tests"],
    )
    found = [p.relative_to(repo_dir).as_posix() for p in iter_repo_files(repo_dir, entry, max_file_bytes=204800)]
    assert found == ["src/main.py"]

    sha, records = chunk_file(repo_dir / "src" / "main.py", repo_dir, entry)
    assert len(sha) == 64
    assert len(records) == 1
    assert records[0].license == "MIT"
    assert records[0].repo == "sample-repo"
