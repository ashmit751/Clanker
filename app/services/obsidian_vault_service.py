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
        self._initialized = False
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
                    if ".obsidian" in file_path.parts or ".clanker_backups" in file_path.parts or file_path.name.startswith("."):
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

        norm_cat = None
        if category and category.strip():
            c_clean = category.strip().lower()
            norm_cat = FOLDER_ALIASES.get(c_clean, c_clean).lower()

        scores: Dict[str, float] = {}

        with self._lock:
            notes = list(self._notes_by_path.values())

            for note in notes:
                cat_match = True
                if norm_cat:
                    if norm_cat in note.category.lower() or note.category.lower() in norm_cat:
                        cat_match = True
                    else:
                        cat_match = False
                        # If category didn't match, only allow strong title matches through
                        if q_clean != note.title.lower() and note.title.lower() not in q_clean:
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
                if cat_match and norm_cat:
                    score += 25.0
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

            # Rank and return with contextual excerpts
            ranked = sorted(scores.items(), key=lambda x: x[1], reverse=True)[:limit]
            results: List[Tuple[VaultNote, float]] = []
            for rel_path, score in ranked:
                orig_note = self._notes_by_path[rel_path]
                snippet = self._extract_snippet(orig_note.content, terms)
                # Create note copy with populated snippet
                note_copy = orig_note.model_copy(update={"snippet": snippet})
                results.append((note_copy, score))
            return results

    def _extract_snippet(self, content: str, terms: List[str], max_len: int = 200) -> str:
        """Extract a high-relevance snippet matching search terms."""
        # Strip frontmatter
        body = re.sub(r"^---[\s\S]*?---\s*", "", content).strip()
        lines = [line.strip() for line in body.splitlines() if line.strip()]

        # 1. Look for non-heading line containing one of the search terms
        for line in lines:
            if line.startswith("#"):
                continue
            line_lower = line.lower()
            if any(t in line_lower for t in terms):
                clean_line = re.sub(r"\[\[([^\]\|]+)(?:\|([^\]]+))?\]\]", r"\2" if r"\2" else r"\1", line)
                if len(clean_line) > max_len:
                    return clean_line[:max_len].rstrip() + "..."
                return clean_line

        # 2. Look for any heading containing terms
        for line in lines:
            line_lower = line.lower()
            if any(t in line_lower for t in terms):
                clean_line = re.sub(r"\[\[([^\]\|]+)(?:\|([^\]]+))?\]\]", r"\2" if r"\2" else r"\1", line)
                return clean_line[:max_len]

        # 3. Fallback to first non-empty line
        for line in lines:
            if not line.startswith("#"):
                clean_line = re.sub(r"\[\[([^\]\|]+)(?:\|([^\]]+))?\]\]", r"\2" if r"\2" else r"\1", line)
                if len(clean_line) > max_len:
                    return clean_line[:max_len].rstrip() + "..."
                return clean_line
        return ""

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
        elif any(w in q for w in ("sad", "upset", "depressed", "struggling", "down", "need help", "frustrated", "comfort", "therapist", "therapy", "vent", "listen", "lonely", "anxious", "talk to me", "feeling", "stressed", "mental")):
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
                updated_content = current_content.replace(search_target, replace_val, 1)
            else:
                # Line-ending normalization
                content_lf = current_content.replace("\r\n", "\n")
                target_lf = search_target.replace("\r\n", "\n")
                replace_lf = replace_val.replace("\r\n", "\n")
                if target_lf in content_lf:
                    updated_content_lf = content_lf.replace(target_lf, replace_lf, 1)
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


# Global singleton instance
obsidian_vault_service = ObsidianVaultService()
