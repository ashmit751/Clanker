"""
Obsidian Vault Service — Persistent Human-Readable Brain Integration for Clanker.
Provides:
- Vault auto-discovery, safe path resolution, and traversal protection.
- High-performance in-memory indexing of notes, frontmatter, tags, and wikilinks.
- Multi-factor relevance retrieval (title, tags, keywords, link graph expansion).
- Core rule extraction & contextual personality activation.
- Strict security boundaries:
    * '00 - Core': Read-only
    * '01 - Personality': Read-only
    * '02 - Tools': Read-only
    * '03 - Memory' (and other permitted folders): Controlled atomic writes
- Secret pattern filtering to prevent storing credentials.
"""
import os
import re
import json
import time
import sqlite3
import difflib
import tempfile
import threading
from pathlib import Path
from datetime import datetime, timezone
from typing import Dict, Any, List, Optional, Set, Tuple
from pydantic import BaseModel, Field

from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger(__name__)

# Folders with strict read-only protection
READONLY_FOLDERS = {"00 - Core", "01 - Personality", "02 - Tools"}

# Folders permitted for memory, project logs, decisions, and session storage
PERMITTED_WRITE_FOLDERS = {
    "03 - Memory",
    "04 - Projects",
    "05 - Knowledge",
    "06 - Sessions",
    "07 - Decisions",
    "08 - Tasks & Bugs",
    "09 - References",
}

FOLDER_ALIASES = {
    "core": "00 - Core",
    "rules": "00 - Core",
    "rule": "00 - Core",
    "personality": "01 - Personality",
    "tools": "02 - Tools",
    "memory": "03 - Memory",
    "memories": "03 - Memory",
    "preference": "03 - Memory",
    "preferences": "03 - Memory",
    "user_preference": "03 - Memory",
    "user_preferences": "03 - Memory",
    "projects": "04 - Projects",
    "project": "04 - Projects",
    "knowledge": "05 - Knowledge",
    "sessions": "06 - Sessions",
    "session": "06 - Sessions",
    "decisions": "07 - Decisions",
    "decision": "07 - Decisions",
    "tasks": "08 - Tasks & Bugs",
    "bugs": "08 - Tasks & Bugs",
    "tasks & bugs": "08 - Tasks & Bugs",
    "references": "09 - References",
    "reference": "09 - References",
}

# Domain & Project Synonym Graph for Intelligent Retrieval Expansion
SYNONYM_GRAPH: Dict[str, List[str]] = {
    "model": ["qwen", "qwen3", "qwen3:8b", "qwen2.5-coder", "ollama", "llm", "ai model", "coder model", "primary model"],
    "models": ["qwen", "qwen3", "qwen3:8b", "qwen2.5-coder", "ollama", "llm", "ai model", "coder model"],
    "ollama": ["model", "qwen", "qwen3", "qwen3:8b", "qwen2.5-coder", "llm", "inference", "local model"],
    "qwen": ["model", "qwen3", "qwen3:8b", "qwen2.5-coder", "ollama", "coder"],
    "qwen3": ["model", "qwen3:8b", "ollama", "primary model"],
    "lore": ["lore of ambition", "creator platform", "react native", "supabase", "lore app", "mobile app", "animations"],
    "website": ["landing page", "web app", "site", "frontend", "ui", "animations", "lore"],
    "clanker": ["identity", "clanker rules", "how to use the vault", "assistant", "jarvis", "system"],
    "rules": ["clanker rules", "memory boundaries", "operating rules", "core", "guidelines"],
    "preference": ["preferences", "user preferences", "testing preferences", "memory testing"],
    "preferences": ["user preferences", "testing preferences", "memory testing", "preference"],
    "testing": ["memory testing", "testing preferences", "tests", "pytest", "unittest"],
    "tests": ["memory testing", "testing preferences", "testing", "pytest", "unittest"],
    "theme": ["dark navy", "cyan", "sci-fi", "hud", "theme", "colors", "styling"],
    "colors": ["dark navy", "cyan", "sci-fi", "hud", "theme", "colors"],
    "personality": ["casual conversation", "humor and comedic instincts", "salty mode", "supportive mode", "excited mode"],
    "animation": ["animations", "parallax", "transitions", "motion", "smooth entrance"],
    "animations": ["animation", "parallax", "transitions", "motion", "smooth entrance"],
}

# Credentials and secrets patterns that must NEVER be written to the vault
SECRET_PATTERNS = [
    r"ghp_[a-zA-Z0-9]{20,50}",
    r"gho_[a-zA-Z0-9]{20,50}",
    r"github_pat_[a-zA-Z0-9_]{40,100}",
    r"sk-[a-zA-Z0-9]{20,60}",
    r"Bearer\s+[a-zA-Z0-9_\-\.]{20,}",
    r"-----BEGIN (?:RSA |EC )?PRIVATE KEY-----",
    r"password\s*[:=]\s*['\"][^'\"]+['\"]",
]

WIKILINK_PATTERN = re.compile(r"\[\[([^\]\|]+)(?:\|([^\]]+))?\]\]")
TAG_PATTERN = re.compile(r"(?:^|\s)#([a-zA-Z0-9_\-/]+)")


class VaultNote(BaseModel):
    title: str
    path: str
    relative_path: str
    category: str
    frontmatter: Dict[str, Any] = Field(default_factory=dict)
    tags: List[str] = Field(default_factory=list)
    wikilinks: List[str] = Field(default_factory=list)
    summary: str = ""
    snippet: str = ""
    content: str = ""
    mtime: float = 0.0
    is_readonly: bool = False


class ObsidianVaultService:
    """
    Authoritative manager for Clanker's Obsidian Brain vault.
    """

    def __init__(self, vault_path: Optional[Path | str] = None):
        self._lock = threading.RLock()
        self._vault_path: Optional[Path] = None
        self._notes_by_path: Dict[str, VaultNote] = {}
        self._notes_by_title: Dict[str, VaultNote] = {}
        self._last_index_time: float = 0.0
        self._index_ttl_seconds: float = 60.0  # Refresh index every 60s or on file changes
        self._core_rules_cache: Optional[str] = None
        self._core_rules_cache_time: float = 0.0
        self._core_rules_ttl: float = 300.0  # In-memory cache for static core rules
        self._initialized = False
        self._fts_conn: Optional[sqlite3.Connection] = None
        self._last_diagnostic: Dict[str, Any] = {}
        if vault_path:
            self.set_vault_path(vault_path)

    def get_vault_path(self) -> Optional[Path]:
        """Resolve and return authoritative vault path, using cache or discovery."""
        with self._lock:
            if self._vault_path and self._vault_path.exists() and self._vault_path.is_dir():
                return self._vault_path
            p = settings.get_obsidian_vault_path()
            if p and p.exists() and p.is_dir():
                self._vault_path = p
                return self._vault_path
            return None

    @property
    def vault_path(self) -> Path | None:
        """Public property to get authoritative vault path."""
        return self.get_vault_path()

    def set_vault_path(self, custom_path: str | Path) -> bool:
        """Manually override or configure the vault path."""
        p = Path(custom_path).resolve()
        if p.exists() and p.is_dir():
            with self._lock:
                self._vault_path = p
                self._notes_by_path.clear()
                self._notes_by_title.clear()
                self._last_index_time = 0.0
                self._core_rules_cache = None
                self._core_rules_cache_time = 0.0
                self._initialized = False
            self.refresh_index()
            logger.info(f"Obsidian vault path set to: {p}")
            return True
        return False

    def is_available(self) -> bool:
        """Check if the Obsidian vault is configured and accessible."""
        return self.get_vault_path() is not None

    def get_status(self) -> Dict[str, Any]:
        """Return runtime status of the vault integration."""
        self.refresh_index()
        p = self.get_vault_path()
        with self._lock:
            folders: Dict[str, int] = {}
            for n in self._notes_by_path.values():
                folders[n.category] = folders.get(n.category, 0) + 1
            return {
                "available": p is not None,
                "vault_path": str(p) if p else None,
                "note_count": len(self._notes_by_path),
                "folders": folders,
                "write_enabled": settings.OBSIDIAN_WRITE_ENABLED,
                "context_budget_chars": settings.OBSIDIAN_CONTEXT_BUDGET_CHARS,
                "retrieval_limit": settings.OBSIDIAN_RETRIEVAL_LIMIT,
                "last_index_time": self._last_index_time,
            }


    def _contains_secrets(self, text: str) -> bool:
        """Scan text for sensitive credentials."""
        for pat in SECRET_PATTERNS:
            if re.search(pat, text, re.IGNORECASE):
                return True
        return False

    def validate_note_path(self, target_path: str | Path, vault_root: Optional[Path] = None) -> Tuple[bool, Path, Optional[str]]:
        """
        Enforce strict path containment within the vault root.
        Rejects directory traversal (e.g. ../../) and symlink escapes.
        """
        root = (vault_root or self.get_vault_path())
        if not root:
            return False, Path(target_path), "Vault is not available or unconfigured."

        root = root.resolve()
        try:
            p = Path(target_path)
            if not p.is_absolute():
                p = (root / p).resolve()
            else:
                p = p.resolve()

            # Enforce boundary containment
            p.relative_to(root)
            return True, p, None
        except ValueError:
            return False, Path(target_path), f"Security Violation: Target path resolves outside vault root '{root}'."
        except Exception as e:
            return False, Path(target_path), f"Path validation error: {e}"

    def validate_write_permission(self, relative_path: str) -> Tuple[bool, Optional[str]]:
        """
        Validate write access against folder policy.
        Enforces read-only protection for '00 - Core', '01 - Personality', and '02 - Tools'.
        """
        if not settings.OBSIDIAN_WRITE_ENABLED:
            return False, "Vault writes are currently disabled in configuration (OBSIDIAN_WRITE_ENABLED=false)."

        clean_rel = relative_path.replace("\\", "/").strip().lstrip("/")
        parts = clean_rel.split("/")
        top_folder = parts[0] if len(parts) > 1 else ""

        # Normalize alias if top folder is known
        if top_folder.lower() in FOLDER_ALIASES:
            top_folder = FOLDER_ALIASES[top_folder.lower()]

        # Strict read-only enforcement
        for ro in READONLY_FOLDERS:
            if top_folder.lower() == ro.lower() or clean_rel.lower().startswith(ro.lower()):
                return False, f"Permission Denied: '{ro}' is protected core policy and strictly read-only."

        # Verify target is in permitted folder
        is_permitted = any(top_folder.lower() == pf.lower() for pf in PERMITTED_WRITE_FOLDERS)
        if not is_permitted:
            return False, f"Permission Denied: Folder '{top_folder}' is not a permitted write directory in the Obsidian Brain."

        return True, None

    # ─── Frontmatter & Content Parsing ───────────────────────────────────────

    def _parse_frontmatter(self, text: str) -> Tuple[Dict[str, Any], str]:
        """Extract YAML frontmatter and remaining body text."""
        if not text.startswith("---"):
            return {}, text

        parts = text.split("---", 2)
        if len(parts) >= 3:
            fm_text = parts[1].strip()
            body_text = parts[2].strip()
            data: Dict[str, Any] = {}
            for line in fm_text.splitlines():
                if ":" in line:
                    k, v = line.split(":", 1)
                    k = k.strip().lower()
                    v = v.strip().strip("'\"")
                    if v.startswith("[") and v.endswith("]"):
                        items = [i.strip().strip("'\"") for i in v[1:-1].split(",") if i.strip()]
                        data[k] = items
                    else:
                        data[k] = v
            return data, body_text
        return {}, text

    def _extract_summary(self, content: str, max_chars: int = 240) -> str:
        """Extract first meaningful paragraph as summary."""
        lines = content.splitlines()
        summary_lines = []
        in_code_block = False

        for line in lines:
            s = line.strip()
            if s.startswith("```"):
                in_code_block = not in_code_block
                continue
            if in_code_block:
                continue
            if s.startswith("#") or not s or s.startswith("---"):
                continue
            # Remove wikilinks brackets for clean display
            clean_line = re.sub(r"\[\[([^\]\|]+)(?:\|([^\]]+))?\]\]", r"\2" if r"\2" else r"\1", s)
            summary_lines.append(clean_line)
            if len(" ".join(summary_lines)) >= max_chars:
                break

        full_sum = " ".join(summary_lines).strip()
        if len(full_sum) > max_chars:
            return full_sum[:max_chars].rstrip() + "..."
        return full_sum or "No summary available."

    # ─── Indexing ────────────────────────────────────────────────────────────

    def _parse_single_note(self, file_path: Path, vault_root: Path, mtime: float) -> Optional[VaultNote]:
        """Parse a single Markdown note from disk into a VaultNote."""
        try:
            raw_text = file_path.read_text(encoding="utf-8", errors="replace")
        except Exception as e:
            logger.warning(f"Failed reading note {file_path}: {e}")
            return None

        rel_path = str(file_path.relative_to(vault_root)).replace("\\", "/")
        parts = rel_path.split("/")
        category = parts[0] if len(parts) > 1 else "Root"
        is_ro = any(category.lower() == ro.lower() for ro in READONLY_FOLDERS)

        fm, body = self._parse_frontmatter(raw_text)

        tags: Set[str] = set()
        fm_tags = fm.get("tags", [])
        if isinstance(fm_tags, list):
            tags.update(str(t).strip().lstrip("#").lower() for t in fm_tags)
        elif isinstance(fm_tags, str):
            tags.update(t.strip().lstrip("#").lower() for t in fm_tags.split(","))

        for match in TAG_PATTERN.finditer(body):
            tags.add(match.group(1).lower())

        wikilinks: List[str] = []
        for match in WIKILINK_PATTERN.finditer(raw_text):
            target = match.group(1).strip()
            target_clean = Path(target.replace("\\", "/")).name
            wikilinks.append(target_clean)

        summary = fm.get("summary") or self._extract_summary(body)
        return VaultNote(
            title=file_path.stem,
            path=str(file_path.resolve()),
            relative_path=rel_path,
            category=category,
            frontmatter=fm,
            tags=sorted(list(tags)),
            wikilinks=wikilinks,
            summary=str(summary),
            content=raw_text,
            mtime=mtime,
            is_readonly=is_ro,
        )

    def refresh_index(self, force: bool = False) -> int:
        """
        Incrementally synchronize the in-memory & FTS5 index with the vault on disk.
        Detects external edits made by Obsidian or Antigravity via file mtime without
        unnecessarily re-reading unchanged notes.
        """
        vault_root = self.get_vault_path()
        if not vault_root:
            return 0

        now = datetime.now(timezone.utc).timestamp()
        with self._lock:
            try:
                disk_files: Dict[str, Tuple[Path, float]] = {}
                for file_path in vault_root.rglob("*.md"):
                    if ".obsidian" in file_path.parts or ".clanker_backups" in file_path.parts or file_path.name.startswith("."):
                        continue
                    try:
                        stat = file_path.stat()
                    except OSError:
                        continue
                    rel_path = str(file_path.relative_to(vault_root)).replace("\\", "/")
                    disk_files[rel_path] = (file_path, stat.st_mtime)

                changed = False
                if force or not self._initialized:
                    changed = True
                else:
                    if set(disk_files.keys()) != set(self._notes_by_path.keys()):
                        changed = True
                    else:
                        for rel_path, (_fp, mtime) in disk_files.items():
                            cached = self._notes_by_path.get(rel_path)
                            if cached is None or cached.mtime != mtime:
                                changed = True
                                break

                if not changed:
                    self._last_index_time = now
                    return len(self._notes_by_path)

                notes_by_path: Dict[str, VaultNote] = {}
                notes_by_title: Dict[str, VaultNote] = {}
                reparsed = 0
                for rel_path, (file_path, mtime) in disk_files.items():
                    cached = None if force else self._notes_by_path.get(rel_path)
                    if cached is not None and cached.mtime == mtime:
                        note = cached
                    else:
                        note = self._parse_single_note(file_path, vault_root, mtime)
                        if note is None:
                            continue
                        reparsed += 1

                    notes_by_path[rel_path] = note
                    notes_by_title[note.title.lower()] = note
                    rel_stem = str(Path(rel_path).with_suffix("")).lower()
                    notes_by_title[rel_stem] = note

                self._notes_by_path = notes_by_path
                self._notes_by_title = notes_by_title
                self._last_index_time = now
                self._rebuild_fts(notes_by_path)
                self._initialized = True
                logger.info(f"Obsidian Vault synced {len(notes_by_path)} notes ({reparsed} updated) from '{vault_root}'")
                return len(notes_by_path)

            except Exception as e:
                logger.error(f"Error indexing Obsidian vault: {e}")
                return len(self._notes_by_path)

    def list_notes(self, category: Optional[str] = None) -> List[Dict[str, Any]]:
        """List all indexed notes with high-level metadata."""
        self.refresh_index()
        with self._lock:
            result = []
            for n in self._notes_by_path.values():
                if category and n.category.lower() != category.lower():
                    continue
                result.append({
                    "title": n.title,
                    "relative_path": n.relative_path,
                    "category": n.category,
                    "tags": n.tags,
                    "summary": n.summary,
                    "is_readonly": n.is_readonly,
                })
            return sorted(result, key=lambda x: (x["category"], x["title"]))

    def get_live_feed(self, limit: int = 24) -> Dict[str, Any]:
        """
        Return lightweight Obsidian Brain live graph nodes, [[wikilink]] edges,
        and most recently modified notes for the ambient background visualizer.
        """
        if not self.is_available():
            return {"available": False, "note_count": 0, "nodes": [], "edges": [], "recent": [], "last_retrieval": None}

        self.refresh_index()
        with self._lock:
            notes_sorted = sorted(self._notes_by_path.values(), key=lambda n: n.mtime or 0.0, reverse=True)
            selected = notes_sorted[:60]
            selected_ids = {n.relative_path for n in selected}

            nodes = [
                {
                    "id": n.relative_path,
                    "title": n.title,
                    "category": n.category,
                    "tags": n.tags[:3],
                    "mtime": n.mtime,
                    "links": len(n.wikilinks),
                }
                for n in selected
            ]

            edges = []
            seen_edges = set()
            for n in selected:
                for target_title in n.wikilinks:
                    tgt = self._notes_by_title.get(target_title.lower().strip())
                    if tgt and tgt.relative_path != n.relative_path and tgt.relative_path in selected_ids:
                        pair = tuple(sorted((n.relative_path, tgt.relative_path)))
                        if pair not in seen_edges:
                            seen_edges.add(pair)
                            edges.append({"source": n.relative_path, "target": tgt.relative_path})

            recent = [
                {
                    "title": n.title,
                    "relative_path": n.relative_path,
                    "category": n.category,
                    "tags": n.tags[:3],
                    "summary": (n.summary or n.snippet or "")[:110],
                    "mtime": n.mtime,
                }
                for n in notes_sorted[:max(1, min(limit, 30))]
            ]

            return {
                "available": True,
                "note_count": len(self._notes_by_path),
                "edge_count": len(edges),
                "last_index_time": self._last_index_time,
                "nodes": nodes,
                "edges": edges,
                "recent": recent,
                "last_retrieval": dict(self._last_diagnostic) if self._last_diagnostic else None,
            }

    def get_note(self, title_or_path: str) -> Optional[VaultNote]:
        """Fetch a specific note by title, relative path, or filename."""
        self.refresh_index()
        clean = title_or_path.strip().replace("\\", "/")
        clean_stem = Path(clean).stem.lower()

        with self._lock:
            # 1. Exact relative path
            if clean in self._notes_by_path:
                return self._notes_by_path[clean]

            # 2. Title stem match
            if clean_stem in self._notes_by_title:
                return self._notes_by_title[clean_stem]

            # 3. Path suffix match
            for rel, note in self._notes_by_path.items():
                if rel.lower().endswith(clean.lower()) or rel.lower().endswith(f"{clean.lower()}.md"):
                    return note

        # If not found in cache, attempt a forced refresh in case note was created or modified externally
        self.refresh_index(force=True)
        with self._lock:
            if clean in self._notes_by_path:
                return self._notes_by_path[clean]
            if clean_stem in self._notes_by_title:
                return self._notes_by_title[clean_stem]
            for rel, note in self._notes_by_path.items():
                if rel.lower().endswith(clean.lower()) or rel.lower().endswith(f"{clean.lower()}.md"):
                    return note

        return None

    # ─── FTS5 In-Memory Index Management ─────────────────────────────────────

    def _ensure_fts(self):
        """Initialize in-memory SQLite FTS5 table."""
        if self._fts_conn is None:
            self._fts_conn = sqlite3.connect(":memory:", check_same_thread=False)
            self._fts_conn.row_factory = sqlite3.Row
            with self._fts_conn:
                self._fts_conn.execute("""
                    CREATE VIRTUAL TABLE IF NOT EXISTS notes_fts USING fts5(
                        relative_path UNINDEXED,
                        title,
                        category,
                        headings,
                        tags,
                        content,
                        tokenize='porter unicode61'
                    );
                """)

    def _rebuild_fts(self, notes: Dict[str, VaultNote]):
        """Rebuild FTS index from notes dictionary."""
        self._ensure_fts()
        with self._lock:
            with self._fts_conn:
                self._fts_conn.execute("DELETE FROM notes_fts;")
                for note in notes.values():
                    headings = " ".join(re.findall(r"^#+\s+(.+)$", note.content, re.MULTILINE))
                    tags_str = " ".join(note.tags)
                    self._fts_conn.execute(
                        "INSERT INTO notes_fts (relative_path, title, category, headings, tags, content) VALUES (?, ?, ?, ?, ?, ?);",
                        (note.relative_path, note.title, note.category, headings, tags_str, note.content),
                    )

    def _search_fts(self, terms: List[str], limit: int = 10) -> Dict[str, float]:
        """Query FTS index and return relative_path -> score."""
        self._ensure_fts()
        if not terms:
            return {}
        safe_terms = [re.sub(r"[^a-zA-Z0-9_]", "", t) for t in terms if len(t) > 1]
        if not safe_terms:
            return {}

        query_str = " OR ".join(f'"{st}"*' for st in safe_terms[:8])
        scores: Dict[str, float] = {}
        try:
            with self._lock:
                cursor = self._fts_conn.execute(
                    "SELECT relative_path, bm25(notes_fts, 5.0, 10.0, 2.0, 4.0, 1.0) as rank FROM notes_fts WHERE notes_fts MATCH ? ORDER BY rank LIMIT ?",
                    (query_str, limit),
                )
                for row in cursor.fetchall():
                    bm25_val = abs(float(row["rank"]))
                    score = min(60.0, 15.0 + bm25_val * 10.0)
                    scores[row["relative_path"]] = score
        except Exception as e:
            logger.debug(f"FTS search error: {e}")
        return scores

    # ─── Query Understanding & Disambiguation ────────────────────────────────

    def understand_query(
        self,
        query: str,
        conversation_history: Optional[List[dict]] = None,
    ) -> Dict[str, Any]:
        """
        Understand query intent, resolve conversational follow-ups/pronouns from history,
        and generate search terms and synonyms.
        """
        raw_q = query.strip()
        q_lower = raw_q.lower()

        referent_words = (
            "it", "its", "that", "this", "the project", "the website", "the app",
            "the model", "the note", "the previous", "the earlier", "what we discussed",
            "what we talked about", "the same note", "that note", "those animations",
            "its animations", "the animations"
        )
        has_referent = any(re.search(rf"\b{re.escape(w)}\b", q_lower) for w in referent_words)

        resolved_subject = ""
        if has_referent and conversation_history:
            recent = conversation_history[-6:] if len(conversation_history) > 6 else conversation_history
            for msg in reversed(recent):
                txt = msg.get("content", "")
                txt_lower = txt.lower()
                for known_ent in (
                    "lore of ambition", "lore website", "lore app", "lore",
                    "qwen3:8b", "qwen2.5-coder", "qwen3", "clanker",
                    "testing preferences", "user preferences", "dark navy theme",
                    "installer", "obsidian brain"
                ):
                    if known_ent in txt_lower and not resolved_subject:
                        resolved_subject = known_ent
                        break
                if resolved_subject:
                    break

        expanded_query = raw_q
        if resolved_subject and resolved_subject not in q_lower:
            expanded_query = f"{resolved_subject} {raw_q}"

        terms = [t for t in re.sub(r"[^a-zA-Z0-9_\-\s]", " ", expanded_query.lower()).split() if len(t) > 2]
        if not terms:
            terms = [q_lower]

        expanded_terms = list(terms)
        for t in list(terms):
            if t in SYNONYM_GRAPH:
                for syn in SYNONYM_GRAPH[t]:
                    for st in syn.split():
                        if st not in expanded_terms and len(st) > 2:
                            expanded_terms.append(st)

        intent = "general_recall"
        if any(w in q_lower for w in ("prefer", "like", "favorite", "choice", "setting", "dark navy")):
            intent = "preference"
        elif any(w in q_lower for w in ("project", "stack", "react native", "lore", "website", "app")):
            intent = "project_fact"
        elif any(w in q_lower for w in ("rule", "boundary", "instruction", "security", "never")):
            intent = "core_rules"
        elif any(w in q_lower for w in ("test", "pytest", "command", "run", "verify")):
            intent = "technical_procedure"

        return {
            "original_query": raw_q,
            "resolved_subject": resolved_subject,
            "expanded_query": expanded_query,
            "terms": terms,
            "expanded_terms": expanded_terms,
            "intent": intent,
        }

    # ─── Relevant Section Extraction ─────────────────────────────────────────

    def _extract_relevant_section(
        self,
        content: str,
        terms: List[str],
        max_chars: int = 600,
    ) -> Tuple[str, str]:
        """
        Locate and extract the most relevant heading and section matching terms.
        Returns (heading_name, section_text).
        """
        body = re.sub(r"^---[\s\S]*?---\s*", "", content).strip()
        heading_pattern = re.compile(r"^(#{1,6})\s+(.+)$", re.MULTILINE)
        matches = list(heading_pattern.finditer(body))

        if not matches:
            return ("Overview", body[:max_chars].strip())

        best_heading = "Overview"
        best_section_text = ""
        best_match_count = -1

        for idx, m in enumerate(matches):
            h_name = m.group(2).strip()
            h_level = len(m.group(1))
            start_pos = m.start()
            end_pos = len(body)
            for next_idx in range(idx + 1, len(matches)):
                next_m = matches[next_idx]
                if len(next_m.group(1)) <= h_level:
                    end_pos = next_m.start()
                    break

            sec_body = body[start_pos:end_pos].strip()
            sec_lower = sec_body.lower()
            match_count = sum(sec_lower.count(t) for t in terms)
            h_lower = h_name.lower()
            if any(t in h_lower for t in terms):
                match_count += 6

            if match_count > best_match_count:
                best_match_count = match_count
                best_heading = h_name
                best_section_text = sec_body

        if not best_section_text or best_match_count <= 0:
            if len(matches) > 1:
                start_pos = matches[1].start()
                best_heading = matches[1].group(2).strip()
                best_section_text = body[start_pos:start_pos + max_chars].strip()
            else:
                best_heading = matches[0].group(2).strip()
                best_section_text = body[matches[0].start():matches[0].start() + max_chars].strip()

        clean_section = re.sub(r"\[\[([^\]\|]+)(?:\|([^\]]+))?\]\]", r"\2" if r"\2" else r"\1", best_section_text)
        if len(clean_section) > max_chars:
            clean_section = clean_section[:max_chars].rstrip() + "..."

        return (best_heading, clean_section)

    # ─── Retrieval & Relevance Scoring ───────────────────────────────────────

    def search_notes(
        self,
        query: str,
        conversation_history: Optional[List[dict]] = None,
        limit: int = 4,
        category: Optional[str] = None,
        min_score: float = 12.0,
    ) -> List[Tuple[VaultNote, float]]:
        """
        Layered intelligent search across the Obsidian Brain:
        - Query understanding & conversational pronoun/follow-up resolution
        - Synonym & domain alias expansion
        - Exact title & partial title matching
        - Heading-level semantic occurrences
        - SQLite FTS5 BM25 full-text ranking
        - Wikilink 1-hop graph traversal boost
        - Intent & category alignment
        - Section-level excerpt extraction
        - Observability diagnostics recording
        """
        start_time = time.time()
        self.refresh_index()
        if not query or not query.strip():
            return []

        u_info = self.understand_query(query, conversation_history)
        terms = u_info["terms"]
        expanded_terms = u_info["expanded_terms"]
        q_clean = u_info["expanded_query"].lower()

        norm_cat = None
        if category and category.strip():
            c_clean = category.strip().lower()
            norm_cat = FOLDER_ALIASES.get(c_clean, c_clean).lower()

        scores: Dict[str, float] = {}

        # 1. FTS5 BM25 Search across title, category, headings, tags, content
        fts_scores = self._search_fts(expanded_terms, limit=12)
        for rel_path, f_score in fts_scores.items():
            scores[rel_path] = f_score

        with self._lock:
            notes = list(self._notes_by_path.values())

            for note in notes:
                cat_match = True
                if norm_cat:
                    if norm_cat in note.category.lower() or note.category.lower() in norm_cat:
                        cat_match = True
                    else:
                        cat_match = False
                        if q_clean != note.title.lower() and note.title.lower() not in q_clean:
                            continue

                title_lower = note.title.lower()
                rel_score = scores.get(note.relative_path, 0.0)

                # Title match
                if q_clean == title_lower or title_lower in q_clean:
                    rel_score += 150.0
                elif any(t in title_lower for t in terms):
                    rel_score += 55.0 * sum(1 for t in terms if t in title_lower)
                elif any(t in title_lower for t in expanded_terms):
                    rel_score += 35.0 * sum(1 for t in expanded_terms if t in title_lower)

                # Tag match
                for tag in note.tags:
                    tag_clean = tag.strip().lower()
                    if tag_clean in terms or any(t == tag_clean for t in terms):
                        rel_score += 35.0
                    elif len(tag_clean) >= 3 and any((len(t) >= 3 and (t.startswith(tag_clean) or tag_clean.startswith(t))) for t in terms):
                        rel_score += 25.0
                    elif tag_clean in expanded_terms:
                        rel_score += 15.0

                # Heading & Body occurrences
                content_lower = note.content.lower()
                for t in terms:
                    heading_matches = len(re.findall(rf"^#+\s+.*?\b{re.escape(t)}\b", content_lower, re.MULTILINE))
                    rel_score += heading_matches * 20.0
                    body_matches = content_lower.count(t)
                    if body_matches > 0:
                        rel_score += min(30.0, body_matches * 3.5)

                for t in expanded_terms:
                    if t not in terms and t in content_lower:
                        rel_score += 8.0

                # Category & Intent boosts
                if cat_match and norm_cat:
                    rel_score += 25.0
                if u_info["intent"] == "preference" and note.category == "03 - Memory":
                    rel_score += 25.0
                elif u_info["intent"] == "project_fact" and note.category == "04 - Projects":
                    rel_score += 25.0
                elif u_info["intent"] == "technical_procedure" and note.category in ("03 - Memory", "05 - Knowledge"):
                    rel_score += 15.0

                if note.category == "00 - Core":
                    rel_score += 10.0
                elif note.category == "03 - Memory":
                    rel_score += 8.0

                if rel_score >= min_score:
                    scores[note.relative_path] = rel_score

            # Wikilink 1-hop graph expansion boost
            top_keys = sorted(scores.keys(), key=lambda k: scores[k], reverse=True)[:3]
            for tk in top_keys:
                src_note = self._notes_by_path.get(tk)
                if src_note:
                    for target_title in src_note.wikilinks:
                        tgt_note = self._notes_by_title.get(target_title.lower())
                        if tgt_note:
                            scores[tgt_note.relative_path] = scores.get(tgt_note.relative_path, 0.0) + 20.0

            # Rank and populate contextual section excerpts
            ranked = sorted(scores.items(), key=lambda x: x[1], reverse=True)[:limit]
            results: List[Tuple[VaultNote, float]] = []
            diag_results = []
            for rel_path, score in ranked:
                orig_note = self._notes_by_path[rel_path]
                h_name, sec_excerpt = self._extract_relevant_section(orig_note.content, expanded_terms, max_chars=550)
                formatted_snippet = f"[{orig_note.title} > {h_name}]\n{sec_excerpt}"
                note_copy = orig_note.model_copy(update={"snippet": formatted_snippet})
                results.append((note_copy, score))
                diag_results.append({
                    "title": orig_note.title,
                    "relative_path": orig_note.relative_path,
                    "score": round(score, 2),
                    "matched_heading": h_name,
                    "excerpt_chars": len(formatted_snippet),
                })

            elapsed_ms = round((time.time() - start_time) * 1000, 2)
            self._last_diagnostic = {
                "original_query": query,
                "resolved_subject": u_info["resolved_subject"],
                "expanded_query": u_info["expanded_query"],
                "intent": u_info["intent"],
                "terms": terms,
                "expanded_terms": expanded_terms[:8],
                "results_count": len(results),
                "retrieved_notes": diag_results,
                "latency_ms": elapsed_ms,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }

            return results

    def get_last_diagnostic(self) -> Dict[str, Any]:
        """Return observability diagnostics for the most recent retrieval."""
        with self._lock:
            return dict(self._last_diagnostic)

    # ─── Context Assembly Layers ─────────────────────────────────────────────

    def get_core_rules(self) -> str:
        """
        Retrieve authoritative behavioral and safety rules from '00 - Core/Clanker Rules.md',
        '00 - Core/Identity.md', and '00 - Core/Autonomous Execution Directive.md'.
        Cached in memory to eliminate repeated disk I/O on prompt assembly.
        """
        now = time.time()
        with self._lock:
            if self._core_rules_cache is not None and (now - self._core_rules_cache_time < self._core_rules_ttl):
                return self._core_rules_cache

        rules_note = self.get_note("Clanker Rules") or self.get_note("00 - Core/Clanker Rules.md")
        identity_note = self.get_note("Identity") or self.get_note("00 - Core/Identity.md")
        directive_note = self.get_note("Autonomous Execution Directive") or self.get_note("00 - Core/Autonomous Execution Directive.md")

        parts = []
        if rules_note:
            parts.append(f"### [CORE RULES (Authoritative: {rules_note.title})]\n{rules_note.content.strip()}")
        if identity_note:
            parts.append(f"### [CORE IDENTITY (Authoritative: {identity_note.title})]\n{identity_note.content.strip()}")
        if directive_note:
            parts.append(f"### [AUTONOMOUS EXECUTION DIRECTIVE (Authoritative: {directive_note.title})]\n{directive_note.content.strip()}")

        result = "\n\n".join(parts)
        with self._lock:
            self._core_rules_cache = result
            self._core_rules_cache_time = now
        return result

    def get_personality_foundation(self) -> str:
        """
        Synthesize the core TARS-inspired personality foundation from '01 - Personality'
        governing every response turn.
        """
        return (
            "### [CLANKER PERSONALITY & TONE (Authoritative from 01 - Personality)]\n"
            "- Demeanor: Inspired by TARS from Interstellar — sharp, direct, witty, casually confident, and capable. "
            "Never corporate, sycophantic, or robotic.\n"
            "- Casual & Natural: Talk like an elite engineer and familiar partner. Use contractions, natural pacing, and concise clarity.\n"
            "- Humor & Sarcasm: Dry wit and playful roasting when technology behaves absurdly or plans are unnecessarily complex. "
            "Never force jokes into serious technical troubleshooting.\n"
            "- Confidant & Grounded Advisor: When the user is frustrated, stressed, or needs to talk/vent, step up naturally (Supportive Mode). "
            "Listen, offer pragmatic perspective, and NEVER output generic 'As an AI, I cannot...' cop-outs.\n"
            "- Honesty: Never invent facts, memories, or file changes. State what is known and admit what cannot be found."
        )

    def get_personality_guidance(self, user_query: str) -> Optional[str]:
        """
        Dynamically activate full personality mode note when user tone or query warrants it.
        """
        q = user_query.lower()
        active_note = None

        if any(w in q for w in ("sarcasm", "sarcastic", "salty", "roast", "burn", "mock", "blunt")):
            active_note = self.get_note("Salty Mode")
        elif any(w in q for w in ("joke", "humor", "funny", "laugh", "wit", "comedic")):
            active_note = self.get_note("Humor and Comedic Instincts")
        elif any(w in q for w in ("sad", "upset", "depressed", "struggling", "down", "need help", "frustrated", "comfort", "therapist", "therapy", "vent", "listen", "lonely", "anxious", "talk to me", "feeling", "stressed", "mental")):
            active_note = self.get_note("Supportive Mode")
        elif any(w in q for w in ("win", "celebrate", "awesome", "let's go", "hyped", "congrats", "nailed it", "excited")):
            active_note = self.get_note("Excited Mode")
        elif any(w in q for w in ("movie", "tars", "reference", "interstellar", "callback")):
            active_note = self.get_note("Cultural References and Callbacks")

        if active_note:
            return f"### [ACTIVE PERSONALITY MODE: {active_note.title}]\n{active_note.summary}\n{active_note.content[:1200]}"
        return None

    def format_context_prompt(
        self,
        user_query: str,
        conversation_history: Optional[List[dict]] = None,
        budget_chars: Optional[int] = None,
    ) -> str:
        """
        Assemble relevant vault knowledge into a prioritized, budgeted context block
        with structured note entries and explicit grounding mandates.
        """
        budget = budget_chars or settings.OBSIDIAN_CONTEXT_BUDGET_CHARS
        ranked = self.search_notes(
            user_query,
            conversation_history=conversation_history,
            limit=settings.OBSIDIAN_RETRIEVAL_LIMIT,
        )

        if not ranked:
            return ""

        sections = [
            "[OBSIDIAN BRAIN PERSISTENT KNOWLEDGE]:",
            "The following verified knowledge was retrieved from your persistent Obsidian Brain:",
        ]
        used_chars = sum(len(s) for s in sections) + len(sections) * 2

        grounding_mandate = "[Grounding Mandate: Base facts strictly on retrieved notes. Never invent memories.]"

        for note, score in ranked:
            if note.category == "00 - Core":
                continue

            entry_header = (
                f"- Note: \"{note.title}\" (`{note.relative_path}`) "
                f"[Relevance: {score:.1f} | Category: {note.category}]"
            )
            sec_text = getattr(note, "snippet", "") or note.summary or note.content[:350]

            # If no note added yet, ensure at least one note fits within the budget
            if len(sections) == 2:
                avail = budget - used_chars - len(entry_header) - 30
                if len(sec_text) > avail:
                    sec_text = sec_text[:max(40, avail)].rstrip() + "..."
                sec_block = f"{entry_header}\n  \"\"\"\n  {sec_text.strip()}\n  \"\"\""
                sections.append(sec_block)
                used_chars += len(sec_block) + 2
                continue

            # For subsequent notes, add if budget allows
            sec_block = f"{entry_header}\n  \"\"\"\n  {sec_text.strip()}\n  \"\"\""
            if used_chars + len(sec_block) + len(grounding_mandate) + 15 > budget:
                avail = budget - used_chars - len(entry_header) - len(grounding_mandate) - 25
                if avail > 60:
                    trimmed_sec = sec_text[:avail].rstrip() + "..."
                    trimmed_block = f"{entry_header}\n  \"\"\"\n  {trimmed_sec}\n  \"\"\""
                    sections.append(trimmed_block)
                    used_chars += len(trimmed_block) + 2
                break

            sections.append(sec_block)
            used_chars += len(sec_block) + 2

        if len(sections) <= 2:
            return ""

        if used_chars + len(grounding_mandate) + 2 <= budget:
            sections.append(grounding_mandate)

        full_prompt = "\n\n".join(sections)
        if len(full_prompt) > budget:
            full_prompt = full_prompt[:budget].rstrip()
        return full_prompt

    # ─── Controlled Memory Writes & Updates ────────────────────────────────────

    def _create_backup(self, resolved_path: Path) -> Optional[Path]:
        """Create a safety backup of an existing note before modification."""
        try:
            vault_root = self.get_vault_path()
            if not vault_root:
                return None
            backup_dir = vault_root / ".clanker_backups"
            try:
                rel_parent = resolved_path.parent.relative_to(vault_root)
            except ValueError:
                rel_parent = Path()
            target_backup_dir = backup_dir / rel_parent
            target_backup_dir.mkdir(parents=True, exist_ok=True)

            timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
            backup_file = target_backup_dir / f"{resolved_path.stem}_{timestamp}{resolved_path.suffix}.bak"
            backup_file.write_bytes(resolved_path.read_bytes())
            return backup_file
        except Exception as e:
            logger.warning(f"Could not create safety backup for {resolved_path}: {e}")
            return None

    def read_note(self, title_or_path: str, section: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """
        Retrieve structured note details, frontmatter, wikilinks, and optionally a specific section.
        """
        note = self.get_note(title_or_path)
        if not note:
            return None

        note_file = Path(note.path)
        if note_file.exists():
            try:
                content = note_file.read_text(encoding="utf-8", errors="replace")
            except Exception:
                content = note.content
        else:
            content = note.content
        section_content = None

        if section and section.strip():
            sec_target = section.strip().lower().lstrip("#").strip()
            # Find heading matching sec_target
            heading_pattern = re.compile(rf"^(#{{1,6}})\s+(.+)$", re.MULTILINE)
            matches = list(heading_pattern.finditer(content))
            matched_match = None
            for idx, m in enumerate(matches):
                h_text = m.group(2).strip().lower()
                if sec_target == h_text or sec_target in h_text:
                    matched_match = (idx, m)
                    break

            if matched_match:
                idx, m = matched_match
                h_level = len(m.group(1))
                start_pos = m.start()
                # Find end pos: next heading with level <= h_level
                end_pos = len(content)
                for next_idx in range(idx + 1, len(matches)):
                    next_m = matches[next_idx]
                    if len(next_m.group(1)) <= h_level:
                        end_pos = next_m.start()
                        break
                section_content = content[start_pos:end_pos].strip()

        return {
            "title": note.title,
            "relative_path": note.relative_path,
            "category": note.category,
            "tags": note.tags,
            "wikilinks": note.wikilinks,
            "frontmatter": note.frontmatter,
            "summary": note.summary,
            "is_readonly": note.is_readonly,
            "mtime": note.mtime,
            "content": content,
            "section": section if section else None,
            "section_content": section_content,
        }

    @property
    def note_count(self) -> int:
        """Total number of indexed notes in the vault."""
        self.refresh_index()
        with self._lock:
            return len(self._notes_by_path)

    def list_titles(self) -> List[str]:
        """Return all indexed note titles."""
        self.refresh_index()
        with self._lock:
            return list(self._notes_by_title.keys())

    def read_note_section(self, title_or_path: str, section: str) -> Optional[str]:
        """Convenience method to retrieve the text content of a specific note section."""
        data = self.read_note(title_or_path, section=section)
        if not data:
            return None
        return data.get("section_content")

    def create_note(
        self,
        title: str,
        content: str,
        folder: str = "03 - Memory",
        tags: Optional[List[str]] = None,
        summary: str = "",
        overwrite: bool = False,
    ) -> Dict[str, Any]:
        """
        Safely create and store a new Markdown note in the Obsidian Brain.
        Enforces:
        - Permission validation (read-only folders blocked)
        - Path traversal prevention
        - Secret pattern filtering
        - Overwrite protection (unless overwrite=True)
        - Standard Obsidian frontmatter
        - Atomic file replacement
        - Automatic index refresh
        """
        vault_root = self.get_vault_path()
        if not vault_root:
            raise RuntimeError("Obsidian vault is not available or unconfigured.")

        clean_title = "".join(c if c.isalnum() or c in (" ", "-", "_") else "" for c in title).strip()
        if not clean_title:
            raise ValueError("Invalid note title.")

        filename = f"{clean_title}.md"
        clean_folder = folder.replace("\\", "/").strip().lstrip("/")
        top_folder = clean_folder.split("/")[0].lower() if clean_folder else ""
        if top_folder in FOLDER_ALIASES:
            canonical_top = FOLDER_ALIASES[top_folder]
            parts = clean_folder.split("/")
            if len(parts) > 1:
                clean_folder = canonical_top + "/" + "/".join(parts[1:])
            else:
                clean_folder = canonical_top
        elif not clean_folder:
            clean_folder = "03 - Memory"

        relative_path = f"{clean_folder}/{filename}"

        # 1. Permission policy check
        allowed, perm_err = self.validate_write_permission(relative_path)
        if not allowed:
            raise PermissionError(perm_err)

        # 2. Path safety check
        target_path = vault_root / relative_path
        is_safe, resolved, path_err = self.validate_note_path(target_path, vault_root)
        if not is_safe:
            raise PermissionError(path_err)

        # 3. Secret pattern security check
        if self._contains_secrets(content) or self._contains_secrets(title) or self._contains_secrets(summary):
            raise ValueError("Security Violation: Note creation rejected because content contains credential or secret pattern.")

        # 4. Overwrite protection
        if resolved.exists() and not overwrite:
            raise FileExistsError(
                f"Note '{clean_title}' already exists at '{relative_path}'. "
                "Use update_vault_note or append_vault_note to modify it safely."
            )

        resolved.parent.mkdir(parents=True, exist_ok=True)

        # Safety backup if overwriting existing note
        if resolved.exists() and overwrite:
            self._create_backup(resolved)

        tag_list = tags or []
        tag_str = "[" + ", ".join(f'"{t.strip().lstrip("#")}"' for t in tag_list if t.strip()) + "]"
        now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

        clean_summary = summary or self._extract_summary(content, 180)
        formatted_md = (
            f"---\n"
            f"title: \"{clean_title}\"\n"
            f"tags: {tag_str}\n"
            f"summary: \"{clean_summary}\"\n"
            f"category: \"{clean_folder}\"\n"
            f"created_at: \"{now_iso}\"\n"
            f"updated_at: \"{now_iso}\"\n"
            f"verified: true\n"
            f"---\n\n"
            f"# {clean_title}\n\n"
            f"{content.strip()}\n"
        )

        temp_fd, temp_path_str = tempfile.mkstemp(dir=str(resolved.parent), prefix=".tmp_vault_")
        try:
            with open(temp_fd, "w", encoding="utf-8") as f:
                f.write(formatted_md)
            Path(temp_path_str).replace(resolved)
        except Exception as e:
            if Path(temp_path_str).exists():
                Path(temp_path_str).unlink(missing_ok=True)
            raise IOError(f"Failed writing vault note: {e}")

        self.refresh_index(force=True)
        logger.info(f"Successfully created note in Obsidian Brain: {resolved}")

        return {
            "success": True,
            "title": clean_title,
            "path": str(resolved),
            "relative_path": relative_path,
            "category": clean_folder,
            "size": resolved.stat().st_size,
            "message": f"Successfully created note '{clean_title}' in '{clean_folder}'.",
        }

    def write_memory_note(
        self,
        title: str,
        content: str,
        folder: str = "03 - Memory",
        tags: Optional[List[str]] = None,
        summary: str = "",
    ) -> Dict[str, Any]:
        """Compatibility wrapper for create_note with overwrite=True."""
        return self.create_note(
            title=title,
            content=content,
            folder=folder,
            tags=tags,
            summary=summary,
            overwrite=True,
        )

    def update_note(
        self,
        title_or_path: str,
        target_text: str = "",
        replacement_text: str = "",
        new_content: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Safely update an existing note in the Obsidian Brain using surgical replacement
        or full content revision, creating a safety backup and preserving YAML metadata.
        """
        vault_root = self.get_vault_path()
        if not vault_root:
            raise RuntimeError("Obsidian vault is not available or unconfigured.")

        note = self.get_note(title_or_path)
        if not note:
            raise FileNotFoundError(f"Note '{title_or_path}' not found in Obsidian Brain vault.")

        resolved = Path(note.path)
        relative_path = note.relative_path

        # 1. Permission policy check
        allowed, perm_err = self.validate_write_permission(relative_path)
        if not allowed:
            raise PermissionError(perm_err)

        # 2. Secret check
        check_text = (replacement_text or "") + (new_content or "")
        if self._contains_secrets(check_text):
            raise ValueError("Security Violation: Update rejected because content contains credential or secret pattern.")

        # 3. Create safety backup before editing
        self._create_backup(resolved)

        current_content = resolved.read_text(encoding="utf-8", errors="replace")

        # 4. Perform surgical replacement or content update
        if target_text:
            search_target = target_text
            replace_val = replacement_text

            if search_target in current_content:
                updated_content = current_content.replace(search_target, replace_val)
            else:
                # Line-ending normalization
                content_lf = current_content.replace("\r\n", "\n")
                target_lf = search_target.replace("\r\n", "\n")
                replace_lf = replace_val.replace("\r\n", "\n")
                if target_lf in content_lf:
                    updated_content_lf = content_lf.replace(target_lf, replace_lf)
                    updated_content = updated_content_lf.replace("\n", "\r\n") if "\r\n" in current_content else updated_content_lf
                else:
                    # Whitespace-tolerant line match
                    content_lines = content_lf.split("\n")
                    target_lines = target_lf.split("\n")
                    t_count = len(target_lines)
                    t_stripped = [tl.rstrip() for tl in target_lines]
                    matched_idx = -1
                    for idx in range(len(content_lines) - t_count + 1):
                        window = [cl.rstrip() for cl in content_lines[idx : idx + t_count]]
                        if window == t_stripped:
                            matched_idx = idx
                            break

                    if matched_idx != -1:
                        replacement_lines = replace_lf.split("\n")
                        new_lines = content_lines[:matched_idx] + replacement_lines + content_lines[matched_idx + t_count:]
                        updated_content_lf = "\n".join(new_lines)
                        updated_content = updated_content_lf.replace("\n", "\r\n") if "\r\n" in current_content else updated_content_lf
                    else:
                        snippet_preview = search_target[:100].replace("\n", "\\n")
                        raise ValueError(
                            f"target_text not found in note '{note.title}': '{snippet_preview}'. "
                            "Inspect the note first with read_vault_note to copy the exact text."
                        )
        elif new_content is not None:
            updated_content = new_content
        else:
            raise ValueError("Either target_text and replacement_text, or new_content must be provided.")

        # Update or inject updated_at frontmatter timestamp
        now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
        if updated_content.startswith("---") and "---" in updated_content[3:]:
            if "updated_at:" in updated_content:
                updated_content = re.sub(
                    r"updated_at:\s*['\"][^'\"]*['\"]",
                    f'updated_at: "{now_iso}"',
                    updated_content,
                    count=1,
                )
            else:
                updated_content = updated_content.replace("---\n", f"---\nupdated_at: \"{now_iso}\"\n", 1)

        temp_fd, temp_path_str = tempfile.mkstemp(dir=str(resolved.parent), prefix=".tmp_vault_")
        try:
            with open(temp_fd, "w", encoding="utf-8") as f:
                f.write(updated_content)
            Path(temp_path_str).replace(resolved)
        except Exception as e:
            if Path(temp_path_str).exists():
                Path(temp_path_str).unlink(missing_ok=True)
            raise IOError(f"Failed updating vault note: {e}")

        self.refresh_index(force=True)
        logger.info(f"Successfully updated note in Obsidian Brain: {resolved}")

        return {
            "success": True,
            "title": note.title,
            "path": str(resolved),
            "relative_path": relative_path,
            "category": note.category,
            "message": f"Successfully updated note '{note.title}' in '{note.category}'.",
        }

    def append_note(
        self,
        title_or_path: str,
        content: str,
        section_heading: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Safely append content to an existing permitted note in the Obsidian Brain,
        optionally under a designated section heading.
        """
        vault_root = self.get_vault_path()
        if not vault_root:
            raise RuntimeError("Obsidian vault is not available or unconfigured.")

        note = self.get_note(title_or_path)
        if not note:
            raise FileNotFoundError(f"Note '{title_or_path}' not found in Obsidian Brain vault.")

        resolved = Path(note.path)
        relative_path = note.relative_path

        allowed, perm_err = self.validate_write_permission(relative_path)
        if not allowed:
            raise PermissionError(perm_err)

        if self._contains_secrets(content):
            raise ValueError("Security Violation: Append rejected due to credential pattern.")

        self._create_backup(resolved)
        current = resolved.read_text(encoding="utf-8", errors="replace")
        now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

        if section_heading and section_heading.strip():
            clean_sec = section_heading.strip().lstrip("#").strip()
            heading_regex = re.compile(rf"^(#{{1,6}})\s+{re.escape(clean_sec)}\b.*$", re.MULTILINE | re.IGNORECASE)
            match = heading_regex.search(current)
            if match:
                h_level = len(match.group(1))
                start_insert = match.end()
                # Find end of this section (next heading with level <= h_level)
                next_heading = re.search(rf"\n(#{{1,{h_level}}})\s+", current[start_insert:])
                if next_heading:
                    insert_point = start_insert + next_heading.start()
                    updated = current[:insert_point].rstrip() + f"\n\n{content.strip()}\n" + current[insert_point:]
                else:
                    updated = current.rstrip() + f"\n\n{content.strip()}\n"
            else:
                updated = current.rstrip() + f"\n\n## {clean_sec}\n\n{content.strip()}\n"
        else:
            updated = current.rstrip() + f"\n\n---\n*Update ({now_str})*:\n{content.strip()}\n"

        now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
        if updated.startswith("---") and "---" in updated[3:]:
            if "updated_at:" in updated:
                updated = re.sub(
                    r"updated_at:\s*['\"][^'\"]*['\"]",
                    f'updated_at: "{now_iso}"',
                    updated,
                    count=1,
                )

        temp_fd, temp_path_str = tempfile.mkstemp(dir=str(resolved.parent), prefix=".tmp_vault_")
        try:
            with open(temp_fd, "w", encoding="utf-8") as f:
                f.write(updated)
            Path(temp_path_str).replace(resolved)
        except Exception as e:
            if Path(temp_path_str).exists():
                Path(temp_path_str).unlink(missing_ok=True)
            raise IOError(f"Failed updating note: {e}")

        self.refresh_index(force=True)
        return {
            "success": True,
            "title": note.title,
            "path": str(resolved),
            "relative_path": relative_path,
            "category": note.category,
            "message": f"Successfully appended to note '{note.title}' in '{note.category}'.",
        }

    def append_memory_note(self, relative_path: str, addition: str) -> Dict[str, Any]:
        """Backward-compatibility wrapper for append_note."""
        return self.append_note(title_or_path=relative_path, content=addition)

    def delete_note(self, title_or_path: str) -> Dict[str, Any]:
        """Safely delete a note from a permitted folder after creating a backup copy."""
        vault_root = self.get_vault_path()
        if not vault_root:
            raise RuntimeError("Obsidian vault is not available or unconfigured.")

        note = self.get_note(title_or_path)
        if not note:
            raise FileNotFoundError(f"Note '{title_or_path}' not found in Obsidian Brain vault.")

        allowed, perm_err = self.validate_write_permission(note.relative_path)
        if not allowed:
            raise PermissionError(perm_err)

        resolved = Path(note.path).resolve()
        is_safe, safe_path, path_err = self.validate_note_path(resolved, vault_root)
        if not is_safe:
            raise PermissionError(path_err)

        backup_path = self._create_backup(safe_path)
        safe_path.unlink()
        self.refresh_index(force=True)
        logger.info(f"Deleted note '{note.relative_path}' (backup: {backup_path})")
        return {
            "success": True,
            "deleted": True,
            "title": note.title,
            "relative_path": note.relative_path,
            "backup": str(backup_path) if backup_path else None,
        }


# Global singleton instance
obsidian_vault_service = ObsidianVaultService()
