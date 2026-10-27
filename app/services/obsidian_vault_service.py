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
    content: str = ""
    mtime: float = 0.0
    is_readonly: bool = False


class ObsidianVaultService:
    """
    Authoritative manager for Clanker's Obsidian Brain vault.
    """

    def __init__(self):
        self._lock = threading.RLock()
        self._vault_path: Optional[Path] = None
        self._notes_by_path: Dict[str, VaultNote] = {}
        self._notes_by_title: Dict[str, VaultNote] = {}
        self._last_index_time: float = 0.0
        self._index_ttl_seconds: float = 60.0  # Refresh index every 60s or on file changes
        self._initialized = False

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

    def set_vault_path(self, custom_path: str | Path) -> bool:
        """Manually override or configure the vault path."""
        p = Path(custom_path).resolve()
        if p.exists() and p.is_dir():
            with self._lock:
                self._vault_path = p
                self._notes_by_path.clear()
                self._notes_by_title.clear()
                self._last_index_time = 0.0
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

        # Strict read-only enforcement
        for ro in READONLY_FOLDERS:
            if top_folder.lower() == ro.lower() or clean_rel.lower().startswith(ro.lower()):
                return False, f"Permission Denied: '{ro}' is protected core policy and strictly read-only."

        # Verify target is in permitted folder or valid root note
        is_permitted = any(top_folder.lower() == pf.lower() for pf in PERMITTED_WRITE_FOLDERS)
        if not is_permitted and top_folder:
            logger.info(f"Writing to folder '{top_folder}' outside standard memory folders.")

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

    def refresh_index(self, force: bool = False) -> int:
        """
        Scan all Markdown notes in the vault and rebuild in-memory search index.
        """
        vault_root = self.get_vault_path()
        if not vault_root:
            return 0

        now = datetime.now(timezone.utc).timestamp()
        if not force and self._initialized and (now - self._last_index_time < self._index_ttl_seconds):
            return len(self._notes_by_path)

        with self._lock:
            notes_by_path: Dict[str, VaultNote] = {}
            notes_by_title: Dict[str, VaultNote] = {}

            try:
                for file_path in vault_root.rglob("*.md"):
                    if ".obsidian" in file_path.parts or file_path.name.startswith("."):
                        continue

                    try:
                        stat = file_path.stat()
                        raw_text = file_path.read_text(encoding="utf-8", errors="replace")
                    except Exception as e:
                        logger.warning(f"Failed reading note {file_path}: {e}")
                        continue

                    rel_path = str(file_path.relative_to(vault_root)).replace("\\", "/")
                    parts = rel_path.split("/")
                    category = parts[0] if len(parts) > 1 else "Root"
                    is_ro = any(category.lower() == ro.lower() for ro in READONLY_FOLDERS)

                    fm, body = self._parse_frontmatter(raw_text)

                    # Extract tags from both frontmatter and content body
                    tags: Set[str] = set()
                    fm_tags = fm.get("tags", [])
                    if isinstance(fm_tags, list):
                        tags.update(str(t).strip().lstrip("#").lower() for t in fm_tags)
                    elif isinstance(fm_tags, str):
                        tags.update(t.strip().lstrip("#").lower() for t in fm_tags.split(","))

                    for match in TAG_PATTERN.finditer(body):
                        tags.add(match.group(1).lower())

                    # Extract wikilinks
                    wikilinks: List[str] = []
                    for match in WIKILINK_PATTERN.finditer(raw_text):
                        target = match.group(1).strip()
                        target_clean = Path(target.replace("\\", "/")).name
                        wikilinks.append(target_clean)

                    summary = fm.get("summary") or self._extract_summary(body)

                    note = VaultNote(
                        title=file_path.stem,
                        path=str(file_path.resolve()),
                        relative_path=rel_path,
                        category=category,
                        frontmatter=fm,
                        tags=sorted(list(tags)),
                        wikilinks=wikilinks,
                        summary=str(summary),
                        content=raw_text,
                        mtime=stat.st_mtime,
                        is_readonly=is_ro,
                    )

                    notes_by_path[rel_path] = note
                    notes_by_title[note.title.lower()] = note
                    # Also map relative path stem without extension for ambiguous links
                    rel_stem = str(Path(rel_path).with_suffix("")).lower()
                    notes_by_title[rel_stem] = note

                self._notes_by_path = notes_by_path
                self._notes_by_title = notes_by_title
                self._last_index_time = now
                self._initialized = True
                logger.info(f"Obsidian Vault indexed {len(notes_by_path)} notes from '{vault_root}'")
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

        return None

    # ─── Retrieval & Relevance Scoring ───────────────────────────────────────

    def search_notes(
        self,
        query: str,
        limit: int = 4,
        category: Optional[str] = None,
        min_score: float = 12.0,
    ) -> List[Tuple[VaultNote, float]]:
        """
        Multi-factor relevance search across the Obsidian Brain:
        - Exact & partial title match
        - Tag matching
        - Keyword frequency in headings and content
        - Wikilink graph expansion
        """
        self.refresh_index()
        if not query or not query.strip():
            return []

        q_clean = query.lower()
        terms = [t for t in re.sub(r"[^a-zA-Z0-9_\-\s]", " ", q_clean).split() if len(t) > 2]
        if not terms:
            terms = [q_clean]

        scores: Dict[str, float] = {}

        with self._lock:
            notes = list(self._notes_by_path.values())

            for note in notes:
                if category and note.category.lower() != category.lower():
                    continue

                score = 0.0
                title_lower = note.title.lower()

                # 1. Title match
                if q_clean == title_lower or title_lower in q_clean:
                    score += 120.0
                elif any(t in title_lower for t in terms):
                    score += 45.0 * sum(1 for t in terms if t in title_lower)

                # 2. Tag match
                for tag in note.tags:
                    if any(t in tag or tag in t for t in terms):
                        score += 35.0

                # 3. Content & Heading occurrences
                content_lower = note.content.lower()
                for t in terms:
                    # Heading match (+15 per occurrence)
                    heading_matches = len(re.findall(rf"^#+\s+.*?\b{re.escape(t)}\b", content_lower, re.MULTILINE))
                    score += heading_matches * 15.0

                    # Body match
                    body_matches = content_lower.count(t)
                    if body_matches > 0:
                        score += min(25.0, body_matches * 3.0)

                # Category preference boosts
                if note.category == "00 - Core":
                    score += 10.0
                elif note.category == "03 - Memory":
                    score += 5.0

                if score >= min_score:
                    scores[note.relative_path] = score

            # 4. Wikilink graph expansion boost
            # If top-scoring notes reference other notes, boost the referenced notes
            top_keys = sorted(scores.keys(), key=lambda k: scores[k], reverse=True)[:3]
            for tk in top_keys:
                src_note = self._notes_by_path[tk]
                for target_title in src_note.wikilinks:
                    tgt_note = self._notes_by_title.get(target_title.lower())
                    if tgt_note and tgt_note.relative_path in scores:
                        scores[tgt_note.relative_path] += 12.0

            # Rank and return
            ranked = sorted(scores.items(), key=lambda x: x[1], reverse=True)[:limit]
            return [(self._notes_by_path[rel_path], score) for rel_path, score in ranked]

    # ─── Context Assembly Layers ─────────────────────────────────────────────

    def get_core_rules(self) -> str:
        """
        Retrieve authoritative behavioral and safety rules from '00 - Core/Clanker Rules.md'
        and '00 - Core/Identity.md'.
        """
        rules_note = self.get_note("Clanker Rules") or self.get_note("00 - Core/Clanker Rules.md")
        identity_note = self.get_note("Identity") or self.get_note("00 - Core/Identity.md")

        parts = []
        if rules_note:
            parts.append(f"### [CORE RULES (Authoritative: {rules_note.title})]\n{rules_note.content.strip()}")
        if identity_note:
            parts.append(f"### [CORE IDENTITY (Authoritative: {identity_note.title})]\n{identity_note.content.strip()}")

        return "\n\n".join(parts)

    def get_personality_guidance(self, user_query: str) -> Optional[str]:
        """
        Dynamically activate personality guidance when user tone or query warrants it.
        """
        q = user_query.lower()
        active_note = None

        if any(w in q for w in ("sarcasm", "sarcastic", "salty", "roast", "burn", "mock", "blunt")):
            active_note = self.get_note("Salty Mode")
        elif any(w in q for w in ("joke", "humor", "funny", "laugh", "wit", "comedic")):
            active_note = self.get_note("Humor and Comedic Instincts")
        elif any(w in q for w in ("sad", "upset", "depressed", "struggling", "down", "need help", "frustrated", "comfort")):
            active_note = self.get_note("Supportive Mode")
        elif any(w in q for w in ("win", "celebrate", "awesome", "let's go", "hyped", "congrats", "nailed it", "excited")):
            active_note = self.get_note("Excited Mode")
        elif any(w in q for w in ("movie", "tars", "reference", "interstellar", "callback")):
            active_note = self.get_note("Cultural References and Callbacks")

        if active_note:
            return f"### [PERSONALITY GUIDANCE: {active_note.title}]\n{active_note.summary}\n{active_note.content[:1200]}"
        return None

    def format_context_prompt(self, user_query: str, budget_chars: Optional[int] = None) -> str:
        """
        Assemble relevant vault knowledge into a prioritized, budgeted context block.
        """
        budget = budget_chars or settings.OBSIDIAN_CONTEXT_BUDGET_CHARS
        ranked = self.search_notes(user_query, limit=settings.OBSIDIAN_RETRIEVAL_LIMIT)

        if not ranked:
            return ""

        sections = ["[OBSIDIAN BRAIN PERSISTENT KNOWLEDGE]:"]
        used_chars = len(sections[0])

        for note, score in ranked:
            # Skip core rules here as they are injected into the core layer
            if note.category == "00 - Core":
                continue

            entry_header = f"#### {note.title} (Folder: {note.category} | Tags: {', '.join(note.tags) if note.tags else 'none'}):"
            # Extract clean slice of content within budget
            remaining_budget = budget - used_chars - len(entry_header) - 20
            if remaining_budget <= 150:
                break

            note_slice = note.content.strip()
            if len(note_slice) > remaining_budget:
                note_slice = note_slice[:remaining_budget].rstrip() + "\n...[truncated for token budget]"

            block = f"{entry_header}\n{note_slice}\n"
            sections.append(block)
            used_chars += len(block)

        if len(sections) <= 1:
            return ""

        return "\n\n".join(sections)

    # ─── Controlled Memory Writes ────────────────────────────────────────────

    def write_memory_note(
        self,
        title: str,
        content: str,
        folder: str = "03 - Memory",
        tags: Optional[List[str]] = None,
        summary: str = "",
    ) -> Dict[str, Any]:
        """
        Safely store durable knowledge or memory note in the vault.
        Enforces:
        - Permission validation (read-only folders blocked)
        - Path traversal prevention
        - Secret pattern filtering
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
        relative_path = f"{clean_folder}/{filename}" if clean_folder else filename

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
            raise ValueError("Security Violation: Memory write rejected because content contains credential or secret pattern.")

        resolved.parent.mkdir(parents=True, exist_ok=True)

        # Format note with standard Obsidian YAML frontmatter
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
            f"verified: true\n"
            f"---\n\n"
            f"# {clean_title}\n\n"
            f"{content.strip()}\n"
        )

        # Atomic write using temporary file
        temp_fd, temp_path_str = tempfile.mkstemp(dir=str(resolved.parent), prefix=".tmp_vault_")
        try:
            with open(temp_fd, "w", encoding="utf-8") as f:
                f.write(formatted_md)
            Path(temp_path_str).replace(resolved)
        except Exception as e:
            if Path(temp_path_str).exists():
                Path(temp_path_str).unlink(missing_ok=True)
            raise IOError(f"Failed writing vault note: {e}")

        # Invalidate and refresh index
        self.refresh_index(force=True)
        logger.info(f"Successfully stored memory note in Obsidian Brain: {resolved}")

        return {
            "success": True,
            "title": clean_title,
            "path": str(resolved),
            "relative_path": relative_path,
            "category": clean_folder,
            "size": resolved.stat().st_size,
        }

    def append_memory_note(self, relative_path: str, addition: str) -> Dict[str, Any]:
        """Safely append content to an existing permitted memory note."""
        vault_root = self.get_vault_path()
        if not vault_root:
            raise RuntimeError("Obsidian vault is not available.")

        # 1. Permission check
        allowed, perm_err = self.validate_write_permission(relative_path)
        if not allowed:
            raise PermissionError(perm_err)

        target = vault_root / relative_path
        is_safe, resolved, path_err = self.validate_note_path(target, vault_root)
        if not is_safe:
            raise PermissionError(path_err)

        if not resolved.exists():
            raise FileNotFoundError(f"Note '{relative_path}' not found.")

        if self._contains_secrets(addition):
            raise ValueError("Security Violation: Append rejected due to credential pattern.")

        current = resolved.read_text(encoding="utf-8", errors="replace")
        now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        updated = current.rstrip() + f"\n\n---\n*Update ({now_str})*:\n{addition.strip()}\n"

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
        return {"success": True, "path": str(resolved), "relative_path": relative_path}


# Global singleton instance
obsidian_vault_service = ObsidianVaultService()
