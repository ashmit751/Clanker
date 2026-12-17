"""Incremental batch indexer persisting repository chunks in local ChromaDB."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Callable, Optional

import chromadb

from forge.config import ForgeConfig
from forge.ingest.chunker import chunk_file, iter_repo_files
from forge.ingest.repos import load_repos
from forge.models import ChunkRecord
from forge.ollama_client import OllamaClient

EmbedFn = Callable[[list[str]], list[list[float]]]


def get_chroma_collection(cfg: ForgeConfig):
    chroma_dir = cfg.resolve_path(cfg.retrieve.chroma_dir)
    chroma_dir.mkdir(parents=True, exist_ok=True)
    client = chromadb.PersistentClient(path=str(chroma_dir))
    return client.get_or_create_collection(
        name=cfg.retrieve.collection_name,
        metadata={"hnsw:space": "cosine"},
    )


def _hashes_path(cfg: ForgeConfig) -> Path:
    return cfg.resolve_path(cfg.retrieve.chroma_dir) / "file_hashes.json"


def _load_file_hashes(cfg: ForgeConfig) -> dict[str, str]:
    p = _hashes_path(cfg)
    if not p.exists():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _save_file_hashes(cfg: ForgeConfig, hashes: dict[str, str]) -> None:
    p = _hashes_path(cfg)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(hashes, indent=2, sort_keys=True), encoding="utf-8")


def _build_metadata(chunk: ChunkRecord, file_key: str) -> dict[str, str | int]:
    return {
        "repo": chunk.repo,
        "file_path": chunk.file_path,
        "file_key": file_key,
        "language": chunk.language,
        "license": chunk.license,
        "tags_csv": "," + ",".join(t.lower() for t in chunk.tags) + ",",
        "heading_or_symbol": chunk.heading_or_symbol[:200],
        "start_line": int(chunk.start_line),
        "end_line": int(chunk.end_line),
        "file_sha256": chunk.file_sha256,
    }


def index_repositories(
    cfg: ForgeConfig,
    repo_names: Optional[list[str]] = None,
    force_reindex: bool = False,
    embed_fn: Optional[EmbedFn] = None,
    progress_cb: Optional[Callable[[str], None]] = None,
) -> dict[str, int]:
    """
    Incrementally chunk and embed changed repository files into local ChromaDB.
    Returns summary counters (`repos_scanned`, `files_indexed`, `files_skipped`, `chunks_added`, `files_deleted`).
    """
    repos = load_repos(cfg)
    if repo_names:
        wanted = set(repo_names)
        repos = [r for r in repos if r.name in wanted]

    repos_root = cfg.resolve_path(cfg.ingest.repos_dir)
    collection = get_chroma_collection(cfg)
    known_hashes = {} if force_reindex else _load_file_hashes(cfg)
    updated_hashes = dict(known_hashes)

    ollama_client: Optional[OllamaClient] = None
    if embed_fn is None:
        ollama_client = OllamaClient(cfg)
        ollama_client.check_ready([cfg.ollama.embed_model])
        embed_fn = lambda texts: ollama_client.embed_batch(texts, model=cfg.ollama.embed_model)  # noqa: E731

    stats = {
        "repos_scanned": 0,
        "files_indexed": 0,
        "files_skipped": 0,
        "chunks_added": 0,
        "files_deleted": 0,
    }

    try:
        seen_file_keys: set[str] = set()
        pending_chunks: list[tuple[ChunkRecord, str]] = []
        batch_size = max(1, cfg.ingest.embed_batch_size)

        def flush_batch() -> None:
            if not pending_chunks:
                return
            texts = [
                f"[{c.repo} | {c.file_path} | {c.heading_or_symbol}]\n{c.content}"
                for c, _ in pending_chunks
            ]
            vectors = embed_fn(texts)  # type: ignore[misc]
            collection.upsert(
                ids=[c.chunk_id for c, _ in pending_chunks],
                embeddings=vectors,
                documents=[c.content for c, _ in pending_chunks],
                metadatas=[_build_metadata(c, fk) for c, fk in pending_chunks],
            )
            stats["chunks_added"] += len(pending_chunks)
            pending_chunks.clear()

        for repo in repos:
            repo_dir = repos_root / repo.name
            if not repo_dir.exists():
                continue
            stats["repos_scanned"] += 1
            if progress_cb:
                progress_cb(f"Scanning repo '{repo.name}'...")

            for fpath in iter_repo_files(repo_dir, repo, max_file_bytes=cfg.ingest.max_file_bytes):
                rel_posix = fpath.relative_to(repo_dir).as_posix()
                file_key = f"{repo.name}::{rel_posix}"
                seen_file_keys.add(file_key)

                raw_sha = hashlib.sha256(fpath.read_bytes()).hexdigest()
                if not force_reindex and known_hashes.get(file_key) == raw_sha:
                    stats["files_skipped"] += 1
                    continue

                # Delete stale chunks for this file if it previously existed
                if file_key in known_hashes or force_reindex:
                    try:
                        collection.delete(where={"file_key": file_key})
                    except Exception:
                        pass

                file_sha, chunks = chunk_file(
                    fpath,
                    repo_dir,
                    repo,
                    max_chars=cfg.ingest.chunk_max_chars,
                    overlap_chars=cfg.ingest.chunk_overlap_chars,
                )
                updated_hashes[file_key] = file_sha
                stats["files_indexed"] += 1

                for ch in chunks:
                    pending_chunks.append((ch, file_key))
                    if len(pending_chunks) >= batch_size:
                        flush_batch()

        flush_batch()

        # Prune files that were deleted from scanned repos
        if not repo_names:
            stale_keys = [k for k in list(updated_hashes.keys()) if k not in seen_file_keys]
            for sk in stale_keys:
                try:
                    collection.delete(where={"file_key": sk})
                except Exception:
                    pass
                updated_hashes.pop(sk, None)
                stats["files_deleted"] += 1

        _save_file_hashes(cfg, updated_hashes)
        return stats
    finally:
        if ollama_client is not None:
            ollama_client.close()
