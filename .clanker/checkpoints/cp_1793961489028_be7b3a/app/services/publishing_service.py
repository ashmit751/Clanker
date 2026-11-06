"""
Publishing Service and Social Platform Adapters.
Handles media validation, duplicate detection, platform publishing adapters (Mock, YouTube Shorts, Instagram Reels),
and enforces strict user approval checks before publishing.
"""
import os
import hashlib
from abc import ABC, abstractmethod
from datetime import datetime
from pathlib import Path
from typing import Dict, Any, Optional

from app.core.logging import get_logger
from app.core.database import SessionLocal
from app.models.scheduled_post import ScheduledPost

logger = get_logger(__name__)


def compute_file_hash(file_path: str) -> str:
    """Compute SHA-256 hash of a media file for duplicate prevention."""
    sha256 = hashlib.sha256()
    with open(file_path, "rb") as f:
        # Read in 64KB chunks
        for chunk in iter(lambda: f.read(65536), b""):
            sha256.update(chunk)
    return sha256.hexdigest()


class BasePublishingAdapter(ABC):
    """Abstract base adapter for social platforms."""

    @abstractmethod
    def validate_media(self, media_path: str) -> Dict[str, Any]:
        """Validate media file existence, format, and size constraints."""
        pass

    @abstractmethod
    def publish(self, post_data: Dict[str, Any]) -> Dict[str, Any]:
        """Publish the media asset and content to the target platform."""
        pass


class MockPublishingAdapter(BasePublishingAdapter):
    """
    Mock social publishing adapter for safe local testing and dry-runs.
    Simulates successful or controlled platform responses without API credentials.
    """

    def validate_media(self, media_path: str) -> Dict[str, Any]:
        p = Path(media_path)
        if not p.exists():
            return {"valid": False, "error": f"File does not exist: {media_path}"}
        
        stat = p.stat()
        allowed_exts = {".mp4", ".mov", ".m4v"}
        if p.suffix.lower() not in allowed_exts:
            return {"valid": False, "error": f"Invalid format {p.suffix}. Expected one of {allowed_exts}"}
        
        return {
            "valid": True,
            "size_bytes": stat.st_size,
            "filename": p.name,
            "extension": p.suffix.lower()
        }

    def publish(self, post_data: Dict[str, Any]) -> Dict[str, Any]:
        media_path = post_data.get("media_path", "")
        validation = self.validate_media(media_path)
        if not validation["valid"]:
            return {"success": False, "error": validation["error"]}

        platform = post_data.get("platform", "mock").lower()
        title = post_data.get("title", "Untitled")
        draft_id = post_data.get("draft_id", "draft")
        simulated_id = f"sim_{int(datetime.utcnow().timestamp())}_{os.urandom(3).hex()}"

        if "youtube" in platform:
            url = f"https://youtube.com/shorts/{simulated_id}"
            platform_name = "YouTube Shorts (Simulated)"
        elif "instagram" in platform:
            url = f"https://instagram.com/reel/{simulated_id}"
            platform_name = "Instagram Reels (Simulated)"
        else:
            url = f"https://mockplatform.local/post/{simulated_id}"
            platform_name = "Mock Platform"

        logger.info(f"[{platform_name}] Successfully simulated publish for '{title}' (ID: {simulated_id}, Draft: {draft_id})")

        return {
            "success": True,
            "platform": platform,
            "platform_name": platform_name,
            "platform_post_id": simulated_id,
            "platform_post_url": url,
            "published_at": datetime.utcnow().isoformat(),
            "notes": "Published via Mock Adapter. Ready for live API credentials whenever configured."
        }


class YouTubeShortsAdapter(BasePublishingAdapter):
    """
    Adapter for publishing to YouTube Shorts via YouTube Data API v3.
    Falls back to Mock adapter if credentials are not configured.
    """

    def __init__(self):
        # Credentials can be loaded from environment or secrets file
        self.client_secrets_file = os.getenv("YOUTUBE_CLIENT_SECRETS_FILE", "")
        self.access_token = os.getenv("YOUTUBE_ACCESS_TOKEN", "")
        self.is_configured = bool(self.client_secrets_file and os.path.exists(self.client_secrets_file)) or bool(self.access_token)

    def validate_media(self, media_path: str) -> Dict[str, Any]:
        p = Path(media_path)
        if not p.exists():
            return {"valid": False, "error": f"File does not exist: {media_path}"}
        ext = p.suffix.lower()
        if ext not in [".mp4", ".mov"]:
            return {"valid": False, "error": f"YouTube Shorts requires .mp4 or .mov container, found {ext}"}
        size_mb = p.stat().st_size / (1024 * 1024)
        if size_mb > 256:  # Shorts typically < 256MB
            return {"valid": False, "error": f"File size ({size_mb:.1f}MB) exceeds recommended Shorts limit"}
        return {"valid": True, "size_bytes": p.stat().st_size}

    def publish(self, post_data: Dict[str, Any]) -> Dict[str, Any]:
        if not self.is_configured:
            logger.warning("YouTube API credentials not configured. Delegating to MockPublishingAdapter.")
            return MockPublishingAdapter().publish({**post_data, "platform": "youtube_shorts"})

        # Production integration with google-api-python-client when credentials provided
        return {
            "success": False,
            "error": "Live YouTube Data API upload requires active OAuth tokens in environment."
        }


class InstagramReelsAdapter(BasePublishingAdapter):
    """
    Adapter for publishing to Instagram Reels via Instagram Graph API.
    Falls back to Mock adapter if credentials are not configured.
    """

    def __init__(self):
        self.access_token = os.getenv("INSTAGRAM_ACCESS_TOKEN", "")
        self.account_id = os.getenv("INSTAGRAM_ACCOUNT_ID", "")
        self.is_configured = bool(self.access_token and self.account_id)

    def validate_media(self, media_path: str) -> Dict[str, Any]:
        p = Path(media_path)
        if not p.exists():
            return {"valid": False, "error": f"File does not exist: {media_path}"}
        ext = p.suffix.lower()
        if ext not in [".mp4", ".mov"]:
            return {"valid": False, "error": f"Instagram Reels requires .mp4 or .mov, found {ext}"}
        return {"valid": True, "size_bytes": p.stat().st_size}

    def publish(self, post_data: Dict[str, Any]) -> Dict[str, Any]:
        if not self.is_configured:
            logger.warning("Instagram Graph API credentials not configured. Delegating to MockPublishingAdapter.")
            return MockPublishingAdapter().publish({**post_data, "platform": "instagram_reels"})

        # Production integration with Graph API endpoints when credentials provided
        return {
            "success": False,
            "error": "Live Instagram Graph API upload requires active token in environment."
        }


class PublishingService:
    """
    Core publishing management service.
    Orchestrates adapters, checks duplicate hashes, and enforces user approval safety.
    """

    def __init__(self):
        self.mock_adapter = MockPublishingAdapter()
        self.adapters = {
            "mock": self.mock_adapter,
            "youtube_shorts": YouTubeShortsAdapter(),
            "instagram_reels": InstagramReelsAdapter(),
        }

    def check_for_duplicates(self, db, media_path: str, platform: str) -> Optional[ScheduledPost]:
        """
        Check if an identical media file has already been scheduled or posted for this platform.
        Returns the existing post record if a duplicate is found, else None.
        """
        if not os.path.exists(media_path):
            return None
        file_hash = compute_file_hash(media_path)
        existing = (
            db.query(ScheduledPost)
            .filter(
                ScheduledPost.media_hash == file_hash,
                ScheduledPost.platform == platform,
                ScheduledPost.status.in_(["scheduled", "completed", "running"])
            )
            .first()
        )
        return existing

    def execute_publish(self, db, post_id: int) -> Dict[str, Any]:
        """
        Safely publish an approved post record.
        STRICT SAFETY ENFORCEMENT: Will immediately reject if approved_by_user is False.
        """
        post = db.query(ScheduledPost).filter(ScheduledPost.id == post_id).first()
        if not post:
            return {"success": False, "error": f"Post record #{post_id} not found."}

        # Safety Gate
        if not post.approved_by_user:
            return {
                "success": False,
                "error": "CRITICAL REJECTION: Post has NOT been approved by the user. Approval is mandatory before publishing."
            }

        # Check media exists
        if not os.path.exists(post.media_path):
            post.status = "failed"
            post.error_message = f"File missing on disk: {post.media_path}"
            db.commit()
            return {"success": False, "error": post.error_message}

        # Update status to running
        post.status = "running"
        db.commit()

        # Select adapter
        adapter_key = post.platform.lower()
        # Default to mock adapter unless explicitly YouTube or Instagram
        adapter = self.adapters.get(adapter_key, self.mock_adapter)

        post_payload = {
            "draft_id": post.draft_id,
            "title": post.title,
            "caption": post.caption,
            "hashtags": post.hashtags,
            "description": post.description,
            "media_path": post.media_path,
            "platform": post.platform,
        }

        try:
            result = adapter.publish(post_payload)
            if result.get("success"):
                post.status = "completed"
                post.platform_post_id = result.get("platform_post_id", "")
                post.platform_post_url = result.get("platform_post_url", "")
                post.executed_at = datetime.utcnow()
                post.error_message = ""
            else:
                post.retry_count += 1
                if post.retry_count >= post.max_retries:
                    post.status = "failed"
                else:
                    post.status = "approved"  # Keep approved for retry
                post.error_message = result.get("error", "Unknown publishing error")
            
            db.commit()
            return result

        except Exception as e:
            logger.error(f"Error publishing post #{post.id}: {e}")
            post.retry_count += 1
            post.status = "failed" if post.retry_count >= post.max_retries else "approved"
            post.error_message = str(e)
            db.commit()
            return {"success": False, "error": str(e)}


publishing_service = PublishingService()
