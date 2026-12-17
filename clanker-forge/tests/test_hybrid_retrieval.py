"""Unit tests for incremental ChromaDB indexing and hybrid vector+BM25 retrieval."""

from pathlib import Path

from forge.config import ForgeConfig, IngestConfig, RetrieveConfig
from forge.ingest.indexer import index_repositories
from forge.ingest.repos import save_repos
from forge.models import RepoEntry
from forge.retrieve.hybrid import HybridRetriever, format_reference_patterns


def _deterministic_embed(texts: list[str]) -> list[list[float]]:
    """Fast local bag-of-hash 16-dim unit embedding for offline tests."""
    vecs: list[list[float]] = []
    for text in texts:
        vec = [0.0] * 16
        for token in text.lower().split():
            idx = sum(ord(ch) for ch in token) % 16
            vec[idx] += 1.0
        norm = sum(v * v for v in vec) ** 0.5 or 1.0
        vecs.append([v / norm for v in vec])
    return vecs


def test_incremental_index_and_hybrid_retrieval_with_filters(tmp_path: Path):
    cfg = ForgeConfig(
        root_dir=tmp_path,
        ingest=IngestConfig(repos_yaml="repos.yaml", repos_dir="data/repos", manifest_file="data/repos/manifest.json"),
        retrieve=RetrieveConfig(chroma_dir="data/chroma", collection_name="test_collection", top_k=4),
    )

    repos_root = tmp_path / "data" / "repos"
    py_repo = repos_root / "fastapi-sample"
    ts_repo = repos_root / "zustand-sample"
    py_repo.mkdir(parents=True)
    ts_repo.mkdir(parents=True)

    (py_repo / "app.py").write_text(
        "from fastapi import FastAPI\n\n"
        "def create_item_route():\n"
        "    return {'status': 'created'}\n",
        encoding="utf-8",
    )
    (ts_repo / "store.ts").write_text(
        "export interface TaskState { count: number; }\n"
        "export function incrementStore() { return 1; }\n",
        encoding="utf-8",
    )

    save_repos(
        cfg,
        [
            RepoEntry(name="fastapi-sample", url="https://example.com/a.git", license="MIT", tags=["python", "api-design"]),
            RepoEntry(name="zustand-sample", url="https://example.com/b.git", license="BSD-3-Clause", tags=["typescript", "react"]),
        ],
    )

    stats1 = index_repositories(cfg, embed_fn=_deterministic_embed)
    assert stats1["repos_scanned"] == 2
    assert stats1["files_indexed"] == 2
    assert stats1["chunks_added"] >= 2

    # Second run skips unchanged files cleanly
    stats2 = index_repositories(cfg, embed_fn=_deterministic_embed)
    assert stats2["files_indexed"] == 0
    assert stats2["files_skipped"] == 2

    # Modify 1 file and verify only changed file re-indexes
    (py_repo / "app.py").write_text(
        "from fastapi import FastAPI\n\n"
        "def create_item_route():\n"
        "    return {'status': 'updated_v2'}\n",
        encoding="utf-8",
    )
    stats3 = index_repositories(cfg, embed_fn=_deterministic_embed)
    assert stats3["files_indexed"] == 1
    assert stats3["files_skipped"] == 1

    retriever = HybridRetriever(cfg, embed_fn=_deterministic_embed)
    py_hits = retriever.retrieve("fastapi create_item_route updated_v2", language="python", tags=["api-design"])
    assert len(py_hits) >= 1
    assert all(h.chunk.repo == "fastapi-sample" for h in py_hits)
    assert py_hits[0].chunk.license == "MIT"
    assert "updated_v2" in py_hits[0].chunk.content

    ts_hits = retriever.retrieve("incrementStore TaskState", language="typescript", tags=["react"])
    assert len(ts_hits) >= 1
    assert all(h.chunk.repo == "zustand-sample" for h in ts_hits)
    assert ts_hits[0].chunk.license == "BSD-3-Clause"

    formatted = format_reference_patterns(py_hits)
    assert "fastapi-sample" in formatted
    assert "License: MIT" in formatted
    retriever.close()
