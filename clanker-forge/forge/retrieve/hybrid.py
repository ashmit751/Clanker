"""Hybrid Vector (ChromaDB) + Keyword (BM25) retrieval with RRF fusion and citations."""

from __future__ import annotations

import re
from typing import Any, Callable, Optional

from rank_bm25 import BM25Okapi

from forge.config import ForgeConfig
from forge.ingest.indexer import get_chroma_collection
from forge.models import ChunkRecord, RetrievedChunk
from forge.ollama_client import OllamaClient

_TOKEN_RE = re.compile(r"[a-zA-Z0-9_]+")


def tokenize(text: str) -> list[str]:
    return [tok.lower() for tok in _TOKEN_RE.findall(text)]


def _parse_tags_csv(tags_csv: str) -> list[str]:
    return [t for t in tags_csv.strip(",").split(",") if t]


def _chunk_from_meta(chunk_id: str, doc: str, meta: dict[str, Any]) -> ChunkRecord:
    return ChunkRecord(
        chunk_id=chunk_id,
        repo=str(meta.get("repo", "unknown")),
        file_path=str(meta.get("file_path", "unknown")),
        language=str(meta.get("language", "text")),
        license=str(meta.get("license", "UNKNOWN")),
        tags=_parse_tags_csv(str(meta.get("tags_csv", ""))),
        heading_or_symbol=str(meta.get("heading_or_symbol", "")),
        start_line=int(meta.get("start_line", 1)),
        end_line=int(meta.get("end_line", 1)),
        content=doc,
        file_sha256=str(meta.get("file_sha256", "")),
    )


def _matches_filters(
    meta: dict[str, Any],
    language: Optional[str],
    tags: Optional[list[str]],
) -> bool:
    if language and language not in ("general", "auto", ""):
        if str(meta.get("language", "")).lower() != language.lower():
            return False
    if tags:
        csv_tags = set(_parse_tags_csv(str(meta.get("tags_csv", ""))))
        wanted = {t.lower().strip() for t in tags if t.strip()}
        if wanted and not (csv_tags & wanted):
            return False
    return True


class HybridRetriever:
    """Combines ChromaDB dense vector search and BM25 lexical matching via RRF."""

    def __init__(
        self,
        cfg: ForgeConfig,
        embed_fn: Optional[Callable[[list[str]], list[list[float]]]] = None,
    ):
        self.cfg = cfg
        self._embed_fn = embed_fn
        self._ollama_client: Optional[OllamaClient] = None
        self._corpus_ids: list[str] = []
        self._corpus_chunks: dict[str, ChunkRecord] = {}
        self._bm25: Optional[BM25Okapi] = None

    def close(self) -> None:
        if self._ollama_client is not None:
            self._ollama_client.close()
            self._ollama_client = None

    def _embed_query(self, query: str) -> list[float]:
        if self._embed_fn is not None:
            return self._embed_fn([query])[0]
        if self._ollama_client is None:
            self._ollama_client = OllamaClient(self.cfg)
        return self._ollama_client.embed_batch([query], model=self.cfg.ollama.embed_model)[0]

    def _ensure_bm25_loaded(self, collection) -> None:
        total = collection.count()
        if total == 0:
            self._bm25 = None
            return
        if self._bm25 is not None and len(self._corpus_ids) == total:
            return

        res = collection.get(include=["documents", "metadatas"])
        ids = res.get("ids") or []
        docs = res.get("documents") or []
        metas = res.get("metadatas") or []

        self._corpus_ids = []
        self._corpus_chunks = {}
        tokenized_docs: list[list[str]] = []

        for cid, doc, meta in zip(ids, docs, metas):
            if not doc or meta is None:
                continue
            chunk = _chunk_from_meta(cid, doc, meta)
            self._corpus_ids.append(cid)
            self._corpus_chunks[cid] = chunk
            tokenized_docs.append(
                tokenize(f"{chunk.repo} {chunk.file_path} {chunk.heading_or_symbol} {' '.join(chunk.tags)} {chunk.content}")
            )

        self._bm25 = BM25Okapi(tokenized_docs) if tokenized_docs else None

    def retrieve(
        self,
        query: str,
        top_k: Optional[int] = None,
        language: Optional[str] = None,
        tags: Optional[list[str]] = None,
    ) -> list[RetrievedChunk]:
        """Run hybrid vector + BM25 search with optional language/tag filtering."""
        collection = get_chroma_collection(self.cfg)
        total = collection.count()
        if total == 0:
            return []

        k = top_k or self.cfg.retrieve.top_k
        candidate_n = min(total, max(k * 4, 24))
        self._ensure_bm25_loaded(collection)

        # 1. Vector ranking (relaxed pre-filter + exact Python filter fallback if sparse)
        vector_ranks: dict[str, int] = {}
        try:
            q_vec = self._embed_query(query)
            where_clause = {"language": language.lower()} if language and language not in ("general", "auto", "") else None
            try:
                v_res = collection.query(
                    query_embeddings=[q_vec],
                    n_results=candidate_n,
                    where=where_clause,
                    include=["documents", "metadatas"],
                )
            except Exception:
                v_res = collection.query(
                    query_embeddings=[q_vec],
                    n_results=candidate_n,
                    include=["documents", "metadatas"],
                )

            v_ids = (v_res.get("ids") or [[]])[0]
            v_docs = (v_res.get("documents") or [[]])[0]
            v_metas = (v_res.get("metadatas") or [[]])[0]
            rank = 1
            for cid, doc, meta in zip(v_ids, v_docs, v_metas):
                if meta is None:
                    continue
                if not _matches_filters(meta, language, tags):
                    continue
                if cid not in self._corpus_chunks:
                    self._corpus_chunks[cid] = _chunk_from_meta(cid, doc, meta)
                vector_ranks[cid] = rank
                rank += 1
        except Exception:
            # Allow pure BM25 degradation if embedder is temporarily unavailable
            pass

        # 2. BM25 keyword ranking
        bm25_ranks: dict[str, int] = {}
        if self._bm25 is not None and self._corpus_ids:
            q_tokens = tokenize(query)
            if q_tokens:
                scores = self._bm25.get_scores(q_tokens)
                scored = [
                    (cid, float(scores[idx]))
                    for idx, cid in enumerate(self._corpus_ids)
                    if scores[idx] > 0.0
                ]
                scored.sort(key=lambda item: item[1], reverse=True)
                rank = 1
                for cid, _ in scored:
                    chunk = self._corpus_chunks[cid]
                    meta_proxy = {
                        "language": chunk.language,
                        "tags_csv": "," + ",".join(chunk.tags) + ",",
                    }
                    if not _matches_filters(meta_proxy, language, tags):
                        continue
                    bm25_ranks[cid] = rank
                    rank += 1
                    if rank > candidate_n:
                        break

        # 3. Reciprocal Rank Fusion (RRF)
        all_ids = set(vector_ranks.keys()) | set(bm25_ranks.keys())
        rrf_k = self.cfg.retrieve.rrf_k
        w_vec = self.cfg.retrieve.vector_weight
        w_bm25 = self.cfg.retrieve.bm25_weight

        fused: list[RetrievedChunk] = []
        for cid in all_ids:
            v_r = vector_ranks.get(cid)
            b_r = bm25_ranks.get(cid)
            score = 0.0
            if v_r is not None:
                score += w_vec * (1.0 / (rrf_k + v_r))
            if b_r is not None:
                score += w_bm25 * (1.0 / (rrf_k + b_r))
            fused.append(
                RetrievedChunk(
                    chunk=self._corpus_chunks[cid],
                    score=round(score, 6),
                    vector_rank=v_r,
                    bm25_rank=b_r,
                )
            )

        fused.sort(key=lambda item: item.score, reverse=True)
        return fused[:k]


def format_reference_patterns(retrieved: list[RetrievedChunk], max_chars: int = 5500) -> str:
    """Format retrieved chunks cleanly with explicit source path & license attribution."""
    if not retrieved:
        return ""
    blocks: list[str] = ["## Reference Patterns (Curated Permissively Licensed Repos)"]
    total_chars = len(blocks[0])
    for idx, item in enumerate(retrieved, start=1):
        c = item.chunk
        header = (
            f"### Pattern {idx}: `{c.repo}` — `{c.file_path}` "
            f"(L{c.start_line}-L{c.end_line}, {c.language}, License: {c.license}, "
            f"Symbol: `{c.heading_or_symbol}`)"
        )
        snippet = c.content.strip()
        if len(snippet) > 1400:
            snippet = snippet[:1400] + "\n# ... [truncated]"
        block = f"{header}\n```{c.language}\n{snippet}\n```"
        if total_chars + len(block) > max_chars and len(blocks) > 1:
            break
        blocks.append(block)
        total_chars += len(block)
    return "\n\n".join(blocks)
