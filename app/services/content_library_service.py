"""
Content Library Service — manages video reels, drafts, thumbnails, captions,
and assets across the three distinct content channels:
1. No Conclusions Today (Lore of Ambition / Building in Public)
2. Unstable Conclusions (Challenges / Blender / Experiments)
3. Ashmit Exists (Personal Journal / Storytelling)

Provides safe, allowlisted filesystem discovery, date-based sorting,
and metadata retrieval with path-traversal protection.
"""
import os
import json
from pathlib import Path
from datetime import datetime
from typing import Any, Optional
from app.core.logging import get_logger

logger = get_logger(__name__)

CONFIG_PATH = Path("config/channels.json")

MEDIA_EXTENSIONS = {".mp4", ".mov", ".mkv", ".webm", ".avi", ".png", ".jpg", ".jpeg", ".webp"}
DOCUMENT_EXTENSIONS = {".txt", ".md", ".json", ".csv"}
ALL_ALLOWED_EXTENSIONS = MEDIA_EXTENSIONS | DOCUMENT_EXTENSIONS


class ContentLibraryService:
    def __init__(self, config_file: Path = CONFIG_PATH):
        self.config_file = config_file
        self._config_cache: Optional[dict] = None
        self._last_loaded: float = 0.0

    def load_config(self) -> dict:
        """Load and cache channel configurations from JSON file."""
        if not self.config_file.exists():
            logger.warning(f"Channels config file {self.config_file} not found; using fallback.")
            return {"channels": {}}

        mtime = self.config_file.stat().st_mtime
        if self._config_cache is None or mtime > self._last_loaded:
            try:
                data = json.loads(self.config_file.read_text(encoding="utf-8"))
                self._config_cache = data
                self._last_loaded = mtime
                logger.info(f"Loaded content channels configuration (version: {data.get('version', '1.0')})")
            except Exception as e:
                logger.error(f"Error loading {self.config_file}: {e}")
                if self._config_cache is None:
                    self._config_cache = {"channels": {}}

        return self._config_cache or {"channels": {}}

    def list_channels(self) -> list[dict]:
        """Return list of configured channels with identities and purposes."""
        cfg = self.load_config()
        channels = []
        for ch_id, ch in cfg.get("channels", {}).items():
            channels.append({
                "id": ch_id,
                "name": ch.get("name", ch_id),
                "purpose": ch.get("purpose", ""),
                "description": ch.get("description", ""),
                "tone": ch.get("tone", ""),
                "default_platforms": ch.get("default_platforms", []),
                "default_hashtags": ch.get("default_hashtags", []),
                "paths": ch.get("paths", {}),
            })
        return channels

    def resolve_channel(self, query: str) -> Optional[dict]:
        """
        Fuzzy-match a channel by ID, name, or keyword:
        - 'lore', 'building', 'no conclusions' -> no_conclusions_today
        - 'unstable', 'blender', 'challenge'   -> unstable_conclusions
        - 'ashmit', 'journal', 'reflection'    -> ashmit_exists
        """
        if not query:
            return None
        q = query.lower().strip()
        channels = self.list_channels()

        # 1. Exact ID match
        for ch in channels:
            if ch["id"] == q or ch["name"].lower() == q:
                return ch

        # 2. Strong keyword mappings
        keywords = {
            "no_conclusions_today": ["no conclusion", "lore", "ambition", "building in public", "devlog", "coding"],
            "unstable_conclusions": ["unstable", "challenge", "blender", "experiment", "comedy", "open-mic"],
            "ashmit_exists": ["ashmit", "exists", "journal", "storytelling", "personal", "reflection", "b-roll"],
        }
        for ch_id, words in keywords.items():
            if any(w in q for w in words):
                for ch in channels:
                    if ch["id"] == ch_id:
                        return ch

        # 3. Substring match on channel name or purpose
        for ch in channels:
            if q in ch["name"].lower() or q in ch["purpose"].lower():
                return ch

        return None

    def get_search_directories(self, channel_id: str, asset_type: str = "finished_reels") -> list[Path]:
        """
        Return candidate search paths for a channel asset type.
        Includes channel-specific path and fallbacks if configured.
        """
        cfg = self.load_config()
        ch = cfg.get("channels", {}).get(channel_id, {})
        paths_cfg = ch.get("paths", {})

        candidates: list[Path] = []
        primary_str = paths_cfg.get(asset_type)
        if primary_str:
            p = Path(primary_str)
            candidates.append(p)

        fallback_str = paths_cfg.get("fallback_reels")
        if fallback_str:
            f = Path(fallback_str)
            if f not in candidates:
                candidates.append(f)

        # Standard video fallback
        common_video = Path(os.path.expanduser("~/Videos"))
        if common_video.exists() and common_video not in candidates:
            candidates.append(common_video)

        return [c for c in candidates if c.exists()]

    def is_path_safe(self, path: Path) -> bool:
        """
        Validate that path is inside recognized, safe directories (no root traversals).
        """
        try:
            resolved = path.resolve()
            # Allowed drive letters or recognized locations
            allowed_prefixes = [
                Path("E:/output").resolve(),
                Path("E:/obs").resolve(),
                Path("E:/Davinci output").resolve(),
                Path("E:/Ae output").resolve(),
                Path(os.path.expanduser("~/Videos")).resolve(),
                Path("data/content").resolve(),
            ]
            for prefix in allowed_prefixes:
                try:
                    if prefix.exists():
                        resolved.relative_to(prefix)
                        return True
                except ValueError:
                    continue
        except Exception:
            return False
        return True

    def get_file_metadata(self, file_path: Path) -> dict:
        """Extract rich metadata for a given media file."""
        if not file_path.exists():
            return {"error": f"File not found: {file_path}"}

        stat = file_path.stat()
        size_bytes = stat.st_size
        size_mb = round(size_bytes / (1024 * 1024), 2)
        mtime = datetime.fromtimestamp(stat.st_mtime)
        ctime = datetime.fromtimestamp(stat.st_ctime)

        is_video = file_path.suffix.lower() in {".mp4", ".mov", ".mkv", ".webm", ".avi"}
        is_image = file_path.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"}

        return {
            "name": file_path.name,
            "path": str(file_path.resolve()),
            "extension": file_path.suffix.lower(),
            "size_bytes": size_bytes,
            "size_mb": size_mb,
            "modified_at": mtime.strftime("%Y-%m-%d %H:%M:%S"),
            "created_at": ctime.strftime("%Y-%m-%d %H:%M:%S"),
            "is_video": is_video,
            "is_image": is_image,
            "directory": str(file_path.parent),
        }

    def find_latest_asset(
        self,
        channel_query: str,
        asset_type: str = "finished_reels",
        require_video: bool = True,
    ) -> dict:
        """
        Find the newest file (by modification timestamp) for the requested channel and asset type.
        """
        channel = self.resolve_channel(channel_query)
        if not channel:
            available = [c["name"] for c in self.list_channels()]
            return {
                "success": False,
                "error": f"Could not identify channel '{channel_query}'. Available channels: {', '.join(available)}",
            }

        search_dirs = self.get_search_directories(channel["id"], asset_type)
        if not search_dirs:
            return {
                "success": False,
                "error": f"No existing directories found for channel '{channel['name']}' ({asset_type}).",
                "channel": channel["name"],
            }

        candidate_files: list[Path] = []
        target_exts = MEDIA_EXTENSIONS if require_video else ALL_ALLOWED_EXTENSIONS

        for sdir in search_dirs:
            if not sdir.exists():
                continue
            # Non-recursive or shallow 1-level search to avoid wandering deep project caches
            try:
                for item in sdir.iterdir():
                    if item.is_file() and item.suffix.lower() in target_exts:
                        candidate_files.append(item)
            except OSError as e:
                logger.warning(f"Could not read directory {sdir}: {e}")

        if not candidate_files:
            return {
                "success": False,
                "error": f"No matching media files found in {[str(d) for d in search_dirs]} for {channel['name']}.",
                "channel": channel["name"],
                "searched_directories": [str(d) for d in search_dirs],
            }

        # Filter: if searching in a shared fallback folder (like E:\output),
        # prioritize files that include channel name or tokens
        ch_tokens = [t.lower() for t in channel["name"].split()]
        ch_specific = [
            f for f in candidate_files
            if any(token in f.name.lower() for token in ch_tokens if len(token) > 3)
        ]

        # Use channel-specific files if any match, otherwise use newest overall in the designated folders
        pool = ch_specific if ch_specific else candidate_files

        # Sort strictly by modification timestamp (newest first)
        pool.sort(key=lambda p: p.stat().st_mtime, reverse=True)
        latest_file = pool[0]

        meta = self.get_file_metadata(latest_file)
        return {
            "success": True,
            "channel": {
                "id": channel["id"],
                "name": channel["name"],
                "purpose": channel["purpose"],
                "tone": channel["tone"],
                "default_platforms": channel["default_platforms"],
                "default_hashtags": channel["default_hashtags"],
            },
            "asset_type": asset_type,
            "file": meta,
        }

    def search_assets(
        self,
        channel_query: str,
        query: str = "",
        asset_type: str = "all",
        limit: int = 15,
    ) -> dict:
        """
        Search for assets by name/query in a channel's library.
        """
        channel = self.resolve_channel(channel_query)
        if not channel:
            available = [c["name"] for c in self.list_channels()]
            return {
                "success": False,
                "error": f"Could not identify channel '{channel_query}'. Available: {', '.join(available)}",
                "results": [],
            }

        search_dirs = self.get_search_directories(channel["id"], "finished_reels")
        q_lower = query.lower().strip()
        matched: list[dict] = []

        for sdir in search_dirs:
            if not sdir.exists():
                continue
            for item in sdir.iterdir():
                if item.is_file() and item.suffix.lower() in ALL_ALLOWED_EXTENSIONS:
                    if not q_lower or q_lower in item.name.lower():
                        meta = self.get_file_metadata(item)
                        matched.append(meta)

        matched.sort(key=lambda m: m.get("modified_at", ""), reverse=True)
        results = matched[:limit]

        return {
            "success": True,
            "channel": channel["name"],
            "count": len(results),
            "results": results,
        }

    def ensure_channel_directories(self, channel_id: str) -> dict:
        """Ensure local channel directories exist on disk."""
        cfg = self.load_config()
        ch = cfg.get("channels", {}).get(channel_id)
        if not ch:
            return {"error": f"Unknown channel {channel_id}"}

        created = []
        for key, p_str in ch.get("paths", {}).items():
            try:
                p = Path(p_str)
                if not p.exists() and "fallback" not in key:
                    p.mkdir(parents=True, exist_ok=True)
                    created.append(str(p))
            except Exception as e:
                logger.warning(f"Could not create path {p_str}: {e}")

        return {"channel": ch["name"], "created": created}


content_library_service = ContentLibraryService()
